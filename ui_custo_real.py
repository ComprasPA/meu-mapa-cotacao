"""Seção "Custo real" do Mapa de Cotação: valor da nota menos os créditos de IBS/CBS.

Cálculo em custo_real.py; aqui só a tela (premissas editáveis, matriz por fornecedor no
formato do exemplo da área de compras, ranking, cenários e itens em que a escolha muda).
"""
import pandas as pd
import streamlit as st

import custo_real as cr
from fornecedores_situacao import ICONES
from logica_cotacao import formatar_brl


def _brl(valor, sinal=""):
    if valor is None or valor != valor or abs(valor) < 0.005:
        return "—"
    return f"{sinal}{formatar_brl(abs(valor))}"


def _premissas(fornecedores):
    with st.expander("⚙️ Premissas da simulação (editáveis)"):
        st.caption("Percentuais de simulação, não oficiais. Valide com o time tributário.")
        periodo = st.radio("Período da simulação", list(cr.PERIODOS), key="cr_periodo", horizontal=True,
                           help="Transição 2027–2028: o que começa a valer em janeiro (IBS 0,1% e CBS = referência − 0,1 ponto "
                                "percentual). Regime pleno: referência de 2033 (26,5%), para ver o efeito final da reforma.")
        if periodo == cr.TRANSICAO:
            t1, t2, t3, t4 = st.columns(4)
            cbs_ref = t1.number_input("CBS de referência 2027 (%)", 0.0, 30.0, cr.CBS_REFERENCIA_2027, 0.1, key="cr_cbs_ref",
                                      help="Proposta do TCU aprovada em 28/10/2026: 11,3%. Vale a partir de 01/01/2027 se o "
                                           "Senado não fixar outra por resolução (prazo até 22/12/2026). Edite se o Senado mudar.")
            aliq_total, aliq_ibs = cr.aliquotas_da_transicao(cbs_ref)
            t2.metric("CBS efetiva (referência − 0,1 p.p.)", f"{aliq_total - aliq_ibs:.2f}%".replace(".", ","))
            t3.metric("IBS (0,05% estadual + 0,05% municipal)", f"{aliq_ibs:.2f}%".replace(".", ","))
            t4.metric("IBS + CBS", f"{aliq_total:.2f}%".replace(".", ","))
            st.caption("LC 214/2025: IBS no art. 344 e CBS no art. 347. Nesta fase o crédito do comprador é pequeno e vem "
                       "quase todo da CBS; na compra de fornecedor de Manaus (CBS zero) ele cai para perto de zero.")
        else:
            aliq_total = st.number_input("IBS + CBS sobre o preço (%)", 0.0, 60.0, 26.5, 0.5, key="cr_aliq",
                                         help="Alíquota de referência do regime pleno (2033), usada no exemplo da área de compras; "
                                              "o imposto vai por fora do preço.")
            aliq_ibs = st.number_input("IBS dentro dos IBS + CBS (%)", 0.0, 60.0, 17.7, 0.1, key="cr_ibs",
                                       help="Parte do IBS na alíquota total (a CBS é o resto). Referência: IBS 17,7% + CBS 8,8% = "
                                            "26,5%, ainda a ser fixada pelo Senado.")
        c2, c3 = st.columns(2)
        p = cr.Premissas(
            periodo=periodo, aliquota_total=aliq_total, aliquota_ibs=aliq_ibs,
            credito_simples_pct=c2.number_input("Crédito do Simples puro (% do valor da nota)", 0.0, 30.0, 6.0, 0.5,
                                                key="cr_simples",
                                                help="Simples puro: o comprador só se credita do IBS/CBS recolhido no DAS. "
                                                     "Simples híbrido (optou pelo regime regular do IBS/CBS) gera crédito "
                                                     "cheio, como o regular. Sem a informação de puro/híbrido no cadastro, "
                                                     "vale este percentual."),
            credito_mei_pct=c3.number_input("Crédito do MEI (% do valor da nota)", 0.0, 30.0, 0.0, 0.5, key="cr_mei"),
        )
        manaus_cbs_zero = st.checkbox(
            "Fornecedor de Manaus (ZFM): CBS com alíquota zero, crédito só de IBS", value=True, key="cr_manaus",
            help="Art. 451 da LC 214/2025: venda de bem de origem nacional (ou serviço prestado fisicamente) por empresa da ZFM a "
                 "comprador dentro da ZFM tem CBS zerada; o IBS segue a regra geral. Leitura do texto da lei, a validar com o "
                 "time tributário. Desmarque para dar crédito cheio (IBS + CBS) a esses fornecedores.")
        p.manaus_cbs_zero = manaus_cbs_zero
        p.zfm_fora_do_am = st.checkbox(
            "Fornecedor de fora do AM vendendo à ZFM: IBS/CBS zero; crédito presumido de IBS (7,5% ou 13,5%) só a partir de 2029",
            value=True, key="cr_zfm_fora",
            help="Art. 445 da LC 214/2025: bem material industrializado de origem nacional vendido por empresa de fora da ZFM a "
                 "comprador habilitado na Suframa tem IBS e CBS zerados (vale desde 2026). Os arts. 446 e 447 só produzem efeitos a "
                 "partir de 01/01/2029 (art. 544, IV): então, na transição 2027–2028, o fornecedor de fora não destaca imposto e o "
                 "comprador não tem crédito; no regime pleno o IBS de entrada no Amazonas (70%) vira crédito do próprio comprador e "
                 "sobra o crédito presumido: 7,5% do valor para Sul e Sudeste (exceto ES) e 13,5% para Norte, Nordeste, "
                 "Centro-Oeste e ES. A UF vem do endereço do cadastro (Central de Fornecedores). Vale para bens industrializados "
                 "nacionais (não importados, não serviço); leitura do texto da lei, a validar com o time tributário.")
        st.markdown("**Chance de perder o crédito, por semáforo do fornecedor (% do crédito)**")
        r1, r2, r3, r4 = st.columns(4)
        p.risco_perda = {
            "Verde": r1.number_input("🟢 Verde", 0.0, 100.0, 0.0, 1.0, key="cr_r_verde"),
            "Amarelo": r2.number_input("🟡 Amarelo", 0.0, 100.0, 5.0, 1.0, key="cr_r_amarelo"),
            "Sem dados": r3.number_input("⚪ Não avaliado", 0.0, 100.0, 10.0, 1.0, key="cr_r_semdados"),
            "Vermelho": r4.number_input("🔴 Vermelho", 0.0, 100.0, 100.0, 1.0, key="cr_r_vermelho"),
        }
        st.markdown("**Custo de correção por fornecedor (R$, contado uma vez)**")
        colunas = st.columns(min(len(fornecedores), 4) or 1)
        for i, forn in enumerate(fornecedores):
            p.custo_correcao[forn] = colunas[i % len(colunas)].number_input(
                forn[:32], 0.0, step=100.0, value=0.0, key=f"cr_corr_{forn}")
    return p


