"""Dados dos fornecedores da cotação, com semáforo de aptidão para compra.

Lê CadastroFornecedores e SituacaoFiscal da mesma planilha do Portal de Compras
(mesma conta de serviço do restante do Mapa). Se a leitura falhar, o Mapa segue
funcionando sem o semáforo.
"""
import pandas as pd
import streamlit as st

import custo_real as cr
import fornecedores_situacao as fs


def _aba_para_df(spreadsheet, titulo):
    dados = spreadsheet.worksheet(titulo).get_all_values()
    if not dados:
        return pd.DataFrame()
    cab = [str(c).strip() for c in dados[0]]
    linhas = [(list(r) + [""] * len(cab))[:len(cab)] for r in dados[1:]]
    return pd.DataFrame(linhas, columns=cab, dtype=str).fillna("")


@st.cache_data(ttl=600, show_spinner=False)
def _carregar_bases(_client, file_id):
    """(cadastro, situação fiscal, erro). O client não entra na chave do cache."""
    try:
        planilha = _client.open_by_key(file_id)
        return _aba_para_df(planilha, "CadastroFornecedores"), _aba_para_df(planilha, "SituacaoFiscal"), ""
    except Exception as e:  # sem permissão, aba ausente ou limite de leitura do Google
        return None, None, f"{type(e).__name__}: {e}"


def fichas_dos_fornecedores(nomes, client, file_id):
    """{nome: ficha} dos fornecedores da cotação, ou {} se as bases não puderam ser lidas."""
    cadastro, situacao, erro = _carregar_bases(client, file_id)
    if erro or cadastro is None:
        return {}, erro or "cadastro indisponível"
    fichas = fs.montar_fichas(list(nomes), cadastro, situacao)
    return {f["Fornecedor"]: f for f in fichas}, ""


def secao_fornecedores(fichas, erro=""):
    """Tabela com semáforo, situação e contato de cada fornecedor da cotação."""
    st.markdown("---")
    st.subheader("🚦 Fornecedores da cotação — condição para compra")
    if not fichas:
        st.caption(f"Dados dos fornecedores indisponíveis no momento ({erro}).")
        return
    st.caption("🟢 Apto para compra · 🟡 Apto com ressalva (regularidade a confirmar, MEI ou Simples, puro ou híbrido) · "
               "🔴 Não apto (cadastro irregular ou pendência fiscal) · ⚪ Não avaliado (fora do cadastro ou "
               "sem consulta fiscal). Fonte: abas CadastroFornecedores e SituacaoFiscal.")
    tabela = fs.tabela_fichas(list(fichas.values()))
    contagem = tabela["Semáforo"].value_counts()
    cols = st.columns(4)
    for col, nome in zip(cols, ("Verde", "Amarelo", "Vermelho", "Sem dados")):
        col.metric(f"{fs.ICONES[nome]} {fs.LEITURA[nome]}", int(contagem.get(nome, 0)))
    vermelhos = tabela[tabela["Semáforo"] == "Vermelho"]
    if not vermelhos.empty:
        st.error("Fornecedor(es) não apto(s) na cotação: "
                 + "; ".join(f"{r['Fornecedor']} ({r['Motivo']})" for _, r in vermelhos.iterrows()))
    ordem = {"Vermelho": 0, "Sem dados": 1, "Amarelo": 2, "Verde": 3}
    tabela = tabela.sort_values("Semáforo", key=lambda s: s.map(ordem), kind="stable")
    # Simples sempre com "puro" ou "híbrido" (ou a nota de que o cadastro não informa qual)
    tabela["Regime"] = [r if (c := cr.classificar_regime(r)) not in (cr.SIMPLES, cr.SIMPLES_PURO, cr.SIMPLES_HIBRIDO)
                        else c for r in tabela["Regime"]]
    st.dataframe(
        tabela[["", "Leitura", "Fornecedor", "CNPJ", "Situação cadastral", "Regime", "CND", "Protestos",
                "Motivo", "Consultado em", "Contato", "Vendedor", "E-mail"]],
        hide_index=True, use_container_width=True)
