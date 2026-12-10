"""Seção "Tributos CBS/IBS" do Mapa de Cotação (calculadora RTC da Receita Federal).

Só aparece quando a API local da calculadora responde; no Streamlit Cloud
(sem a API) a seção some. Veja calculadora-rtc-integracao\\iniciar_api.ps1.
"""
import datetime
import hashlib
import os

import streamlit as st

import ncm_cadastro
import rtc_client as rtc
import tributos_estimativa
import tributos_mapa
from logica_cotacao import formatar_brl, normalizar_codigo


@st.cache_data(ttl=30, show_spinner=False)
def _api_disponivel():
    return rtc.disponivel()


@st.cache_data(ttl=3600, show_spinner=False)
def _ncm_por_codigo():
    return ncm_cadastro.carregar_ncm_por_codigo()


@st.cache_data(ttl=3600, show_spinner=False)
def _ufs():
    return rtc.listar_ufs()


@st.cache_data(ttl=3600, show_spinner=False)
def _municipios(uf):
    return rtc.listar_municipios(uf)


def _assinatura(df_final, params):
    base = df_final[["Código", "Valor Cotado (R$)", "Qtd"]].astype(str).to_csv(index=False) + repr(params)
    return hashlib.sha1(base.encode("utf-8")).hexdigest()


def secao_tributos(df_final):
    if not _api_disponivel():
        _secao_estimativa(df_final)
        return
    ncm_map = _ncm_por_codigo()

    st.markdown("---")
    st.subheader("🧾 Tributos CBS/IBS — Calculadora da Receita Federal")
    st.caption("Estimativa da LC 214/2025 sobre o valor cotado de cada item (melhor cotação), "
               "usando o NCM do cadastro de produtos.")
    if not ncm_map:
        st.info("Base de NCM do cadastro de produtos não encontrada "
                "(ExtracaoItensBusca_*.xlsx em consulta-cadastro-produtos\\base).")
        return

    c1, c2, c3 = st.columns(3)
    ufs = _ufs()
    siglas = [s for s, _ in ufs]
    uf_padrao = os.environ.get("RTC_UF", siglas[0])
    uf = c1.selectbox("UF do adquirente", siglas, index=siglas.index(uf_padrao) if uf_padrao in siglas else 0,
                      format_func=lambda s: dict(ufs).get(s, s).title() + f" ({s})", key="rtc_uf")
    municipios = _municipios(uf)
    codigos_mun = [c for c, _ in municipios]
    mun_padrao = int(os.environ.get("RTC_MUNICIPIO", 0) or 0)
    municipio = c2.selectbox("Município", codigos_mun,
                             index=codigos_mun.index(mun_padrao) if mun_padrao in codigos_mun else 0,
                             format_func=lambda c: dict(municipios).get(c, str(c)), key="rtc_mun")
    data_fg = c3.date_input("Data do fato gerador", value=datetime.date.today(), key="rtc_data")

    c4, c5 = st.columns(2)
    cst = c4.text_input("CST", value=rtc.CST_PADRAO, key="rtc_cst", max_chars=3)
    cclasstrib = c5.text_input("cClassTrib", value=rtc.CCLASSTRIB_PADRAO, key="rtc_cclasstrib", max_chars=6,
                               help="Premissa padrão: 000001 (tributação integral). Confirme com o time tributário.")

    nominais = None
    if data_fg.year >= 2027:
        st.warning("A partir de 2027 a calculadora não tem as alíquotas: informe as nominais (%). Em 2027 e 2028 o IBS "
                   "é 0,05% estadual + 0,05% municipal (LC 214/2025, art. 344) e a CBS é a referência do Senado "
                   "menos 0,1 ponto percentual (art. 347).")
        ibs_padrao = 0.05 if data_fg.year <= 2028 else 0.0
        n1, n2, n3 = st.columns(3)
        nominais = {"cbs": n1.number_input("CBS (%)", min_value=0.0, step=0.1, key=f"rtc_n_cbs_{data_fg.year}"),
                    "ibsEstadual": n2.number_input("IBS estadual (%)", min_value=0.0, step=0.01, value=ibs_padrao,
                                                   key=f"rtc_n_uf_{data_fg.year}"),
                    "ibsMunicipal": n3.number_input("IBS municipal (%)", min_value=0.0, step=0.01, value=ibs_padrao,
                                                    key=f"rtc_n_mun_{data_fg.year}")}

    linhas, posicoes, sem_ncm = tributos_mapa.preparar_linhas(df_final, ncm_map)
    params = (uf, municipio, data_fg.isoformat(), cst, cclasstrib, nominais)
    assinatura = _assinatura(df_final, params)

    if sem_ncm is not None and not sem_ncm.empty:
        with st.expander(f"⚠️ {len(sem_ncm)} item(ns) sem NCM no cadastro — fora do cálculo"):
            st.table(sem_ncm[["Item", "Código", "Descrição"]].set_index("Item"))

    if st.button("🧮 Calcular tributos", key="rtc_calcular", disabled=not linhas):
        operacao = rtc.montar_operacao(linhas, data_fg, uf, municipio, cst, cclasstrib, nominais)
        try:
            with st.spinner("Consultando a calculadora..."):
                st.session_state["rtc_resultado"] = (assinatura, rtc.calcular(operacao))
        except rtc.ErroCalculadora as e:
            st.session_state.pop("rtc_resultado", None)
            st.error(f"Não foi possível calcular: {e}")

    guardado = st.session_state.get("rtc_resultado")
    if guardado and guardado[0] == assinatura:
        _mostrar_resultado(df_final, posicoes, linhas, guardado[1], data_fg)
    elif guardado:
        st.info("Os dados mudaram desde o último cálculo. Clique em Calcular tributos novamente.")

    _consulta_ncm_cclasstrib(ncm_map, data_fg)


