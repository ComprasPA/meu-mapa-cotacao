from decimal import Decimal

import pandas as pd

import tributos_estimativa as te


def _df():
    return pd.DataFrame([
        {"Item": "1", "Código": "0000000001", "Descrição": "Parafuso", "Qtd": 100.0,
         "Fornecedor Cotado": "Forn A", "Valor Cotado (R$)": 12.0},
        {"Item": "2", "Código": "0000000002", "Descrição": "Sem preço", "Qtd": 5.0,
         "Fornecedor Cotado": "Forn B", "Valor Cotado (R$)": 0.0},
        {"Item": "3", "Código": "0000000003", "Descrição": "Porca", "Qtd": 10.0,
         "Fornecedor Cotado": "Forn A", "Valor Cotado (R$)": 5.0},
    ])


def test_aliquotas_padrao_2026_2027_2028_e_depois():
    # 2026 (LC 214, arts. 343 e 346): CBS 0,9% e IBS 0,1% (estadual)
    assert te.aliquotas_padrao(2026) == {"cbs": Decimal("0.9"), "ibs_uf": Decimal("0.1"), "ibs_mun": Decimal("0")}
    # 2027 e 2028 (art. 344): IBS 0,05% estadual + 0,05% municipal; a CBS depende do Senado (art. 347): fica a informar
    for ano in (2027, 2028):
        assert te.aliquotas_padrao(ano) == {"cbs": Decimal("0"), "ibs_uf": Decimal("0.05"), "ibs_mun": Decimal("0.05")}
    # 2029 em diante: o IBS sobe por etapas via resolução do Senado, nada é presumido
    assert all(v == 0 for v in te.aliquotas_padrao(2029).values())


def test_calcula_cbs_e_ibs_sobre_valor_cotado_vezes_qtd():
    t = te.calcular(_df(), te.aliquotas_padrao(2026))
    assert list(t["Item"]) == ["1", "3"]  # item sem valor cotado fica de fora
    assert list(t["Base (R$)"]) == [1200.0, 50.0]
    assert list(t["CBS (R$)"]) == [10.8, 0.45]
    assert list(t["IBS (R$)"]) == [1.2, 0.05]
    assert list(t["Total tributos (R$)"]) == [12.0, 0.5]


def test_arredonda_para_centavo_meio_para_cima():
    df = pd.DataFrame([{"Item": "1", "Código": "1", "Descrição": "x", "Qtd": 1.0,
                        "Fornecedor Cotado": "F", "Valor Cotado (R$)": 0.55}])
    t = te.calcular(df, {"cbs": 0.9, "ibs_uf": 0.1, "ibs_mun": 0})
    assert t["CBS (R$)"][0] == 0.0 and t["IBS (R$)"][0] == 0.0
    t = te.calcular(df.assign(**{"Valor Cotado (R$)": 5.5}), {"cbs": 0.9, "ibs_uf": 0.1, "ibs_mun": 0})
    assert t["CBS (R$)"][0] == 0.05  # 0,0495 -> 0,05


def test_ibs_soma_estadual_e_municipal():
    t = te.calcular(_df().iloc[[0]], {"cbs": 0, "ibs_uf": 0.1, "ibs_mun": 0.2})
    assert t["IBS (%)"][0] == 0.30000000000000004 or abs(t["IBS (%)"][0] - 0.3) < 1e-9
    assert t["IBS (R$)"][0] == 3.6
