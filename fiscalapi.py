"""Sugestão de Simples puro ou híbrido pela FiscalAPI (sem Streamlit).

O cadastro do fornecedor (REGIME_TRIBUTARIO) sempre manda. Só quando ele traz "Simples Nacional" sem
dizer se é puro ou híbrido, o Mapa pergunta à FiscalAPI se o CNPJ optou pelo regime regular de IBS/CBS
(Consulta Optantes da Receita): optou = híbrido, não optou = puro. Resultado é SUGESTÃO, rotulado assim.

Endpoint: GET https://api.fiscalapi.com.br/api/consultar-simples-nacional?cnpj=<14 dígitos>,
chave no header X-API-Key (secret FISCALAPI_KEY). Cada consulta é cobrada (inclusive a servida do
cache deles), por isso o Mapa só consulta quem precisa e guarda o resultado por 7 dias.
"""
import json
import re
import urllib.error
import urllib.parse
import urllib.request

URL = "https://api.fiscalapi.com.br/api/consultar-simples-nacional"
HIBRIDO, PURO = "hibrido", "puro"


class ErroFiscalAPI(Exception):
    """Falha ao consultar (chave inválida, saldo, fonte fora do ar...); a mensagem é para o log/aviso."""


def chave_dos_secrets(secrets):
    """FISCALAPI_KEY na raiz dos secrets ou em [fiscalapi] api_key; '' se não configurada."""
    try:
        if "FISCALAPI_KEY" in secrets:
            return str(secrets["FISCALAPI_KEY"]).strip()
        if "fiscalapi" in secrets and "api_key" in secrets["fiscalapi"]:
            return str(secrets["fiscalapi"]["api_key"]).strip()
    except Exception:
        pass
    return ""


def interpretar(resposta):
    """HIBRIDO, PURO ou None (None = não é do Simples ou a Receita não informou)."""
    if not isinstance(resposta, dict) or resposta.get("optante_simples") is False:
        return None
    optou = (resposta.get("regime_regular_ibs_cbs") or {}).get("optou")
    if optou is True:
        return HIBRIDO
    if optou is False:
        return PURO
    return None


def consultar(cnpj, chave, timeout=20, abrir=urllib.request.urlopen):
    """Modalidade sugerida para o CNPJ: HIBRIDO, PURO ou None. Levanta ErroFiscalAPI em falha."""
    n = re.sub(r"\D", "", str(cnpj or ""))
    if len(n) != 14 or not chave:
        return None
    req = urllib.request.Request(f"{URL}?{urllib.parse.urlencode({'cnpj': n})}",
                                 headers={"X-API-Key": chave, "Accept": "application/json"})
    try:
        with abrir(req, timeout=timeout) as r:
            return interpretar(json.loads(r.read().decode("utf-8")))
    except urllib.error.HTTPError as e:
        if e.code == 404:  # CNPJ_NAO_ENCONTRADO
            return None
        raise ErroFiscalAPI(f"FiscalAPI respondeu {e.code}") from e
    except (urllib.error.URLError, TimeoutError, ValueError, OSError) as e:
        raise ErroFiscalAPI(f"{type(e).__name__}: {e}") from e
