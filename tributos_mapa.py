"""Ponte entre o df_final do Mapa de Cotação e a calculadora RTC (sem Streamlit)."""
import pandas as pd

ROTULO_ESTADO = {
    "CALCULADO": "Calculado",
    "CALCULO_SIMULADO": "Simulado (2027+)",
    "INCONSISTENCIA_ENTRADA": "Erro na entrada",
}


def preparar_linhas(df_final, ncm_por_codigo):
    """Separa as linhas de df_final em com NCM (viram itens da operação) e sem NCM.

    Retorna (linhas, posicoes, sem_ncm): `linhas` no formato de montar_operacao
    (ncm + base = Valor Cotado x Qtd), `posicoes` o índice de df_final de cada
    uma (o item N da API é posicoes[N-1]) e `sem_ncm` o df das linhas sem NCM.
    """
    linhas, posicoes, sem = [], [], []
    for pos, row in df_final.iterrows():
        ncm = ncm_por_codigo.get(row["Código"])
        if not ncm:
            sem.append(pos)
            continue
        linhas.append({"ncm": ncm, "base": float(row["Valor Cotado (R$)"]) * float(row["Qtd"])})
        posicoes.append(pos)
    return linhas, posicoes, df_final.loc[sem]


def tabela_resultado(df_final, posicoes, linhas, resultado):
    """Uma linha por item calculado, com valores numéricos (Decimal -> float)."""
    registros = []
    for item in resultado.itens:
        pos = posicoes[item.numero - 1]
        origem = df_final.loc[pos]
        erro = "; ".join(f"{e['codigo']}: {e['detalhe']}" for e in item.erros)
        registros.append({
            "Item": origem["Item"],
            "Código": origem["Código"],
            "Descrição": origem["Descrição"],
            "Fornecedor": origem["Fornecedor Cotado"],
            "NCM": linhas[item.numero - 1]["ncm"],
            "Base (R$)": float(linhas[item.numero - 1]["base"]),
            "CBS (%)": float(item.p_cbs) if item.ok else None,
            "IBS (%)": float(item.p_ibs_uf + item.p_ibs_mun) if item.ok else None,
            "CBS (R$)": float(item.v_cbs) if item.ok else None,
            "IBS (R$)": float(item.v_ibs) if item.ok else None,
            "Total tributos (R$)": float(item.total_tributos) if item.ok else None,
            "Status": ROTULO_ESTADO.get(item.estado, item.estado),
            "Observação": erro,
        })
    return pd.DataFrame(registros)


def resumo_por_fornecedor(tabela):
    calculados = tabela[tabela["Total tributos (R$)"].notna()]
    if calculados.empty:
        return pd.DataFrame(columns=["Fornecedor", "Base (R$)", "CBS (R$)", "IBS (R$)", "Total tributos (R$)"])
    return (calculados.groupby("Fornecedor")[["Base (R$)", "CBS (R$)", "IBS (R$)", "Total tributos (R$)"]]
            .sum().sort_values("Total tributos (R$)", ascending=False).reset_index())
