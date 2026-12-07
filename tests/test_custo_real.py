import pandas as pd
import pytest

import custo_real as cr


def _cotacoes():
    # Exemplo da área de compras: um serviço, três propostas (valor = total da nota)
    return pd.DataFrame([
        {"Item": "1", "Código": "S1", "Descrição": "Serviço", "Qtd": 1.0, "Fornecedor Cotado": "A", "Valor Cotado (R$)": 126500.0},
        {"Item": "1", "Código": "S1", "Descrição": "Serviço", "Qtd": 1.0, "Fornecedor Cotado": "B", "Valor Cotado (R$)": 112000.0},
        {"Item": "1", "Código": "S1", "Descrição": "Serviço", "Qtd": 1.0, "Fornecedor Cotado": "C", "Valor Cotado (R$)": 121440.0},
    ])


def _fichas():
    return {
        "A": {"Regime": "Lucro Real", "Semáforo": "Verde"},
        "B": {"Regime": "Simples Nacional", "Semáforo": "Verde"},
        "C": {"Regime": "Lucro Presumido", "Semáforo": "Amarelo"},
    }


def _premissas():
    p = cr.Premissas()
    p.risco_perda["Amarelo"] = 20.0
    p.custo_correcao = {"C": 1500.0}
    return p


def test_reproduz_o_exemplo_da_area_de_compras():
    p = _premissas()
    resumo = cr.resumo_por_fornecedor(cr.calcular_linhas(_cotacoes(), _fichas(), p), p).set_index("Fornecedor")
    assert resumo.loc["A", "Custo real (R$)"] == pytest.approx(100000.0)
    assert resumo.loc["A", "IBS/CBS destacado (R$)"] == pytest.approx(26500.0)
    assert resumo.loc["B", "Crédito aproveitável (R$)"] == pytest.approx(6720.0)
    assert resumo.loc["B", "Custo real (R$)"] == pytest.approx(105280.0)
    assert resumo.loc["C", "Crédito aproveitável (R$)"] == pytest.approx(25440.0)
    assert resumo.loc["C", "Perda esperada (R$)"] == pytest.approx(5088.0)
    assert resumo.loc["C", "Custo real (R$)"] == pytest.approx(102588.0)


def test_ranking_pela_nota_e_pelo_custo_real():
    p = _premissas()
    resumo = cr.resumo_por_fornecedor(cr.calcular_linhas(_cotacoes(), _fichas(), p), p)
    pela_nota, pelo_custo, parciais = cr.ranking_fornecedores(resumo)
    assert pela_nota == ["B", "C", "A"]
    assert pelo_custo == ["A", "C", "B"]
    assert parciais == []


def test_ranking_ignora_fornecedor_que_nao_cotou_todos_os_itens():
    cot = pd.concat([_cotacoes(), pd.DataFrame([
        {"Item": "2", "Código": "S2", "Descrição": "Outro", "Qtd": 1.0, "Fornecedor Cotado": "A", "Valor Cotado (R$)": 10.0},
        {"Item": "2", "Código": "S2", "Descrição": "Outro", "Qtd": 1.0, "Fornecedor Cotado": "B", "Valor Cotado (R$)": 10.0},
    ])])
    p = _premissas()
    resumo = cr.resumo_por_fornecedor(cr.calcular_linhas(cot, _fichas(), p), p)
    pela_nota, pelo_custo, parciais = cr.ranking_fornecedores(resumo)
    assert parciais == ["C"] and "C" not in pela_nota and "C" not in pelo_custo


def test_classificar_regime():
    assert cr.classificar_regime("Lucro Real") == cr.REGULAR
    assert cr.classificar_regime("Não optante pelo Simples (Presumido ou Real)") == cr.REGULAR
    assert cr.classificar_regime("Simples Nacional") == cr.SIMPLES
    assert cr.classificar_regime("Simples Nacional | situação: INAPTA") == cr.SIMPLES
    assert cr.classificar_regime("MEI") == cr.MEI
    assert cr.classificar_regime("Pessoa Física") == cr.PESSOA_FISICA
    assert cr.classificar_regime("") == cr.DESCONHECIDO


