"""Cliente da calculadora RTC (CBS/IBS/IS, LC 214/2025) da Receita Federal.

A API (Regime Regular 1.7.3 / banco V0074, commit 0d4b073) roda localmente em
Java; ver calculadora-rtc-integracao\\iniciar_api.ps1. Este módulo não depende
de Streamlit e só usa a biblioteca padrão. As cautelas vêm da avaliação de
02/12/2026 (rfb-avaliacao\\RELATORIO.md).
"""
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from decimal import Decimal

BASE_URL_PADRAO = "http://localhost:8090/api"
ENDPOINT_CALCULO = "/calculadora/observabilidade/regime-geral"
DADOS_ABERTOS = "/calculadora/dados-abertos"
VERSAO_MINIMA = (1, 7, 2)  # a 1.7.2 corrigiu o arredondamento (issues #3 e #10)
ESTADOS_OK = {"CALCULADO", "CALCULO_SIMULADO"}
CST_PADRAO = "000"
CCLASSTRIB_PADRAO = "000001"  # tributação integral; é premissa, o time tributário confirma


def base_url():
    return os.environ.get("RTC_API_URL", BASE_URL_PADRAO)


class ErroCalculadora(Exception):
    pass


class VersaoIncompativel(ErroCalculadora):
    pass


@dataclass
class Alerta:
    codigo: str
    mensagem: str
    bloqueante: bool = False


@dataclass
class ItemResultado:
    numero: int
    estado: str
    base: Decimal = Decimal("0")
    p_cbs: Decimal = Decimal("0")
    p_ibs_uf: Decimal = Decimal("0")
    p_ibs_mun: Decimal = Decimal("0")
    red_aliq: Decimal = Decimal("0")
    v_cbs: Decimal = Decimal("0")
    v_ibs_uf: Decimal = Decimal("0")
    v_ibs_mun: Decimal = Decimal("0")
    v_ibs: Decimal = Decimal("0")
    v_is: Decimal = Decimal("0")
    simulado: bool = False
    memoria: dict = field(default_factory=dict)
    erros: list = field(default_factory=list)

    @property
    def ok(self):
        return self.estado in ESTADOS_OK

    @property
    def total_tributos(self):
        return self.v_cbs + self.v_ibs + self.v_is


@dataclass
class Resultado:
    versao_app: str
    versao_db: str
    itens: list
    total_cbs: Decimal
    total_ibs: Decimal
    total_is: Decimal
    alertas: list = field(default_factory=list)

    @property
    def ok(self):
        return all(i.ok for i in self.itens) and not any(a.bloqueante for a in self.alertas)


def _dec(valor):
    return Decimal(str(valor)) if valor not in (None, "") else Decimal("0")


def _ano_fato_gerador(operacao):
    return int(str(operacao["dhFatoGerador"])[:4])


def validar_operacao(operacao):
    """Checagens do nosso lado, antes de chamar a API."""
    alertas = []
    ano = _ano_fato_gerador(operacao)
    for item in operacao.get("itens", []):
        n = item.get("numero")
        tem_nominais = bool(item.get("aliquotasNominais"))
        if ano >= 2027 and not tem_nominais:
            alertas.append(Alerta(
                "NOMINAIS_OBRIGATORIAS",
                f"Item {n}: a partir de 2027 é obrigatório informar as alíquotas nominais "
                "(CBS, IBS estadual e IBS municipal).", bloqueante=True))
        if ano < 2027 and tem_nominais:
            alertas.append(Alerta(
                "NOMINAIS_PROIBIDAS",
                f"Item {n}: alíquotas nominais são proibidas antes de 2027.", bloqueante=True))
        if item.get("impostoSeletivo") and item.get("gComponentesBC"):
            alertas.append(Alerta(
                "IS_COM_COMPONENTES_BC",
                f"Item {n}: gComponentesBC junto com Imposto Seletivo zera CBS/IBS sem erro "
                "(issue #22 da RFB).", bloqueante=True))
        if item.get("cst") and not item.get("ncm") and not item.get("nbs"):
            alertas.append(Alerta(
                "SEM_NCM_NBS",
                f"Item {n}: sem NCM/NBS a calculadora não valida CST x cClassTrib "
                "(issue #23 da RFB).", bloqueante=True))
    return alertas