def _mostrar_tabela(tabela):
    """Totais, tabela por item e resumo por fornecedor (comum aos dois modos)."""
    calc = tabela[tabela["Total tributos (R$)"].notna()]
    base = calc["Base (R$)"].sum()
    cbs, ibs, total = calc["CBS (R$)"].sum(), calc["IBS (R$)"].sum(), calc["Total tributos (R$)"].sum()

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Custo da compra (itens calculados)", formatar_brl(base))
    m2.metric("CBS", formatar_brl(cbs))
    m3.metric("IBS", formatar_brl(ibs))
    m4.metric("Total de tributos", formatar_brl(total))

    exibir = tabela.copy()
    for col in ("Base (R$)", "CBS (R$)", "IBS (R$)", "Total tributos (R$)"):
        exibir[col] = exibir[col].apply(lambda v: "" if v != v or v is None else formatar_brl(v))
    for col in ("CBS (%)", "IBS (%)"):
        exibir[col] = exibir[col].apply(
            lambda v: "" if v != v or v is None else f"{v:.2f}%".replace(".", ","))
    st.dataframe(exibir, hide_index=True, use_container_width=True)

    st.markdown("**Tributos por fornecedor**")
    resumo = tributos_mapa.resumo_por_fornecedor(tabela)
    for col in ("Base (R$)", "CBS (R$)", "IBS (R$)", "Total tributos (R$)"):
        resumo[col] = resumo[col].apply(formatar_brl)
    st.table(resumo.set_index("Fornecedor"))


def _secao_estimativa(df_final):
    """Sem a API da Receita (Streamlit Cloud): estimativa por alíquotas informadas."""
    st.markdown("---")
    st.subheader("🧾 Tributos CBS/IBS — Estimativa")
    st.caption("Estimativa sobre o valor cotado de cada item (melhor cotação), em tributação integral. "
               "Não consulta NCM nem enquadramento: para o cálculo oficial da Receita, rode o Mapa "
               "localmente com a calculadora (calculadora-rtc-integracao\\iniciar_api.ps1).")

    data_fg = st.date_input("Data do fato gerador", value=datetime.date.today(), key="est_data")
    padrao = tributos_estimativa.aliquotas_padrao(data_fg.year)
    if data_fg.year <= 2026:
        st.caption("Alíquotas de 2026 (LC 214/2025, arts. 343 e 346): CBS 0,9% e IBS 0,1%.")
    elif data_fg.year <= 2028:
        st.warning("2027 e 2028: o IBS é 0,05% estadual + 0,05% municipal (LC 214/2025, art. 344). A CBS é a alíquota de "
                   "referência fixada pelo Senado menos 0,1 ponto percentual (art. 347): informe a CBS.")
    else:
        st.warning("De 2029 em diante o IBS sobe por etapas e a alíquota de referência vem de resolução do Senado: "
                   "informe as nominais (%).")
    c1, c2, c3 = st.columns(3)
    chave = data_fg.year  # muda a chave ao trocar de ano para recarregar o padrão
    aliquotas = {
        "cbs": c1.number_input("CBS (%)", min_value=0.0, step=0.1, value=float(padrao["cbs"]),
                               key=f"est_cbs_{chave}"),
        "ibs_uf": c2.number_input("IBS estadual (%)", min_value=0.0, step=0.01, value=float(padrao["ibs_uf"]),
                                  key=f"est_uf_{chave}"),
        "ibs_mun": c3.number_input("IBS municipal (%)", min_value=0.0, step=0.01,
                                   value=float(padrao["ibs_mun"]), key=f"est_mun_{chave}"),
    }
    tabela = tributos_estimativa.calcular(df_final, aliquotas)
    if tabela.empty:
        st.info("Nenhum item com valor cotado para estimar.")
        return
    _mostrar_tabela(tabela)
    with st.expander("⚠️ Cautelas desta estimativa"):
        st.markdown(
            "- Estimativa: aplica as alíquotas acima sobre o valor cotado, sem validar NCM, CST ou "
            "classificação tributária (cClassTrib).\n"
            "- O valor cotado é usado como base de cálculo; se o preço do fornecedor já embute tributos, "
            "o valor real pode diferir. Validar com o time tributário.\n"
            "- Itens com alíquota reduzida, isenção ou Imposto Seletivo precisam de ajuste.\n"
            "- Cálculo oficial: calculadora da Receita Federal rodando localmente.")


