"""Botão "Analisar com IA" do Mapa de Cotação: leitura do custo real pela API da Anthropic.

Os cálculos vêm de custo_real.py; a IA só interpreta (ver ia_analise.py). A chamada acontece
apenas ao clicar no botão e o resultado fica na sessão até os dados mudarem.
"""
import hashlib
import json

import streamlit as st

import custo_real as cr
import ia_analise as ia


def _resultado_do_calculo(cotacoes, fichas):
    fornecedores = list(dict.fromkeys(cotacoes["Fornecedor Cotado"].astype(str)))
    p = cr.premissas_do_estado(st.session_state, fornecedores)
    linhas = cr.calcular_linhas(cotacoes, fichas, p)
    resumo = cr.resumo_por_fornecedor(linhas, p)
    escolhas = cr.escolha_por_item(linhas)
    por_valor, por_custo = cr.cenarios(escolhas, p)
    return p, resumo, escolhas, por_valor, por_custo


def secao_ia(cotacoes, fichas):
    """`cotacoes`: todas as cotações; `fichas`: {fornecedor: ficha} ou {}."""
    if cotacoes is None or cotacoes.empty:
        return
    st.markdown("---")
    st.subheader("🤖 Análise por IA do custo real")
    chave, modelo = ia.configuracao(st.secrets)
    if not chave:
        st.info("Para usar a análise por IA, cadastre a chave da API da Anthropic nos *secrets* do app "
                "(`ANTHROPIC_API_KEY`; opcional `ANTHROPIC_MODEL`). No Streamlit Cloud: Settings → Secrets. "
                "Localmente: `.streamlit/secrets.toml`. Não cole a chave no código nem em conversas.")
        return

    st.caption("A IA lê os números já calculados acima e aponta premissas duvidosas (principalmente as da Zona Franca "
               "de Manaus), monta um resumo e um checklist. Ela não recalcula totais e não escolhe o fornecedor. "
               "O que ela diz sobre a ZFM é hipótese a validar com o time tributário. "
               "Ao clicar, são enviados à Anthropic: nome, UF, regime e semáforo dos fornecedores e os valores "
               "(nunca CNPJ, contato, e-mail ou telefone).")

    fora = ia.uf_fora_do_am(fichas)
    if fora:
        st.warning("Fornecedores de fora do AM: " + "; ".join(fora[:6]) + (" …" if len(fora) > 6 else "")
                   + ". Se a remessa para a ZFM tiver IBS/CBS zerado, o crédito destacado deles seria zero, "
                     "e a premissa padrão (26,5% de crédito) superestima o crédito. Peça ao tributário para confirmar.")

    observacoes = st.text_area(
        "Contexto para a IA (opcional)", key="ia_observacoes", height=80,
        placeholder="Ex.: frete CIF, entrega em Manaus; os itens 3 e 7 são serviços; o fornecedor X é do Polo Industrial.")

    try:
        p, resumo, escolhas, por_valor, por_custo = _resultado_do_calculo(cotacoes, fichas)
    except Exception as e:
        st.error(f"Não foi possível preparar os dados para a IA: {type(e).__name__}: {e}")
        return
    payload = ia.montar_payload(resumo, escolhas, por_valor, por_custo, p, fichas)
    assinatura = hashlib.sha256(
        json.dumps([payload, observacoes, modelo], sort_keys=True, default=str).encode()).hexdigest()

    if st.button("🤖 Analisar com IA", key="ia_botao"):
        try:
            with st.spinner(f"Consultando {modelo}… pode levar alguns minutos."):
                st.session_state["ia_resultado"] = {
                    "assinatura": assinatura,
                    **ia.analisar(payload, observacoes, chave, modelo)}
        except ia.ErroIA as e:
            st.session_state.pop("ia_resultado", None)
            st.error(str(e))
        except Exception as e:
            st.session_state.pop("ia_resultado", None)
            st.error(f"Erro inesperado ao consultar a IA: {type(e).__name__}: {e}")

    resultado = st.session_state.get("ia_resultado")
    if resultado:
        if resultado["assinatura"] != assinatura:
            st.warning("Os dados ou as premissas mudaram desde esta análise. Clique em “Analisar com IA” para atualizar.")
        # "$" duplo vira fórmula LaTeX no Streamlit e estraga os valores em R$
        st.markdown(resultado["texto"].replace("\\$", "$").replace("$", "\\$"))
        st.caption(f"Modelo: {resultado['modelo']} · {resultado['tokens_entrada']:,} tokens de entrada, "
                   f"{resultado['tokens_saida']:,} de saída. Análise de apoio, não substitui o parecer tributário.")
