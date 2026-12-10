"""Estimativa de CBS/IBS sem a calculadora da Receita (funciona no Streamlit Cloud).

Aplica alíquotas informadas sobre o valor cotado de cada item. Não consulta NCM
nem valida enquadramento: é uma estimativa de tributação integral. Quando a API
local da calculadora está no ar, o Mapa usa o cálculo oficial (ui_tributos.py).
"""
from decimal import ROUND_HALF_UP, Decimal

import pandas as pd

# Alíquotas de teste de 2026 (LC 214/2025): CBS 0,9% e IBS 0,1% (UF); município 0%.
ALIQUOTAS_2026 = {"cbs": Decimal("0.9"), "ibs_uf": Decimal("0.1"), "ibs_mun": Decimal("0")}
CENTAVO = Decimal("0.01")


# IBS de 2027 e 2028 (LC 214/2025, art. 344): 0,05% estadual + 0,05% municipal. A CBS é a alíquota de referência
# fixada por resolução do Senado menos 0,1 ponto percentual (art. 347): não está na lei, o usuário informa.
ALIQUOTAS_2027_2028 = {"cbs": Decimal("0"), "ibs_uf": Decimal("0.05"), "ibs_mun": Decimal("0.05")}


def aliquotas_padrao(ano):
    """2026: CBS 0,9% e IBS 0,1% (arts. 343 e 346). 2027-2028: IBS 0,05% + 0,05% (art. 344) e CBS a informar.
    De 2029 em diante o IBS sobe por etapas conforme resolução do Senado: zeradas até o usuário informar."""
    if ano <= 2026:
        return dict(ALIQUOTAS_2026)
    if ano <= 2028:
        return dict(ALIQUOTAS_2027_2028)
    return {"cbs": Decimal("0"), "ibs_uf": Decimal("0"), "ibs_mun": Decimal("0")}


def _dec(valor):
    return Decimal(str(valor))


def _arredonda(valor):
    return valor.quantize(CENTAVO, rounding=ROUND_HALF_UP)


def calcular(df_final, aliquotas):
    """Tabela por item no mesmo formato de tributos_mapa.tabela_resultado.

    `aliquotas` = {"cbs", "ibs_uf", "ibs_mun"} em % (Decimal ou número).
    Base = Valor Cotado (R$) x Qtd. Itens sem valor cotado ficam de fora.
    """
    p_cbs = _dec(aliquotas["cbs"])
    p_ibs = _dec(aliquotas["ibs_uf"]) + _dec(aliquotas["ibs_mun"])
    registros = []
    for _, row in df_final.iterrows():
        base = _dec(row["Valor Cotado (R$)"]) * _dec(row["Qtd"])
        if base <= 0:
            continue
        v_cbs = _arredonda(base * p_cbs / 100)
        v_ibs = _arredonda(base * p_ibs / 100)
        registros.append({
            "Item": row["Item"],
            "Código": row["Código"],
            "Descrição": row["Descrição"],
            "Fornecedor": row["Fornecedor Cotado"],
            "Base (R$)": float(_arredonda(base)),
            "CBS (%)": float(p_cbs),
            "IBS (%)": float(p_ibs),
            "CBS (R$)": float(v_cbs),
            "IBS (R$)": float(v_ibs),
            "Total tributos (R$)": float(v_cbs + v_ibs),
        })
    return pd.DataFrame(registros)
