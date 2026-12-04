import json
import sys
from decimal import Decimal
from pathlib import Path

import pytest

import rtc_client as rc

FIX = Path(__file__).parent / "fixtures_rtc"


def _json(nome):
    return json.loads((FIX / nome).read_text(encoding="utf-8"))


def _headers(nome):
    h = {}
    for linha in (FIX / nome).read_text(encoding="utf-8").splitlines()[1:]:
        if ":" in linha:
            k, v = linha.split(":", 1)
            h[k.strip()] = v.strip()
    return h


HEADERS_OK = {"X-CALC-APP-VERSION": "1.7.3", "X-CALC-DB-VERSION": "V0074"}


def test_2026_calculado_bate_com_avaliacao():
    r = rc.interpretar_resposta(_json("r2026_obs.out"), HEADERS_OK, _json("operacao_2026_referencia.json"))
    assert r.ok
    assert [i.estado for i in r.itens] == ["CALCULADO", "CALCULADO"]
    assert [i.v_cbs for i in r.itens] == [Decimal("4.32"), Decimal("9.00")]
    assert r.total_cbs == Decimal("13.32")
    assert r.total_ibs == Decimal("1.48")
    assert not any(i.simulado for i in r.itens)


def test_2027_sem_nominais_na_api_vira_inconsistencia_mesmo_com_header_de_simulado():
    headers = _headers("r2027sem_obs.headers")
    assert "x-warning-dados-simulados" in {k.lower() for k in headers}
    r = rc.interpretar_resposta(_json("r2027sem_obs.out"), headers)
    assert not r.ok
    assert r.itens[0].estado == "INCONSISTENCIA_ENTRADA"
    assert r.itens[0].erros[0]["codigo"] == "REG-037"
    assert r.itens[0].v_cbs == Decimal("0")


def test_2027_com_nominais_e_simulado_mas_ok():
    r = rc.interpretar_resposta(_json("r2027nom_obs.out"), _headers("r2027nom_obs.headers"))
    assert r.ok
    item = r.itens[0]
    assert item.simulado
    assert (item.v_cbs, item.v_ibs_uf, item.v_ibs_mun, item.v_ibs) == (
        Decimal("42.24"), Decimal("0.24"), Decimal("0.24"), Decimal("0.48"))


def test_exemplo_de_quatro_itens_isola_o_item_com_erro():
    r = rc.interpretar_resposta(_json("ex_obs.out"), _headers("ex_obs.headers"))
    assert [i.ok for i in r.itens] == [True, True, True, False]
    assert r.itens[3].erros[0]["codigo"] == "REG-011"
    assert not r.ok
    assert r.total_is == Decimal("15.00")
    assert r.total_cbs == Decimal("56.76")
    assert r.total_ibs == Decimal("0.64")


def test_versao_antiga_e_recusada():
    with pytest.raises(rc.VersaoIncompativel):
        rc.interpretar_resposta(_json("r2026_obs.out"), {"X-CALC-APP-VERSION": "1.7.1"})


def test_versao_ausente_e_recusada():
    with pytest.raises(rc.VersaoIncompativel):
        rc.interpretar_resposta(_json("r2026_obs.out"), {})


def test_issue22_is_com_componentes_bc_e_bloqueado():
    codigos = [a.codigo for a in rc.validar_operacao(_json("issue22.json"))]
    assert "IS_COM_COMPONENTES_BC" in codigos


def test_issue23_cst_sem_ncm_nbs_e_bloqueado():
    codigos = [a.codigo for a in rc.validar_operacao(_json("issue23.json"))]
    assert "SEM_NCM_NBS" in codigos


def test_2027_sem_nominais_e_bloqueado_antes_da_api():
    codigos = [a.codigo for a in rc.validar_operacao(_json("operacao_2027_sem_nominais.json"))]
    assert codigos == ["NOMINAIS_OBRIGATORIAS"]


def test_2026_com_nominais_e_bloqueado():
    op = _json("operacao_2026_referencia.json")
    op["itens"][0]["aliquotasNominais"] = {"cbs": 8.8, "ibsEstadual": 0.05, "ibsMunicipal": 0.05}
    assert [a.codigo for a in rc.validar_operacao(op)] == ["NOMINAIS_PROIBIDAS"]


def test_operacoes_validas_nao_geram_alertas():
    assert rc.validar_operacao(_json("operacao_2026_referencia.json")) == []
    assert rc.validar_operacao(_json("operacao_2027_nominais_sem_erro.json")) == []


def test_calcular_nao_chama_a_api_quando_ha_bloqueio(monkeypatch):
    def nao_deveria(*a, **k):
        raise AssertionError("a API não deveria ser chamada")
    monkeypatch.setattr(rc.urllib.request, "urlopen", nao_deveria)
    r = rc.calcular(_json("operacao_2027_sem_nominais.json"))
    assert not r.ok
    assert r.itens == []
    assert r.alertas[0].bloqueante


def test_api_fora_do_ar_gera_erro_claro(monkeypatch):
    def falha(*a, **k):
        raise rc.urllib.error.URLError("conexão recusada")
    monkeypatch.setattr(rc.urllib.request, "urlopen", falha)
    with pytest.raises(rc.ErroCalculadora, match="indisponível"):
        rc.calcular(_json("operacao_2026_referencia.json"), url="http://x/api")


def test_memoria_e_aliquotas_efetivas_do_item_reduzido():
    r = rc.interpretar_resposta(_json("r2026_obs.out"), HEADERS_OK)
    item = r.itens[0]
    assert item.base == Decimal("1200.00")
    assert item.red_aliq == Decimal("60.00")
    assert (item.p_cbs, item.p_ibs_uf, item.p_ibs_mun) == (Decimal("0.36"), Decimal("0.04"), Decimal("0.00"))
    assert "Art. 129" in item.memoria["cbs"]
    assert item.total_tributos == Decimal("4.80")


def test_montar_operacao_numera_itens_e_so_poe_nominais_quando_informadas():
    import datetime
    linhas = [{"ncm": "33030020", "base": 1000.004}, {"ncm": "22030000", "base": 50}]
    op = rc.montar_operacao(linhas, datetime.date(2026, 12, 4), "PA", 1500107)
    assert [i["numero"] for i in op["itens"]] == [1, 2]
    assert op["itens"][0]["baseCalculo"] == 1000.0
    assert op["dhFatoGerador"] == "2026-12-04T10:00:00-03:00"
    assert op["municipio"] == 1500107 and op["uf"] == "PA"
    assert all("aliquotasNominais" not in i for i in op["itens"])
    assert rc.validar_operacao(op) == []

    op27 = rc.montar_operacao(linhas, datetime.date(2027, 1, 5), "PA", 1500107,
                              nominais={"cbs": 8.8, "ibsEstadual": 0.05, "ibsMunicipal": 0.05})
    assert all(i["aliquotasNominais"]["cbs"] == 8.8 for i in op27["itens"])
    assert rc.validar_operacao(op27) == []