def _versao_tupla(texto):
    try:
        return tuple(int(p) for p in texto.split(".")[:3])
    except ValueError:
        return (0, 0, 0)


def interpretar_resposta(corpo, headers, operacao=None):
    """Transforma a resposta da API em Resultado. Separado do HTTP para ser testável.

    Não usa o header x-warning-dados-simulados: ele vem até quando nada foi
    calculado (REG-037). A fonte de verdade é o estadoItem de cada item.
    """
    versao_app = headers.get("X-CALC-APP-VERSION", "")
    if _versao_tupla(versao_app) < VERSAO_MINIMA:
        raise VersaoIncompativel(
            f"Calculadora {versao_app or 'sem versão'}; é preciso >= "
            + ".".join(map(str, VERSAO_MINIMA)))

    itens = []
    for obj in corpo.get("objetos", []):
        estado = obj.get("estadoItem", "")
        trib = obj.get("tribCalc", {})
        ibscbs = trib.get("IBSCBS", {})
        g = ibscbs.get("gIBSCBS", {})
        gcbs, guf, gmun = g.get("gCBS", {}), g.get("gIBSUF", {}), g.get("gIBSMun", {})
        itens.append(ItemResultado(
            numero=obj.get("nObj"),
            estado=estado,
            base=_dec(g.get("vBC")),
            p_cbs=_dec(gcbs.get("gRed", {}).get("pAliqEfet", gcbs.get("pCBS"))),
            p_ibs_uf=_dec(guf.get("gRed", {}).get("pAliqEfet", guf.get("pIBSUF"))),
            p_ibs_mun=_dec(gmun.get("gRed", {}).get("pAliqEfet", gmun.get("pIBSMun"))),
            red_aliq=_dec(gcbs.get("gRed", {}).get("pRedAliq")),
            v_cbs=_dec(gcbs.get("vCBS")),
            v_ibs_uf=_dec(guf.get("vIBSUF")),
            v_ibs_mun=_dec(gmun.get("vIBSMun")),
            v_ibs=_dec(g.get("vIBS")),
            v_is=_dec(trib.get("IS", {}).get("vIS")),
            simulado=estado == "CALCULO_SIMULADO",
            memoria=ibscbs.get("memoriaCalculo", {}),
            erros=[{"codigo": e.get("code"), "titulo": e.get("title"), "detalhe": e.get("detail")}
                   for e in obj.get("erros", [])],
        ))

    tot = corpo.get("total", {}).get("tribCalc", {})
    ibscbs_tot = tot.get("IBSCBSTot", {})
    alertas = []
    if operacao is not None:
        for item in itens:
            bruto = next((i for i in operacao.get("itens", []) if i.get("numero") == item.numero), {})
            if item.ok and item.v_cbs == 0 and item.v_ibs == 0 and not bruto.get("ncm") and not bruto.get("nbs"):
                alertas.append(Alerta(
                    "IMPOSTO_ZERADO_SUSPEITO",
                    f"Item {item.numero}: imposto zero sem NCM/NBS informado (issue #23)."))

    return Resultado(
        versao_app=versao_app,
        versao_db=headers.get("X-CALC-DB-VERSION", ""),
        itens=itens,
        total_cbs=_dec(ibscbs_tot.get("gCBS", {}).get("vCBS")),
        total_ibs=_dec(ibscbs_tot.get("gIBS", {}).get("vIBS")),
        total_is=_dec(tot.get("ISTot", {}).get("vIS")),
        alertas=alertas,
    )


