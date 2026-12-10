"""Fornecedor de Manaus vendendo a comprador na ZFM: CBS com alíquota zero (art. 451 da LC 214/2025),
crédito só de IBS. Leitura do texto da lei, premissa editável."""
import pandas as pd
import pytest

import custo_real as cr
import ia_analise as ia
from fornecedores_situacao import em_manaus


def _cotacoes():
    return pd.DataFrame({
        "Item": ["0001", "0001", "0002", "0002"], "Código": ["C1", "C1", "C2", "C2"], "Descrição": ["a", "a", "b", "b"],
        "Qtd": [10.0, 10.0, 5.0, 5.0], "Valor Cotado (R$)": [100.0, 100.0, 200.0, 200.0],
        "Fornecedor Cotado": ["LOCAL", "FORA", "LOCAL", "FORA"],
    })


def _fichas(manaus=True):
    base = {"Regime": "Lucro Real", "Semáforo": "Verde"}
    return {"LOCAL": {**base, "UF": "AM", "Manaus": manaus}, "FORA": {**base, "UF": "SP"}}


def test_em_manaus_reconhece_endereco():
    assert em_manaus("RUA X, 10, CENTRO, MANAUS - AM, 69000-000")
    assert em_manaus("Av. Djalma Batista, Chapada, Manaus/AM")
    assert not em_manaus("RUA X, 10, PARINTINS - AM")                  # AM, mas fora de Manaus
    assert not em_manaus("AV PAULISTA 1000 SAO PAULO/SP")
    assert not em_manaus("") and not em_manaus(None)
    assert not em_manaus("MANAUS, CEARA - CE")                         # nome parecido em outra UF


def test_credito_so_de_ibs_para_fornecedor_de_manaus():
    p = cr.Premissas()                                                 # 26,5% total, IBS 17,7%, Manaus CBS zero ligado
    destacado, credito = cr.credito_da_nota(1000.0, cr.REGULAR, p, na_zfm=True)
    assert destacado == pytest.approx(1000 * 17.7 / 117.7) and credito == destacado    # ≈ 15,04% da nota
    _, cheio = cr.credito_da_nota(1000.0, cr.REGULAR, p, na_zfm=False)
    assert cheio == pytest.approx(1000 * 26.5 / 126.5)                                 # ≈ 20,95%
    assert credito < cheio


def test_premissa_desligada_volta_ao_credito_cheio():
    p = cr.Premissas(manaus_cbs_zero=False)
    _, credito = cr.credito_da_nota(1000.0, cr.REGULAR, p, na_zfm=True)
    assert credito == pytest.approx(1000 * 26.5 / 126.5)


def test_simples_puro_e_mei_nao_mudam_em_manaus():
    p = cr.Premissas()
    assert cr.credito_da_nota(1000.0, cr.SIMPLES_PURO, p, na_zfm=True)[1] == pytest.approx(60.0)
    assert cr.credito_da_nota(1000.0, cr.MEI, p, na_zfm=True)[1] == 0.0
    # híbrido destaca IBS/CBS como o regular: em Manaus também fica só com o IBS
    assert cr.credito_da_nota(1000.0, cr.SIMPLES_HIBRIDO, p, na_zfm=True)[1] == pytest.approx(1000 * 17.7 / 117.7)


def test_ibs_maior_que_o_total_nao_passa_do_total():
    p = cr.Premissas(aliquota_total=10.0, aliquota_ibs=17.7)
    assert cr.credito_da_nota(1000.0, cr.REGULAR, p, na_zfm=True)[1] == pytest.approx(1000 * 10 / 110)


def test_calcular_linhas_usa_a_ficha_manaus_e_muda_a_escolha():
    p = cr.Premissas()
    linhas = cr.calcular_linhas(_cotacoes(), _fichas(), p)
    local = linhas[linhas["Fornecedor"] == "LOCAL"]["Crédito aproveitável (R$)"].iloc[0]
    fora = linhas[linhas["Fornecedor"] == "FORA"]["Crédito aproveitável (R$)"].iloc[0]
    assert local == pytest.approx(1000 * 17.7 / 117.7) and fora == pytest.approx(1000 * 26.5 / 126.5)
    # com preços iguais, o de fora (crédito cheio) vence os dois itens pelo custo real
    escolhas = cr.escolha_por_item(linhas)
    assert set(escolhas["Menor custo real"]) == {"FORA"}
    # sem a marca de Manaus, o desempate volta à ordem original (os dois geram o mesmo crédito)
    linhas2 = cr.calcular_linhas(_cotacoes(), _fichas(manaus=False), p)
    c = linhas2.groupby("Fornecedor")["Crédito aproveitável (R$)"].sum()
    assert c["LOCAL"] == pytest.approx(c["FORA"])