def _matriz(resumo):
    """Fornecedores em colunas, no formato do exemplo da área de compras."""
    linhas = {
        "Regime": [r for r in resumo["Regime"]],
        "Semáforo": [ICONES.get(s, "⚪") + " " + s for s in resumo["Semáforo"]],
        "Itens cotados": [str(n) for n in resumo["Itens cotados"]],
        "Preço sem IBS e CBS": [_brl(v) for v in resumo["Preço sem IBS/CBS (R$)"]],
        "IBS destacado": [_brl(v) for v in resumo["IBS destacado (R$)"]],
        "CBS destacado": [_brl(v) for v in resumo["CBS destacado (R$)"]],
        "Total da nota (valor cotado)": [_brl(v) for v in resumo["Nota (R$)"]],
        "Crédito de IBS": [_brl(v, "– ") for v in resumo["Crédito IBS (R$)"]],
        "Crédito de CBS": [_brl(v, "– ") for v in resumo["Crédito CBS (R$)"]],
        "Risco de perda de crédito": [_brl(v, "+ ") for v in resumo["Perda esperada (R$)"]],
        "Custo de correção": [_brl(v, "+ ") for v in resumo["Custo de correção (R$)"]],
        "Custo real": [_brl(v) for v in resumo["Custo real (R$)"]],
    }
    return pd.DataFrame(linhas, index=list(resumo["Fornecedor"])).T


