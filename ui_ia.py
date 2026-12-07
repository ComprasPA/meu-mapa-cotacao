"""Diagnóstico da IA no topo do Mapa de Cotação: automático ao carregar a cotação.

Os cálculos vêm de custo_real.py (inclusive os cenários favoráveis e desfavoráveis); a IA só
interpreta (ver ia_analise.py). A chamada acontece sozinha quando entra uma cotação nova.
Se o comprador mudar premissas ou o contexto depois, aparece o aviso e o botão "Atualizar
análise" (nada de chamar a API a cada clique). O mesmo conteúdo, já calculado, é reaproveitado
do cache por 24 h, então reabrir o mesmo arquivo não custa de novo.
"""
import hashlib
import json
import re

import pandas as pd
import streamlit as st

import custo_real as cr
import ia_analise as ia
from logica_cotacao import formatar_brl


def _resultado_do_calculo(cotacoes, fichas):
    fornecedores = list(dict.fromkeys(cotacoes["Fornecedor Cotado"].astype(str)))
    p = cr.premissas_do_estado(st.session_state, fornecedores)
    linhas = cr.calcular_linhas(cotacoes, fichas, p)
    resumo = cr.resumo_por_fornecedor(linhas, p)
    escolhas = cr.escolha_por_item(linhas)
    por_valor, por_custo = cr.cenarios(escolhas, p)
    return p, resumo, escolhas, por_valor, por_custo


def _brl(v):
    return (formatar_brl(v) or "R$ 0,00")


def tabela_cenarios(cenarios):
    """Cenários de sensibilidade em tabela (números do Python, sem IA)."""
    base = cenarios[0]["custo_real_rs"]
    linhas = []
    for c in cenarios:
        dif = c["custo_real_rs"] - base
        linhas.append({
            "Cenário": c["nome"],
            "O que muda": c["descricao"],
            "Custo real do pedido": _brl(c["custo_real_rs"]),
            "Diferença p/ base": "—" if abs(dif) < 0.005 else ("+ " if dif > 0 else "− ") + _brl(abs(dif)),
            "Quem leva os itens": " · ".join(f"{f} ({n})" for f, n in c["itens_por_fornecedor"].items()),
            "Itens que mudam de fornecedor": c["itens_que_mudam_vs_base"],
        })
    return pd.DataFrame(linhas)


def tabela_credito(resumo):
    """Quem gera mais crédito de IBS/CBS (números do Python, sem IA), do maior para o menor % da nota."""
    r = resumo.copy()
    r["_pct"] = r["Crédito aproveitável (R$)"] / r["Nota (R$)"].where(r["Nota (R$)"] > 0, 1.0) * 100
    r = r.sort_values(["_pct", "Crédito aproveitável (R$)"], ascending=False)
    return pd.DataFrame({
        "Fornecedor": r["Fornecedor"], "Regime": r["Regime"], "Semáforo": r["Semáforo"],
        "Nota": r["Nota (R$)"].map(_brl), "Crédito aproveitável": r["Crédito aproveitável (R$)"].map(_brl),
        "% da nota": r["_pct"].map(lambda v: f"{v:.1f}%".replace(".", ",")),
        "Custo real": r["Custo real (R$)"].map(_brl)})


@st.cache_data(ttl=24 * 3600, max_entries=50, show_spinner=False)
def _analisar_cacheado(payload_json, observacoes, modelo, _chave):
    """Mesmos dados + mesmo contexto + mesmo modelo = mesma resposta, sem nova cobrança."""
    return ia.analisar(json.loads(payload_json), observacoes, _chave, modelo)