def _mostrar_resultado(df_final, posicoes, linhas, resultado, data_fg):
    for a in resultado.alertas:
        (st.error if a.bloqueante else st.warning)(a.mensagem)
    if not resultado.itens:
        return

    tabela = tributos_mapa.tabela_resultado(df_final, posicoes, linhas, resultado)
    _mostrar_tabela(tabela)
    erros = tabela[tabela["Total tributos (R$)"].isna()]
    if not erros.empty:
        st.warning(f"{len(erros)} item(ns) a calculadora recusou (veja Status/Observação na tabela).")
    if any(i.simulado for i in resultado.itens):
        st.info("Cálculo simulado: alíquotas nominais informadas por você, não da tabela da Receita.")

    with st.expander("📖 Memória de cálculo da Receita"):
        for item in resultado.itens:
            if not item.ok or not item.memoria:
                continue
            origem = df_final.loc[posicoes[item.numero - 1]]
            st.markdown(f"**Item {origem['Item']} — {origem['Descrição']}**")
            for rotulo, chave in (("CBS", "cbs"), ("IBS estadual", "ibsUF"), ("IBS municipal", "ibsMun")):
                if item.memoria.get(chave):
                    st.caption(f"{rotulo}: {item.memoria[chave]}")

    with st.expander("⚠️ Cautelas desta estimativa"):
        st.markdown(
            "- O valor cotado é usado como base de cálculo; se o preço do fornecedor já embute tributos, "
            "o valor real pode diferir. Validar com o time tributário.\n"
            "- CST/cClassTrib iguais para todos os itens (padrão 000/000001). Item com enquadramento "
            "diferente (alíquota reduzida, isenção) precisa de ajuste.\n"
            "- Itens com Imposto Seletivo (issue #22) e combinações CST x cClassTrib inválidas "
            "(issue #23) podem sair com imposto zerado sem erro.\n"
            "- A partir de 2027 as alíquotas nominais vêm de você (IBS de 2027 e 2028: 0,05% + 0,05%); o resultado é simulado.\n"
            f"- Calculadora RFB {resultado.versao_app} / banco {resultado.versao_db}.")


def _consulta_ncm_cclasstrib(ncm_map, data_fg):
    with st.expander("🔎 Consultar NCM e cClassTrib"):
        d1, d2, d3 = st.columns(3)
        codigo = d1.text_input("Código do item (ERP)", key="rtc_q_cod")
        ncm_sugerido = ncm_map.get(normalizar_codigo(codigo), "") if codigo else ""
        if codigo:
            d1.caption(f"NCM no cadastro: {ncm_sugerido or 'não encontrado'}")
        ncm = d2.text_input("NCM", value=ncm_sugerido, key=f"rtc_q_ncm_{ncm_sugerido}", max_chars=8)
        cclass = d3.text_input("cClassTrib", value=rtc.CCLASSTRIB_PADRAO, key="rtc_q_class", max_chars=6)
        data_txt = data_fg.isoformat()
        try:
            if ncm:
                info = rtc.consultar_ncm(ncm, data_txt)
                st.markdown(f"**NCM {ncm}** — {info.get('subitem') or info.get('subposicao')}")
                st.caption(info.get("capitulo", ""))
                if info.get("tributadoPeloImpostoSeletivo"):
                    st.warning("Item tributado pelo Imposto Seletivo.")
                if cclass:
                    ap = rtc.ncm_aplicavel(ncm, cclass, data_txt)
                    (st.success if ap.get("valido") else st.error)(
                        f"cClassTrib {cclass} {'é' if ap.get('valido') else 'NÃO é'} aplicável a este NCM em {data_txt}.")
            if cclass:
                cc = rtc.consultar_cclasstrib(cclass, data_txt)
                st.markdown(f"**cClassTrib {cclass}** — {cc.get('descricaoTratamentoTributario')}")
                st.caption(cc.get("descricao", ""))
        except rtc.ErroCalculadora as e:
            st.warning(str(e))