def _equalizacao_por_item(linhas):
    """Item a item: cada cotação com origem (UF e regra de crédito), nota, crédito de IBS e de CBS e custo real."""
    multi = linhas.groupby("Código")["Fornecedor"].transform("nunique") > 1
    comp = linhas[multi]
    if comp.empty:
        return
    # itens que comparam Manaus (CBS zero) com fornecedor de fora: é a comparação que mais pesa
    mistos = comp.groupby("Código")["UF"].transform(lambda s: ("AM" in set(s)) and bool(set(s) - {"AM"}))
    st.markdown("**Equalização por item: origem, valor e crédito de cada fornecedor**")
    so_mistos = False
    if mistos.any():
        so_mistos = st.checkbox("Só itens que comparam fornecedor do AM com fornecedor de fora", value=True, key="cr_eq_mistos")
    vis = comp[mistos] if (so_mistos and mistos.any()) else comp
    if vis.empty:
        st.info("Nenhum item compara fornecedor do AM com fornecedor de fora.")
        return
    vis = vis.copy()
    melhor = vis.groupby("Código")["Custo real (R$)"].transform("min")
    menor = vis.groupby("Código")["Nota (R$)"].transform("min")
    vis["Posição"] = [
        " · ".join(x for x in ("🏆 menor custo real" if abs(c - m) < 0.005 else "",
                               "menor valor" if abs(n - mn) < 0.005 else "") if x)
        for c, m, n, mn in zip(vis["Custo real (R$)"], melhor, vis["Nota (R$)"], menor)]
    vis = vis.sort_values(["Item", "Custo real (R$)"])
    exibir = pd.DataFrame({
        "Item": vis["Item"], "Descrição": vis["Descrição"].astype(str).str[:48], "Fornecedor": vis["Fornecedor"],
        "Origem e regra": vis["Origem"], "Valor unit.": vis["Valor unitário (R$)"].map(_brl),
        "Nota": vis["Nota (R$)"].map(_brl),
        "Crédito IBS": vis["Crédito IBS (R$)"].map(_brl), "Crédito CBS": vis["Crédito CBS (R$)"].map(_brl),
        "Perda esperada": vis["Perda esperada (R$)"].map(lambda v: _brl(v, "+ ")),
        "Custo real": vis["Custo real (R$)"].map(_brl), "Posição": vis["Posição"]})
    st.dataframe(exibir, hide_index=True, use_container_width=True)
    st.caption("A origem vem do endereço do cadastro (Central de Fornecedores). Fornecedor de Manaus: CBS zero, crédito só de IBS "
               "(art. 451). Fornecedor de fora do AM vendendo à ZFM: IBS/CBS zerados (art. 445); o crédito presumido de IBS de 7,5% "
               "ou 13,5% (art. 447) só vale a partir de 2029, então na transição 2027–2028 ele não gera crédito. Leitura da lei, a "
               "validar com o tributário.")


