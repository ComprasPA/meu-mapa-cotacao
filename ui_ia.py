"""Diagnóstico da IA no topo do Mapa de Cotação: automático ao carregar a cotação.

Os cálculos vêm de custo_real.py (inclusive os cenários favoráveis e desfavoráveis); a IA só
interpreta (ver ia_analise.py). A chamada acontece sozinha quando entra uma cotação nova.
Se o comprador mudar premissas ou o contexto depois, aparece o aviso e o botão "Atualizar
análise" (nada de chamar a API a cada clique). O mesmo conteúdo, já calculado, é reaproveitado
do cache por 24 h, então reabrir o mesmo arquivo não custa de novo.
"""
import hashlib
import html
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


def tabela_credito(resumo, total_itens=None):
    """Quem gera mais crédito de IBS/CBS (números do Python, sem IA), do maior para o menor % da nota.

    Considera TODAS as cotações do arquivo (não só o pedido recomendado). `total_itens`: quantos itens a
    cotação tem; com ele, a coluna "Itens cotados" sai no formato 05/10."""
    r = resumo.copy()
    nota = r["Nota (R$)"].where(r["Nota (R$)"] > 0, 1.0)
    r["_pct"] = r["Crédito aproveitável (R$)"] / nota * 100
    r["_pct_ibs"] = r["Crédito IBS (R$)"] / nota * 100
    r["_pct_cbs"] = r["Crédito CBS (R$)"] / nota * 100
    _pct = lambda v: f"{v:.1f}%".replace(".", ",")
    r = r.sort_values(["_pct", "Crédito aproveitável (R$)"], ascending=False)
    # casas preenchidas com zero (05/18, 10/18): pelo menos 2 dígitos, ou os do total se for maior
    larg = max(2, len(str(int(total_itens)))) if total_itens else 0
    itens = (r["Itens cotados"].map(lambda n: f"{int(n):0{larg}d}/{int(total_itens):0{larg}d}") if total_itens
             else r["Itens cotados"].map(lambda n: str(int(n))))
    return pd.DataFrame({
        "Fornecedor": r["Fornecedor"], "Regime": r["Regime"], "Semáforo": r["Semáforo"],
        "Itens cotados": itens,
        "Nota": r["Nota (R$)"].map(_brl),
        "Crédito IBS": r["Crédito IBS (R$)"].map(_brl), "IBS (% da nota)": r["_pct_ibs"].map(_pct),
        "Crédito CBS": r["Crédito CBS (R$)"].map(_brl), "CBS (% da nota)": r["_pct_cbs"].map(_pct),
        "Custo real": r["Custo real (R$)"].map(_brl)})


CORES_PADRAO = {"th_bg": "#f1f3f5", "th_text": "#1f2c34", "td_text": "#000000", "row_bg": "#ffffff",
                "td_border": "#d9d9d9", "expander_header_bg": "#f8f9fa"}


def html_tabela(df, cores=None):
    """Tabela HTML com as cores do tema do app. O st.dataframe segue o tema do sistema operacional
    e fica escuro num app claro (e vice-versa); esta não depende do sistema."""
    c = {**CORES_PADRAO, **{k: v for k, v in (cores or {}).items() if k in CORES_PADRAO}}

    def cel(v):
        # "$" duplo vira fórmula LaTeX no markdown do Streamlit: usar a entidade HTML
        return html.escape(str(v)).replace("$", "&#36;")
    cab = "".join(f"<th>{cel(h)}</th>" for h in df.columns)
    corpo = "".join("<tr>" + "".join(f"<td>{cel(v)}</td>" for v in linha) + "</tr>"
                    for linha in df.itertuples(index=False))
    css = (f"<style>.tab-ia{{width:100%;overflow-x:auto}}"
           f".tab-ia table{{width:100%;border-collapse:collapse;font-size:13px;border:1px solid {c['td_border']}}}"
           f".tab-ia th{{background:{c['th_bg']};color:{c['th_text']};text-align:left;padding:6px 10px;"
           f"border:1px solid {c['td_border']}}}"
           f".tab-ia td{{background:{c['row_bg']};color:{c['td_text']};padding:5px 10px;border:1px solid {c['td_border']}}}"
           f".tab-ia tr:nth-child(even) td{{background:{c['expander_header_bg']}}}</style>")
    return f'{css}<div class="tab-ia"><table><thead><tr>{cab}</tr></thead><tbody>{corpo}</tbody></table></div>'