def test_simples_sempre_diz_se_e_puro_ou_hibrido():
    assert cr.classificar_regime("Simples Nacional") == cr.SIMPLES
    assert "puro/híbrido não informado" in cr.SIMPLES
    assert cr.classificar_regime("Simples Nacional puro") == cr.SIMPLES_PURO
    assert cr.classificar_regime("Simples Nacional híbrido") == cr.SIMPLES_HIBRIDO
    assert cr.classificar_regime("Simples Nacional - opção pelo regime regular do IBS/CBS") == cr.SIMPLES_HIBRIDO
    assert cr.classificar_regime("Não optante pelo Simples (regime regular)") == cr.REGULAR


def test_credito_do_simples_puro_e_do_hibrido():
    p = cr.Premissas()
    cheio = 1000 * 26.5 / 126.5
    assert cr.credito_da_nota(1000, cr.SIMPLES_PURO, p) == (0.0, pytest.approx(60.0))
    assert cr.credito_da_nota(1000, cr.SIMPLES, p) == (0.0, pytest.approx(60.0))  # sem informação: puro
    assert cr.credito_da_nota(1000, cr.SIMPLES_HIBRIDO, p) == (pytest.approx(cheio), pytest.approx(cheio))


def test_mei_e_pessoa_fisica_nao_geram_credito():
    p = cr.Premissas()
    assert cr.credito_da_nota(1000, cr.MEI, p) == (0.0, 0.0)
    assert cr.credito_da_nota(1000, cr.PESSOA_FISICA, p) == (0.0, 0.0)
    assert cr.credito_da_nota(1000, cr.SIMPLES, p) == (0.0, 60.0)


def test_fornecedor_vermelho_perde_todo_o_credito_esperado():
    p = cr.Premissas()
    cot = _cotacoes().iloc[[0]]
    linhas = cr.calcular_linhas(cot, {"A": {"Regime": "Lucro Real", "Semáforo": "Vermelho"}}, p)
    assert linhas["Custo real (R$)"][0] == pytest.approx(126500.0)  # crédito 26.500 totalmente perdido


def test_sem_fichas_assume_regular_e_risco_sem_dados():
    p = cr.Premissas()
    linhas = cr.calcular_linhas(_cotacoes().iloc[[0]], {}, p)
    assert linhas["Regime"][0] == cr.DESCONHECIDO
    assert linhas["Perda esperada (R$)"][0] == pytest.approx(2650.0)  # 10% de 26.500


def test_escolha_por_item_e_cenarios_mostram_a_economia():
    p = _premissas()
    linhas = cr.calcular_linhas(_cotacoes(), _fichas(), p)
    esc = cr.escolha_por_item(linhas)
    assert esc["Menor valor"][0] == "B" and esc["Menor custo real"][0] == "A"
    assert bool(esc["Muda o fornecedor"][0]) is True
    assert esc["Economia (R$)"][0] == pytest.approx(5280.0)
    por_valor, por_custo = cr.cenarios(esc, p)
    assert por_valor["Nota (R$)"] == pytest.approx(112000.0) and por_valor["Custo real (R$)"] == pytest.approx(105280.0)
    assert por_custo["Nota (R$)"] == pytest.approx(126500.0) and por_custo["Custo real (R$)"] == pytest.approx(100000.0)


def test_correcao_conta_uma_vez_por_fornecedor_no_cenario():
    p = cr.Premissas(custo_correcao={"X": 100.0})
    esc = pd.DataFrame([
        {"Menor valor": "X", "Nota (menor valor)": 10.0, "Custo real (menor valor)": 5.0,
         "Menor custo real": "X", "Nota (menor custo)": 10.0, "Custo real (menor custo)": 5.0},
        {"Menor valor": "X", "Nota (menor valor)": 10.0, "Custo real (menor valor)": 5.0,
         "Menor custo real": "X", "Nota (menor custo)": 10.0, "Custo real (menor custo)": 5.0},
    ])
    por_valor, _ = cr.cenarios(esc, p)
    assert por_valor["Custo real (R$)"] == pytest.approx(110.0) and por_valor["Fornecedores"] == 1
