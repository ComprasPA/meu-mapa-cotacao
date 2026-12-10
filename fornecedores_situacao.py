"""Dados e semáforo dos fornecedores da cotação (sem Streamlit).

Junta três fontes da planilha do Portal de Compras:
- CadastroFornecedores: nome, CNPJ, regime, contato, e-mail;
- SituacaoFiscal: situação cadastral, CND, protestos e SEMAFORO (já calculado pelo
  agente de regime tributário, pelos critérios da aba Semáforo do encontro de compras).

Semáforo: Verde = apto para compra; Amarelo = apto com ressalva (regularidade a
confirmar, MEI, Simples); Vermelho = não apto (cadastro irregular ou pendência
fiscal). Sem registro = fornecedor que ainda não foi avaliado.
"""
import difflib
import re
import unicodedata

import pandas as pd

ICONES = {"Verde": "🟢", "Amarelo": "🟡", "Vermelho": "🔴", "Sem dados": "⚪"}
LEITURA = {
    "Verde": "Apto para compra",
    "Amarelo": "Apto com ressalva",
    "Vermelho": "Não apto para compra",
    "Sem dados": "Não avaliado",
}
_SUFIXOS = {"LTDA", "ME", "EPP", "EIRELI", "SA", "SS", "LT", "LTD"}


def normalizar_nome(nome):
    """Maiúsculas, sem acento, sem pontuação e sem sufixo societário (LTDA, ME, EIRELI...)."""
    txt = unicodedata.normalize("NFKD", str(nome or "")).encode("ascii", "ignore").decode().upper()
    txt = txt.replace("&", " E ")
    palavras = [p for p in re.sub(r"[^A-Z0-9]+", " ", txt).split() if p]
    while palavras:
        if palavras[-1] in _SUFIXOS:
            palavras.pop()
        elif palavras[-2:] == ["S", "A"]:
            del palavras[-2:]
        else:
            break
    return " ".join(palavras)


def so_digitos(valor):
    return re.sub(r"\D", "", str(valor or ""))


def cnpj_14(valor):
    d = so_digitos(valor)
    return d.zfill(14) if d else ""


def formatar_cnpj(valor):
    d = cnpj_14(valor)
    if len(d) != 14:
        return str(valor or "")
    return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"


def _indice_cadastro(cadastro):
    """{nome normalizado: linha do cadastro}; em empate de nome vale a primeira com CNPJ."""
    indice = {}
    for _, row in cadastro.iterrows():
        chave = normalizar_nome(row.get("FORNECEDOR", ""))
        if not chave:
            continue
        atual = indice.get(chave)
        if atual is None or (not cnpj_14(atual.get("CNPJ")) and cnpj_14(row.get("CNPJ"))):
            indice[chave] = row
    return indice


def localizar_no_cadastro(nome, indice):
    """Acha o fornecedor no cadastro: nome igual, depois um contido no outro, depois quase igual."""
    chave = normalizar_nome(nome)
    if not chave:
        return None
    if chave in indice:
        return indice[chave]
    if len(chave) >= 8:
        contidos = [k for k in indice if len(k) >= 8 and (k.startswith(chave) or chave.startswith(k))]
        if len(contidos) == 1:
            return indice[contidos[0]]
    parecidos = difflib.get_close_matches(chave, list(indice), n=2, cutoff=0.92)
    if len(parecidos) == 1:
        return indice[parecidos[0]]
    return None


def _indice_situacao(situacao):
    if situacao is None or situacao.empty:
        return {}, {}
    por_cnpj, por_nome = {}, {}
    for _, row in situacao.iterrows():
        cnpj = cnpj_14(row.get("CNPJ"))
        if cnpj:
            por_cnpj[cnpj] = row
        nome = normalizar_nome(row.get("NOME", ""))
        if nome:
            por_nome.setdefault(nome, row)
    return por_cnpj, por_nome


UFS = {"AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO", "MA", "MG", "MS", "MT", "PA", "PB", "PE", "PI",
       "PR", "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO"}