@st.cache_data(ttl=24 * 3600, max_entries=50, show_spinner=False)
def _analisar_cacheado(payload_json, observacoes, modelo, _chave):
    """Mesmos dados + mesmo contexto + mesmo modelo = mesma resposta, sem nova cobrança."""
    return ia.analisar(json.loads(payload_json), observacoes, _chave, modelo)


@st.dialog("🤖 Diagnóstico da IA", width="large")
def _janela_ia(texto):
    """Leitura da IA numa janela modal centralizada (o container com chave libera esta janela no CSS do app)."""
    with st.container(key="dialogo_ia"):
        # "$" duplo vira fórmula LaTeX no Streamlit e estraga os valores em R$;
        # títulos "##" ficam grandes demais dentro da janela, então viram "####".
        texto = texto.replace("\\$", "$").replace("$", "\\$")
        st.markdown(re.sub(r"(?m)^##\s+", "#### ", texto))


def _hash(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def painel_ia(cotacoes, fichas, df_final=None, cores=None):
    """Desenha o diagnóstico (chamar dentro de um container reservado no topo da página).

    `cores`: cores do tema do app (th_bg, th_text, td_text, row_bg, td_border, expander_header_bg).
    """
    if cotacoes is None or cotacoes.empty:
        return
    chave, modelo = ia.configuracao(st.secrets)
    st.subheader("🤖 Diagnóstico da cotação")
    # Botão da IA no canto direito, logo acima da tabela: desabilitado enquanto a IA lê, vira popup quando pronta.
    c_titulo, c_botao = st.columns([0.75, 0.25], vertical_alignment="bottom")
    c_titulo.markdown("**Cenários, do mais favorável ao mais prejudicial**")
    # container com chave: o CSS do app o alinha à direita (div.st-key-ia_topo)
    slot_ia = c_botao.container(key="ia_topo").empty()
    if chave:
        slot_ia.button("🤖 Diagnóstico da IA (gerando…)", disabled=True, key="ia_slot_gerando")
    try:
        p, resumo, escolhas, por_valor, por_custo = _resultado_do_calculo(cotacoes, fichas)
        cenarios = cr.cenarios_de_sensibilidade(cotacoes, fichas, p)
    except Exception as e:
        slot_ia.empty()
        st.error(f"Não foi possível preparar o diagnóstico: {type(e).__name__}: {e}")
        return

    st.markdown(html_tabela(tabela_cenarios(cenarios), cores), unsafe_allow_html=True)
    st.caption("Calculados pelo sistema com as premissas da aba Fornecedores e custo real. Os cenários de risco, de "
               "crédito não aproveitado e da ZFM são hipóteses de simulação, a validar com o time tributário.")

    st.markdown("**Quem gera mais crédito de IBS/CBS**")
    st.markdown(html_tabela(tabela_credito(resumo, cotacoes["Código"].nunique()), cores), unsafe_allow_html=True)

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
        slot_ia.empty()
        st.error(estado["erro"])
    else:
        if estado["assinatura"] != assinatura:
            st.warning("As premissas, o contexto ou os dados mudaram desde esta leitura da IA. "
                       "Clique em “Atualizar análise” para refazê-la.")
        # Botão ao lado do título; a leitura abre numa janela no centro da tela (fechada por padrão: o texto é longo).
        with slot_ia.container():
            if st.button("🤖 Diagnóstico da IA", key="ia_abrir"):
                _janela_ia(estado["texto"])
        st.caption(f"Modelo: {estado['modelo']} · {estado['tokens_entrada']:,} tokens de entrada, "
                   f"{estado['tokens_saida']:,} de saída. Análise de apoio, não substitui o parecer tributário. "
                   "Foram enviados à Anthropic só nome, UF, regime e semáforo dos fornecedores e os valores "
                   "(nunca CNPJ, contato, e-mail ou telefone).")
    st.button("🔄 Atualizar análise" if not estado.get("erro") else "🔄 Tentar de novo", key="ia_botao")