def _requisitar(req, timeout):
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8")), dict(resp.headers)
    except urllib.error.HTTPError as e:
        corpo = e.read().decode("utf-8", "replace")
        try:
            detalhe = json.loads(corpo).get("detail") or corpo
        except ValueError:
            detalhe = corpo
        raise ErroCalculadora(f"HTTP {e.code}: {str(detalhe)[:300]}") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        motivo = getattr(e, "reason", e)
        raise ErroCalculadora(f"Calculadora indisponível: {motivo}") from e


def calcular(operacao, url=None, timeout=60):
    """Valida, chama a API e devolve Resultado. Alertas bloqueantes não chamam a API."""
    previos = validar_operacao(operacao)
    if any(a.bloqueante for a in previos):
        return Resultado("", "", [], Decimal("0"), Decimal("0"), Decimal("0"), alertas=previos)

    req = urllib.request.Request(
        (url or base_url()).rstrip("/") + ENDPOINT_CALCULO,
        data=json.dumps(operacao).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    corpo, headers = _requisitar(req, timeout)
    resultado = interpretar_resposta(corpo, headers, operacao)
    resultado.alertas = previos + resultado.alertas
    return resultado


def consultar(caminho, parametros=None, url=None, timeout=10):
    """GET em /calculadora/dados-abertos/<caminho>. Devolve o JSON."""
    qs = ("?" + urllib.parse.urlencode(parametros)) if parametros else ""
    req = urllib.request.Request((url or base_url()).rstrip("/") + DADOS_ABERTOS + caminho + qs)
    corpo, _ = _requisitar(req, timeout)
    return corpo


def disponivel(url=None, timeout=2):
    try:
        consultar("/versao", url=url, timeout=timeout)
        return True
    except ErroCalculadora:
        return False


def listar_ufs(url=None):
    return [(u["sigla"], u["nome"]) for u in consultar("/ufs", url=url)]


def listar_municipios(sigla_uf, url=None):
    return [(m["codigo"], m["nome"]) for m in consultar("/ufs/municipios", {"siglaUf": sigla_uf}, url=url)]


def consultar_ncm(ncm, data, url=None):
    return consultar("/ncm", {"ncm": ncm, "data": data}, url=url)


def consultar_cclasstrib(cclasstrib, data, url=None):
    return consultar(f"/classificacoes-tributarias/cbs-ibs/class-trib/{cclasstrib}", {"data": data}, url=url)


def ncm_aplicavel(ncm, cclasstrib, data, url=None):
    return consultar("/classificacoes-tributarias/ncm-aplicavel",
                     {"ncm": ncm, "cClassTrib": cclasstrib, "dataOcorrenciaFatoGerador": data}, url=url)


def montar_operacao(linhas, data_fato_gerador, uf, municipio,
                    cst=CST_PADRAO, cclasstrib=CCLASSTRIB_PADRAO, nominais=None):
    """Monta o payload da API.

    `linhas`: lista de dicts com 'ncm' (8 dígitos) e 'base' (valor da linha em R$).
    O `numero` de cada item é a posição na lista (1..n), para voltar à linha de origem.
    `data_fato_gerador`: date. `nominais`: dict cbs/ibsEstadual/ibsMunicipal (só 2027+).
    """
    itens = []
    for n, linha in enumerate(linhas, start=1):
        item = {"numero": n, "ncm": linha["ncm"], "cst": cst, "cClassTrib": cclasstrib,
                "baseCalculo": round(float(linha["base"]), 2)}
        if nominais:
            item["aliquotasNominais"] = dict(nominais)
        itens.append(item)
    return {
        "id": "mapa-cotacao",
        "versao": "1.0.0",
        "dhFatoGerador": f"{data_fato_gerador.isoformat()}T10:00:00-03:00",
        "municipio": int(municipio),
        "uf": uf,
        "itens": itens,
    }