def _hash(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def painel_ia(cotacoes, fichas, df_final=None):
    """Desenha o diagnóstico (chamar dentro de um container reservado no topo da página)."""
    if cotacoes is None or cotacoes.empty:
        return
    st.subheader("🤖 Diagnóstico da cotação")
    try:
        p, resumo, escolhas, por_valor, por_custo = _resultado_do_calculo(cotacoes, fichas)
        cenarios = cr.cenarios_de_sensibilidade(cotacoes, fichas, p)
    except Exception as e:
        st.error(f"Não foi possível preparar o diagnóstico: {type(e).__name__}: {e}")
        return

    st.markdown("**Cenários, do mais favorável ao mais prejudicial**")
    st.dataframe(tabela_cenarios(cenarios), hide_index=True, width="stretch")
    st.caption("Calculados pelo sistema com as premissas da aba Fornecedores e custo real. Os cenários de risco, de "
               "crédito não aproveitado e da ZFM são hipóteses de simulação, a validar com o time tributário.")

    st.markdown("**Quem gera mais crédito de IBS/CBS**")
    st.dataframe(tabela_credito(resumo), hide_index=True, width="stretch")

    chave, modelo = ia.configuracao(st.secrets)
    if not chave:
        st.info("A leitura da IA está desligada: falta a chave da API da Anthropic nos *secrets* do app "
                "(`ANTHROPIC_API_KEY`; opcional `ANTHROPIC_MODEL`). No Streamlit Cloud: Settings → Secrets. "
                "Não cole a chave no código nem em conversas.")
        return

    fora = ia.uf_fora_do_am(fichas)
    if fora:
        st.warning("Fornecedores de fora do AM: " + "; ".join(fora[:6]) + (" …" if len(fora) > 6 else "")
                   + ". Se a remessa para a ZFM tiver IBS/CBS zerado, o crédito destacado deles seria zero, "
                     "e a premissa padrão (26,5% de crédito) superestima o crédito. Veja o cenário da ZFM acima "
                     "e peça ao tributário para confirmar.")

    with st.expander("Contexto para a IA (opcional)"):
        observacoes = st.text_area(
            "Contexto", key="ia_observacoes", height=80, label_visibility="collapsed",
            placeholder="Ex.: frete CIF, entrega em Manaus; os itens 3 e 7 são serviços; o fornecedor X é do Polo Industrial.")

    payload = ia.montar_payload(resumo, escolhas, por_valor, por_custo, p, fichas,
                                cenarios=cenarios, historico=ia.resumo_historico(df_final))
    payload_json = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    assinatura = _hash([payload_json, observacoes, modelo])
    # "arquivo": o que identifica a cotação em si (não as premissas); muda = análise automática nova
    arquivo = _hash([cotacoes.astype(str).to_dict("records"),
                     {k: [v.get("Regime"), v.get("Semáforo"), v.get("UF")] for k, v in (fichas or {}).items()}])

    estado = st.session_state.get("ia_resultado")
    clicou = st.session_state.get("ia_botao", False)
    if clicou or estado is None or estado.get("arquivo") != arquivo:
        try:
            with st.spinner("A IA está lendo todos os cenários desta cotação… costuma levar de 30 a 90 segundos. "
                            "As demais informações já estão abaixo."):
                r = _analisar_cacheado(payload_json, observacoes, modelo, chave)
            estado = {"arquivo": arquivo, "assinatura": assinatura, **r}
        except ia.ErroIA as e:
            estado = {"arquivo": arquivo, "assinatura": assinatura, "erro": str(e)}
        except Exception as e:
            estado = {"arquivo": arquivo, "assinatura": assinatura,
                      "erro": f"Erro inesperado ao consultar a IA: {type(e).__name__}: {e}"}
        st.session_state["ia_resultado"] = estado

    if estado.get("erro"):
        st.error(estado["erro"])
    else:
        if estado["assinatura"] != assinatura:
            st.warning("As premissas, o contexto ou os dados mudaram desde esta leitura da IA. "
                       "Clique em “Atualizar análise” para refazê-la.")
        # Janela popup, fechada por padrão: a leitura é longa e quem quiser abre.
        with st.popover("🤖 Abrir a leitura da IA: melhor compra, crédito e cenários"):
            # a janela se ajusta ao conteúdo; esta linha invisível a deixa larga o bastante para ler
            st.markdown('<div style="width:min(900px, 80vw); height:0"></div>', unsafe_allow_html=True)
            # "$" duplo vira fórmula LaTeX no Streamlit e estraga os valores em R$;
            # títulos "##" ficam grandes demais dentro da janela, então viram "####".
            texto = estado["texto"].replace("\\$", "$").replace("$", "\\$")
            st.markdown(re.sub(r"(?m)^##\s+", "#### ", texto))
        st.caption(f"Modelo: {estado['modelo']} · {estado['tokens_entrada']:,} tokens de entrada, "
                   f"{estado['tokens_saida']:,} de saída. Análise de apoio, não substitui o parecer tributário. "
                   "Foram enviados à Anthropic só nome, UF, regime e semáforo dos fornecedores e os valores "
                   "(nunca CNPJ, contato, e-mail ou telefone).")
    st.button("🔄 Atualizar análise" if not estado.get("erro") else "🔄 Tentar de novo", key="ia_botao")