def secao_custo_real(cotacoes, fichas):
    """`cotacoes`: todas as cotações (item x fornecedor); `fichas`: {fornecedor: ficha} ou {}."""
    if cotacoes is None or cotacoes.empty:
        return
    st.markdown("---")
    st.subheader("⚖️ Custo real — valor da nota menos os créditos de IBS/CBS")
    st.caption("O menor valor cotado nem sempre é a melhor condição: o comprador no regime regular recupera o "
               "IBS/CBS destacado, e o crédito muda conforme o regime e a regularidade do fornecedor. "
               "Por padrão a simulação mostra o que começa em janeiro de 2027 (transição 2027–2028: IBS 0,1% e CBS = "
               "referência − 0,1 ponto percentual); nas premissas dá para ver o regime pleno de 2033 (26,5%). "
               "Em 2026 a CBS de 0,9% e o IBS de 0,1% são apenas teste; de 2029 a 2033 o IBS sobe por etapas. "
               "Custo real = nota − crédito + perda esperada de crédito + custo de correção.")
    st.radio("Melhor preço de cada item (fornecedor usado no grid, no Espelho do Pedido, no PDF e no Excel)",
             ["Custo real", "Menor valor da nota"], key="cr_criterio", horizontal=True,
             help="Custo real = preço menos o crédito de IBS/CBS (mais o risco de perder o crédito).")
    if not fichas:
        st.warning("Dados dos fornecedores indisponíveis: sem regime e semáforo não dá para estimar o crédito. "
                   "O Mapa escolheu pelo menor valor da nota; os cálculos abaixo tratam todos como regime regular.")
    elif st.session_state.get("cr_criterio", "Custo real") != "Custo real":
        st.info("Critério atual: menor valor da nota. A tabela abaixo mostra o que mudaria pelo custo real.")

    fornecedores = list(dict.fromkeys(cotacoes["Fornecedor Cotado"].astype(str)))
    p = _premissas(fornecedores)
    linhas = cr.calcular_linhas(cotacoes, fichas, p)
    resumo = cr.resumo_por_fornecedor(linhas, p)

    sem_regime = [f for f in fornecedores if cr.regime_da_ficha(fichas.get(f, {})) == cr.DESCONHECIDO]
    if sem_regime:
        st.warning("Regime não informado (assumido regular): " + "; ".join(sem_regime[:8])
                   + (" …" if len(sem_regime) > 8 else ""))

    st.markdown("**Por fornecedor**")
    st.table(_matriz(resumo))
    pela_nota, pelo_custo, parciais = cr.ranking_fornecedores(resumo)
    if pela_nota:
        m1, m2 = st.columns(2)
        m1.info("**Pela nota:** " + ", ".join(pela_nota))
        m2.success("**Pelo custo real:** " + ", ".join(pelo_custo))
        if pela_nota and pela_nota[0] != pelo_custo[0]:
            st.warning(f"O menor valor de nota ({pela_nota[0]}) não é o menor custo real ({pelo_custo[0]}).")
    if parciais:
        st.caption("Fora do ranking por não terem cotado todos os itens: " + ", ".join(parciais) + ".")

    escolhas = cr.escolha_por_item(linhas)
    if (escolhas["Cotações"] <= 1).all():
        st.info("Este arquivo traz uma única cotação por item, então não há o que comparar entre fornecedores. "
                "Carregue o mapa com todas as propostas para ver a escolha pelo custo real.")
        return
    por_valor, por_custo = cr.cenarios(escolhas, p)
    st.markdown("**Fechando cada item com…**")
    a, b, c = st.columns(3)
    a.metric("Menor valor — custo real", formatar_brl(por_valor["Custo real (R$)"]),
             help=f"Total das notas: {formatar_brl(por_valor['Nota (R$)'])} · {por_valor['Fornecedores']} fornecedor(es)")
    b.metric("Menor custo real — custo real", formatar_brl(por_custo["Custo real (R$)"]),
             help=f"Total das notas: {formatar_brl(por_custo['Nota (R$)'])} · {por_custo['Fornecedores']} fornecedor(es)")
    diferenca = por_valor["Custo real (R$)"] - por_custo["Custo real (R$)"]
    c.metric("Economia ao escolher pelo custo real", formatar_brl(diferenca) or "R$ 0,00")

    _equalizacao_por_item(linhas)

    muda = escolhas[escolhas["Muda o fornecedor"]].sort_values("Economia (R$)", ascending=False)
    if muda.empty:
        st.success("Em todos os itens o menor valor também é o menor custo real.")
    else:
        st.markdown(f"**{len(muda)} item(ns) em que o menor custo real é de outro fornecedor**")
        exibir = pd.DataFrame({
            "Item": muda["Item"], "Descrição": muda["Descrição"],
            "Menor valor": muda["Menor valor"], "Nota": muda["Nota (menor valor)"].map(_brl),
            "Custo real": muda["Custo real (menor valor)"].map(_brl),
            "Menor custo real": muda["Menor custo real"], "Nota ": muda["Nota (menor custo)"].map(_brl),
            "Custo real ": muda["Custo real (menor custo)"].map(_brl),
            "Economia": muda["Economia (R$)"].map(_brl),
        })
        st.dataframe(exibir, hide_index=True, use_container_width=True)

    with st.expander("📚 Base do cálculo e cautelas"):
        st.markdown(
            "- Crédito do comprador no regime regular = IBS/CBS destacado na nota, **desde que o imposto da "
            "operação anterior tenha sido extinto** (pagamento ou split payment) — "
            "[LC 214/2025, art. 47](https://www2.camara.leg.br/legin/fed/leicom/2025/leicomplementar-214-16-janeiro-2025-796905-publicacaooriginal-174141-pl.html).\n"
            "- **Simples puro** (recolhe o IBS/CBS no DAS): o crédito fica limitado ao valor recolhido "
            "([Fenacon](https://fenacon.org.br/reforma-tributaria/simples-nacional-e-ibs-cbs-impactos-para-fornecedor-e-cliente/)). "
            "**Simples híbrido** (optou pelo regime regular do IBS/CBS): o crédito passa a ser o do valor destacado. "
            "O que o fornecedor informou no cadastro (REGIME_TRIBUTARIO com \"híbrido\" ou \"puro\") sempre vale. "
            "Quando o cadastro traz só \"Simples Nacional\", o app usa a sugestão da FiscalAPI (consulta à Receita; "
            "rótulo \"sugerido pela API\") e, sem ela, trata como puro e avisa no rótulo.\n"
            "- Fornecedor com pendência no recolhimento ou nota fiscal incorreta pode custar o crédito: por isso o "
            "semáforo entra como chance de perda "
            "([Vectigalia](https://vectigalia.com.br/credito-condicionado-pagamento-fornecedor-ibs-cbs/)).\n"
            "- Comparar fornecedores pelo custo líquido (preço menos créditos aproveitáveis) é a prática indicada para a "
            "cotação ([Migalhas](https://www.migalhas.com.br/depeso/466555/reforma-tributaria-o-impacto-do-ibs-e-da-cbs-na-contratacao)).\n"
            "- **Fornecedor de Manaus** (comprador também na ZFM): pelo art. 451 da LC 214/2025 a CBS tem alíquota zero na "
            "venda de bem de origem nacional (ou serviço prestado fisicamente) dentro da ZFM, e o IBS segue a regra geral "
            "(art. 453). O crédito é só o do IBS (padrão 17,7% por fora, cerca de 15% da nota). Bem importado e outras "
            "exceções mudam isso. É leitura do texto da lei, a validar com o tributário; dá para desligar nas premissas.\n"
            "- Premissas padrão: transição 2027–2028 (IBS 0,1% + CBS 11,2% = 11,3%; regime pleno 26,5% opcional), crédito do Simples 6% da nota, chance de perda de 0% (verde), 5% "
            "(amarelo), 10% (não avaliado) e 100% (vermelho). São simulação, não valores oficiais; durante a "
            "transição (2027–2032) as alíquotas e o convívio com ICMS/ISS mudam o resultado.\n"
            "- O valor cotado é tratado como o total da nota. Itens com alíquota reduzida, isenção ou Imposto "
            "Seletivo precisam de ajuste.")
