import io
import json
import urllib.error

import pytest

import custo_real as cr
import fiscalapi as fa


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _abrir(corpo, capturar=None):
    def abrir(req, timeout=None):
        if capturar is not None:
            capturar.append(req)
        return _Resp(json.dumps(corpo).encode())
    return abrir


def test_interpretar():
    assert fa.interpretar({"optante_simples": True, "regime_regular_ibs_cbs": {"optou": True}}) == fa.HIBRIDO
    assert fa.interpretar({"optante_simples": True, "regime_regular_ibs_cbs": {"optou": False}}) == fa.PURO
    assert fa.interpretar({"optante_simples": True, "regime_regular_ibs_cbs": {"optou": None}}) is None
    assert fa.interpretar({"optante_simples": False, "regime_regular_ibs_cbs": {"optou": False}}) is None
    assert fa.interpretar({"optante_simples": True}) is None
    assert fa.interpretar(None) is None


def test_consultar_manda_chave_no_header_e_cnpj_so_com_digitos():
    capt = []
    r = fa.consultar("11.222.333/0001-44", "fapi_x",
                     abrir=_abrir({"optante_simples": True, "regime_regular_ibs_cbs": {"optou": True}}, capt))
    assert r == fa.HIBRIDO
    assert "cnpj=11222333000144" in capt[0].full_url
    assert capt[0].get_header("X-api-key") == "fapi_x"


def test_consultar_sem_chave_ou_cnpj_invalido_nem_chama_a_api():
    def nunca(*a, **k):
        raise AssertionError("não devia chamar")
    assert fa.consultar("11222333000144", "", abrir=nunca) is None
    assert fa.consultar("123", "k", abrir=nunca) is None


def test_consultar_404_vira_none_e_outros_erros_levantam():
    def http(codigo):
        def abrir(req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, codigo, "x", {}, None)
        return abrir
    assert fa.consultar("11222333000144", "k", abrir=http(404)) is None
    with pytest.raises(fa.ErroFiscalAPI):
        fa.consultar("11222333000144", "k", abrir=http(402))
    with pytest.raises(fa.ErroFiscalAPI):
        fa.consultar("11222333000144", "k", abrir=lambda r, timeout=None: (_ for _ in ()).throw(TimeoutError("t")))


def test_chave_dos_secrets():
    assert fa.chave_dos_secrets({"FISCALAPI_KEY": " abc "}) == "abc"
    assert fa.chave_dos_secrets({"fiscalapi": {"api_key": "k2"}}) == "k2"
    assert fa.chave_dos_secrets({}) == ""


def test_cadastro_informado_vence_a_sugestao_da_api():
    sug = {cr.CHAVE_SUGESTAO_API: "hibrido"}
    assert cr.regime_da_ficha({"Regime": "Simples Nacional puro", **sug}) == cr.SIMPLES_PURO
    assert cr.regime_da_ficha({"Regime": "Simples Nacional híbrido", **{cr.CHAVE_SUGESTAO_API: "puro"}}) == cr.SIMPLES_HIBRIDO
    assert cr.regime_da_ficha({"Regime": "Lucro Real", **sug}) == cr.REGULAR


def test_sem_informacao_no_cadastro_usa_a_sugestao_da_api():
    assert cr.regime_da_ficha({"Regime": "Simples Nacional", cr.CHAVE_SUGESTAO_API: "hibrido"}) == cr.SIMPLES_HIBRIDO_API
    assert cr.regime_da_ficha({"Regime": "Simples Nacional", cr.CHAVE_SUGESTAO_API: "puro"}) == cr.SIMPLES_PURO_API
    assert cr.regime_da_ficha({"Regime": "Simples Nacional"}) == cr.SIMPLES


def test_credito_com_sugestao_da_api():
    p = cr.Premissas()
    cheio = 1000 * 26.5 / 126.5
    assert cr.credito_da_nota(1000, cr.SIMPLES_HIBRIDO_API, p)[1] == pytest.approx(cheio)
    assert cr.credito_da_nota(1000, cr.SIMPLES_PURO_API, p)[1] == pytest.approx(60.0)