def uf_do_endereco(endereco):
    """UF do fornecedor a partir do endereço do cadastro ('' se não der para identificar).

    Procura a sigla de duas letras mais perto do fim do texto (ignora CEP e país), por exemplo
    'RUA X, 10, CENTRO, MANAUS - AM, 69000-000' -> 'AM'.
    """
    texto = str(endereco or "").upper()
    for sigla in reversed(re.findall(r"(?<![A-Z0-9])([A-Z]{2})(?![A-Z0-9])", texto)):
        if sigla in UFS:
            return sigla
    return ""


def em_manaus(endereco):
    """True se o endereço do cadastro é de Manaus/AM (dentro da Zona Franca de Manaus, para fins de crédito)."""
    texto = unicodedata.normalize("NFKD", str(endereco or "")).encode("ascii", "ignore").decode().upper()
    return bool(re.search(r"(?<![A-Z])MANAUS(?![A-Z])", texto)) and uf_do_endereco(endereco) == "AM"


def montar_fichas(nomes, cadastro, situacao):
    """Uma ficha por fornecedor da cotação, na ordem recebida.

    Cada ficha: Semáforo, Leitura, Fornecedor, CNPJ, Situação cadastral, Regime, CND,
    Protestos, Motivo, Consultado em, Contato, Vendedor, E-mail, Telefone fixo.
    Fornecedor sem cadastro ou sem consulta fiscal sai como "Sem dados".
    """
    indice_cad = _indice_cadastro(cadastro) if cadastro is not None else {}
    por_cnpj, por_nome = _indice_situacao(situacao)
    fichas = []
    for nome in nomes:
        cad = localizar_no_cadastro(nome, indice_cad)
        cnpj = cnpj_14(cad.get("CNPJ")) if cad is not None else ""
        sit = por_cnpj.get(cnpj) if cnpj else None
        if sit is None:
            sit = por_nome.get(normalizar_nome(nome))
            if sit is not None and not cnpj:
                cnpj = cnpj_14(sit.get("CNPJ"))
        semaforo = str(sit.get("SEMAFORO", "")).strip() if sit is not None else ""
        if semaforo not in ICONES or semaforo == "Sem dados":
            semaforo = "Sem dados"
        if semaforo == "Sem dados":
            motivo = ("fornecedor não localizado no cadastro" if cad is None and sit is None
                      else "sem consulta de situação fiscal")
        else:
            motivo = str(sit.get("MOTIVO_SEMAFORO", "")).strip()
        regime = str(cad.get("REGIME_TRIBUTARIO", "")).strip() if cad is not None else ""
        if not regime and sit is not None:
            regime = str(sit.get("REGIME_RECEITA", "")).strip()
        fichas.append({
            "Semáforo": semaforo,
            "Leitura": LEITURA[semaforo],
            "Fornecedor": nome,
            "CNPJ": formatar_cnpj(cnpj) if cnpj else "",
            "Situação cadastral": str(sit.get("SITUACAO_CADASTRAL", "")).strip() if sit is not None else "",
            "Regime": regime,
            "CND": str(sit.get("CND", "")).strip() if sit is not None else "",
            "Protestos": str(sit.get("PROTESTOS", "")).strip() if sit is not None else "",
            "Motivo": motivo,
            "Consultado em": str(sit.get("CONSULTADO_EM", "")).strip() if sit is not None else "",
            "Contato": str(cad.get("CONTATO", "")).strip() if cad is not None else "",
            "Vendedor": str(cad.get("VENDEDOR", "")).strip() if cad is not None else "",
            "E-mail": str(cad.get("EMAIL", "")).strip() if cad is not None else "",
            "Telefone fixo": str(cad.get("TELEFONE_FIXO", "")).strip() if cad is not None else "",
            "UF": uf_do_endereco(cad.get("ENDERECO", "")) if cad is not None else "",
            "Manaus": em_manaus(cad.get("ENDERECO", "")) if cad is not None else False,
        })
    return fichas


def tabela_fichas(fichas):
    df = pd.DataFrame(fichas)
    if df.empty:
        return df
    df.insert(0, "", df["Semáforo"].map(ICONES))
    return df


def icone(ficha_por_nome, nome):
    return ICONES.get(ficha_por_nome.get(nome, {}).get("Semáforo", "Sem dados"), ICONES["Sem dados"])