def test_premissas_do_estado_le_os_novos_campos():
    p = cr.premissas_do_estado({"cr_periodo": cr.PLENO, "cr_ibs": 18.0, "cr_manaus": False})
    assert p.aliquota_ibs == 18.0 and p.manaus_cbs_zero is False
    p2 = cr.premissas_do_estado({"cr_periodo": cr.PLENO})
    assert p2.aliquota_ibs == 17.7 and p2.aliquota_total == 26.5 and p2.manaus_cbs_zero is True


def test_padrao_da_tela_e_a_transicao_2027_2028():
    """Sem nada no estado: o que começa em janeiro. IBS 0,1% (0,05+0,05); CBS = 11,3% (TCU) − 0,1 p.p. = 11,2%."""
    p = cr.premissas_do_estado({})
    assert p.periodo == cr.TRANSICAO
    assert p.aliquota_ibs == pytest.approx(0.1) and p.aliquota_total == pytest.approx(11.3)
    p2 = cr.premissas_do_estado({"cr_periodo": cr.TRANSICAO, "cr_cbs_ref": 9.0})   # o Senado fixou outra referência
    assert p2.aliquota_total == pytest.approx(8.9 + 0.1) and p2.aliquota_ibs == pytest.approx(0.1)


def test_transicao_credito_do_regular_e_do_fornecedor_de_manaus():
    p = cr.premissas_do_estado({"cr_zfm_fora": False})
    linhas = cr.calcular_linhas(_cotacoes(), _fichas(), p)
    fora = linhas[linhas["Fornecedor"] == "FORA"]
    local = linhas[linhas["Fornecedor"] == "LOCAL"]
    assert fora["Crédito aproveitável (R$)"].sum() == pytest.approx(2000 * 11.3 / 111.3)        # CBS 11,2 + IBS 0,1
    assert fora["Crédito IBS (R$)"].sum() == pytest.approx(2000 * 11.3 / 111.3 * 0.1 / 11.3)
    assert local["Crédito aproveitável (R$)"].sum() == pytest.approx(2000 * 0.1 / 100.1)        # CBS zero: só o IBS de 0,1%
    assert local["Crédito CBS (R$)"].sum() == 0.0


def test_aliquotas_da_transicao_funcao():
    p = cr.premissas_do_estado({})
    assert p.periodo == cr.TRANSICAO
    assert cr.aliquotas_da_transicao(11.3) == pytest.approx((11.3, 0.1))


def test_cenario_de_manaus_so_aparece_com_fornecedor_de_manaus():
    nomes = [c["nome"] for c in cr.cenarios_de_sensibilidade(_cotacoes(), _fichas(), cr.Premissas())]
    assert "Manaus sem CBS zero" in nomes
    assert nomes.index("Manaus sem CBS zero") < nomes.index("Risco fiscal maior")
    sem = [c["nome"] for c in cr.cenarios_de_sensibilidade(_cotacoes(), _fichas(manaus=False), cr.Premissas())]
    assert not any("Manaus" in n for n in sem)
    desligado = [c["nome"] for c in
                 cr.cenarios_de_sensibilidade(_cotacoes(), _fichas(), cr.Premissas(manaus_cbs_zero=False))]
    assert "Manaus com CBS zero" in desligado and "Manaus sem CBS zero" not in desligado


def test_cenario_sem_cbs_zero_custa_menos_que_a_base():
    cen = {c["nome"]: c for c in cr.cenarios_de_sensibilidade(_cotacoes(), _fichas(), cr.Premissas())}
    assert cen["Manaus sem CBS zero"]["custo_real_rs"] <= cen["Base"]["custo_real_rs"]


def test_payload_da_ia_informa_manaus_e_a_premissa():
    p = cr.Premissas()
    cot, fichas = _cotacoes(), _fichas()
    linhas = cr.calcular_linhas(cot, fichas, p)
    resumo = cr.resumo_por_fornecedor(linhas, p)
    escolhas = cr.escolha_por_item(linhas)
    por_valor, por_custo = cr.cenarios(escolhas, p)
    pl = ia.montar_payload(resumo, escolhas, por_valor, por_custo, p, fichas)
    por_nome = {f["fornecedor"]: f for f in pl["fornecedores"]}
    assert por_nome["LOCAL"]["em_manaus"] is True and por_nome["FORA"]["em_manaus"] is False
    assert pl["premissas"]["cbs_zero_fornecedor_manaus"] is True
    assert pl["premissas"]["aliquota_ibs_pct_dentro_do_total"] == 17.7
    assert "451" in ia.SYSTEM_PROMPT


def test_credito_dividido_em_ibs_e_cbs():
    p = cr.Premissas()
    linhas = cr.calcular_linhas(_cotacoes(), _fichas(), p)
    for _, l in linhas.iterrows():                                   # IBS + CBS = crédito aproveitável
        assert l["Crédito IBS (R$)"] + l["Crédito CBS (R$)"] == pytest.approx(l["Crédito aproveitável (R$)"])
    local = linhas[linhas["Fornecedor"] == "LOCAL"]
    fora = linhas[linhas["Fornecedor"] == "FORA"]
    assert local["Crédito CBS (R$)"].sum() == 0.0 and local["Crédito IBS (R$)"].sum() > 0     # Manaus: só IBS
    assert fora["Crédito IBS (R$)"].sum() == pytest.approx(fora["Crédito aproveitável (R$)"].sum() * 17.7 / 26.5)
    assert fora["Crédito CBS (R$)"].sum() == pytest.approx(fora["Crédito aproveitável (R$)"].sum() * 8.8 / 26.5)


def test_divisao_sem_credito_e_com_manaus_desligado():
    assert cr.parte_do_ibs(cr.REGULAR, cr.Premissas(manaus_cbs_zero=False), na_zfm=True) == pytest.approx(17.7 / 26.5)
    assert cr.parte_do_ibs(cr.REGULAR, cr.Premissas(aliquota_total=0.0)) == 0.0
    p = cr.Premissas(); p.sem_credito = True
    linhas = cr.calcular_linhas(_cotacoes(), _fichas(), p)
    assert linhas["Crédito IBS (R$)"].sum() == 0.0 and linhas["Crédito CBS (R$)"].sum() == 0.0


def test_credito_presumido_por_uf_de_origem():
    assert cr.credito_presumido_pct("SP") == 7.5 and cr.credito_presumido_pct("rs") == 7.5
    for uf in ("RN", "BA", "PA", "GO", "DF", "ES"):
        assert cr.credito_presumido_pct(uf) == 13.5
    assert cr.credito_presumido_pct("AM") is None and cr.credito_presumido_pct("") is None


def test_fornecedor_de_fora_do_am_tem_credito_presumido_e_manaus_so_ibs():
    """Mesmo fardamento: Fardadez (RN) x BDS (Manaus). Fora: IBS/CBS zero na venda + crédito presumido de 13,5%."""
    cot = pd.DataFrame({
        "Item": ["0001", "0001"], "Código": ["C1", "C1"], "Descrição": ["fardamento", "fardamento"], "Qtd": [10.0, 10.0],
        "Valor Cotado (R$)": [100.0, 100.0], "Fornecedor Cotado": ["BDS", "FARDADEZ"]})
    fichas = {"BDS": {"Regime": "Lucro Real", "Semáforo": "Verde", "UF": "AM", "Manaus": True},
              "FARDADEZ": {"Regime": "Lucro Real", "Semáforo": "Verde", "UF": "RN"}}
    p = cr.premissas_do_estado({"cr_periodo": cr.PLENO})
    linhas = cr.calcular_linhas(cot, fichas, p).set_index("Fornecedor")
    assert linhas.loc["FARDADEZ", "Crédito aproveitável (R$)"] == pytest.approx(1000 * 0.135)
    assert linhas.loc["FARDADEZ", "Crédito IBS (R$)"] == pytest.approx(135.0) and linhas.loc["FARDADEZ", "Crédito CBS (R$)"] == 0.0
    assert linhas.loc["FARDADEZ", "IBS/CBS destacado (R$)"] == 0.0           # alíquota zero na venda
    assert linhas.loc["BDS", "Crédito aproveitável (R$)"] == pytest.approx(1000 * 17.7 / 117.7)
    assert linhas.loc["BDS", "Crédito CBS (R$)"] == 0.0
    assert "13,5%" in linhas.loc["FARDADEZ", "Origem"] and "Manaus (CBS zero)" in linhas.loc["BDS", "Origem"]
    assert linhas.loc["FARDADEZ", "Regra ZFM"] == "fora" and linhas.loc["BDS", "Regra ZFM"] == "manaus"
    # desligado: volta ao crédito comum
    p0 = cr.premissas_do_estado({"cr_periodo": cr.PLENO, "cr_zfm_fora": False})
    l0 = cr.calcular_linhas(cot, fichas, p0).set_index("Fornecedor")
    assert l0.loc["FARDADEZ", "Crédito aproveitável (R$)"] == pytest.approx(1000 * 26.5 / 126.5)


def test_art_447_so_vale_a_partir_de_2029_na_transicao_fora_do_am_nao_tem_credito():
    """Art. 544, IV: arts. 446 e 447 produzem efeitos só em 2029. Em 2027-2028 vale o art. 445: IBS/CBS zero, sem crédito."""
    cot = pd.DataFrame({
        "Item": ["0001", "0001"], "Código": ["C1", "C1"], "Descrição": ["fardamento"] * 2, "Qtd": [10.0, 10.0],
        "Valor Cotado (R$)": [100.0, 100.0], "Fornecedor Cotado": ["BDS", "FARDADEZ"]})
    fichas = {"BDS": {"Regime": "Lucro Real", "Semáforo": "Verde", "UF": "AM", "Manaus": True},
              "FARDADEZ": {"Regime": "Lucro Real", "Semáforo": "Verde", "UF": "RN"}}
    p = cr.premissas_do_estado({})                                        # padrão: transição 2027-2028
    assert p.periodo == cr.TRANSICAO
    l = cr.calcular_linhas(cot, fichas, p).set_index("Fornecedor")
    assert l.loc["FARDADEZ", "Crédito aproveitável (R$)"] == 0.0 and l.loc["FARDADEZ", "Regra ZFM"] == "fora_zero"
    assert l.loc["FARDADEZ", "IBS/CBS destacado (R$)"] == 0.0
    assert "sem crédito" in l.loc["FARDADEZ", "Origem"] and "2029" in l.loc["FARDADEZ", "Origem"]
    assert l.loc["BDS", "Crédito aproveitável (R$)"] == pytest.approx(1000 * 0.1 / 100.1)      # Manaus: só o IBS de 0,1%


def test_cenario_zfm_sem_credito_so_no_regime_pleno_ou_com_regra_desligada():
    def nomes(estado):
        return [c["nome"] for c in cr.cenarios_de_sensibilidade(_cotacoes(), _fichas(), cr.premissas_do_estado(estado))]
    assert "ZFM: de fora do AM sem crédito" in nomes({"cr_periodo": cr.PLENO})
    assert "ZFM: de fora do AM sem crédito" not in nomes({})                        # transição: a base já é sem crédito
    assert "ZFM: de fora do AM sem crédito" in nomes({"cr_zfm_fora": False})


def test_payload_traz_regra_zfm_e_premissa():
    p = cr.premissas_do_estado({})
    assert ia.regra_zfm_texto({"UF": "SP"}, cr.REGULAR, p) == "fora_do_am_aliquota_zero_sem_credito"   # transição
    pleno = cr.premissas_do_estado({"cr_periodo": cr.PLENO})
    assert ia.regra_zfm_texto({"UF": "SP"}, cr.REGULAR, pleno) == "fora_do_am_credito_presumido_7,5%"
    assert ia.regra_zfm_texto({"UF": "AM", "Manaus": True}, cr.REGULAR, p) == "manaus_cbs_zero"
    assert ia.regra_zfm_texto({"UF": "AM"}, cr.REGULAR, p) == ""
