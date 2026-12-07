"""Testes de processar_mapa_cotacao (parte pura do bloco de PROCESSAMENTO DO
MAPA DE COTAÇÃO em app.py): dado o mapa de cotação já extraído do arquivo de
upload + a base histórica consolidada, monta o comparativo por item —
melhor cotação (menor preço), variação vs. último preço/preço médio, e a
"Observação" (abaixo/acima/próximo da média, ou sem histórico)."""
import pandas as pd
import pytest

from logica_cotacao import processar_mapa_cotacao, extrair_numero_cotacao


def _base_precos(linhas):
    colunas = ['Cod_Norm', 'Ultimo_Preco', 'Data_Ultima_Compra',
               'Fornecedor_Ultima_Compra', 'Preco_Medio', 'Preco_Minimo', 'Preco_Maximo']
    return pd.DataFrame(linhas, columns=colunas)


class TestCotacaoVaziaOuSemItensValidos:
    def test_cotacao_vazia_retorna_df_vazio(self):
        df_final, aviso = processar_mapa_cotacao(pd.DataFrame(), _base_precos([]))
        assert df_final.empty
        assert aviso is False

    def test_cotacao_sem_coluna_de_codigo_reconhecivel_retorna_vazio(self):
        cotacao = pd.DataFrame({'Nada a ver': ['x', 'y']})
        df_final, aviso = processar_mapa_cotacao(cotacao, _base_precos([]))
        assert df_final.empty

    def test_linha_so_de_cabecalho_repetido_e_ignorada(self):
        cotacao = pd.DataFrame({
            'Código': ['1268'],
            'Descrição': ['Descrição'],  # repete o nome do cabeçalho -> deve ser ignorada
            'Valor Unitário': ['10,00'],
            'Fornecedor': ['Fornecedor A'],
        })
        df_final, _ = processar_mapa_cotacao(cotacao, _base_precos([]))
        assert df_final.empty


class TestUmUnicoFornecedor:
    def test_item_unico_sem_historico(self):
        cotacao = pd.DataFrame({
            'Item': ['1'],
            'Código': ['1268'],
            'Descrição': ['Parafuso Sextavado'],
            'Unidade': ['UN'],
            'Qtd': ['100'],
            'Valor Unitário': ['12,50'],
            'Fornecedor': ['Fornecedor A'],
        })
        df_final, aviso = processar_mapa_cotacao(cotacao, _base_precos([]))

        assert len(df_final) == 1
        linha = df_final.iloc[0]
        assert linha['Código'] == '0000001268'
        assert linha['Valor Cotado (R$)'] == 12.5
        assert linha['Fornecedor Cotado'] == 'Fornecedor A'
        assert linha['Observação'] == 'Sem histórico de compra'
        assert linha['Último Preço Pago (R$)'] == ""
        assert linha['Var. vs Último (%)'] == ""
        assert aviso is False

    def test_item_unico_com_historico_preco_igual_variacao_zero(self):
        cotacao = pd.DataFrame({
            'Código': ['1268'], 'Descrição': ['Parafuso'], 'Qtd': ['10'],
            'Valor Unitário': ['10,00'], 'Fornecedor': ['Fornecedor A'],
        })
        base = _base_precos([
            ['0000001268', 10.0, pd.Timestamp('2026-01-01'), 'Fornecedor Antigo', 10.0, 10.0, 10.0],
        ])
        df_final, _ = processar_mapa_cotacao(cotacao, base)

        linha = df_final.iloc[0]
        assert linha['Var. vs Último (%)'] == 0.0
        assert linha['Var. vs Médio (%)'] == 0.0
        assert linha['Observação'] == 'Próximo da média histórica'


class TestMultiplosFornecedoresMesmoItem:
    def test_melhor_cotacao_e_o_menor_valor_entre_fornecedores(self):
        # Mapa "bruto": mesmo código em 3 linhas (uma por fornecedor cotando
        # o mesmo item) - só a primeira linha do grupo tem o código
        # preenchido (ffill cobre isso, ver Passo 2 da skill).
        cotacao = pd.DataFrame({
            'Código': ['1268', None, None],
            'Descrição': ['Parafuso', 'Parafuso', 'Parafuso'],
            'Qtd': ['10', '10', '10'],
            'Valor Unitário': ['15,00', '9,90', '11,00'],
            'Fornecedor': ['Fornecedor Caro', 'Fornecedor Barato', 'Fornecedor Médio'],
        })
        df_final, _ = processar_mapa_cotacao(cotacao, _base_precos([]))

        assert len(df_final) == 1
        linha = df_final.iloc[0]
        assert linha['Valor Cotado (R$)'] == 9.90
        assert linha['Fornecedor Cotado'] == 'Fornecedor Barato'

    def test_empate_de_preco_entre_fornecedores_fica_com_um_deles(self):
        cotacao = pd.DataFrame({
            'Código': ['1268', None],
            'Descrição': ['Parafuso', 'Parafuso'],
            'Qtd': ['10', '10'],
            'Valor Unitário': ['10,00', '10,00'],
            'Fornecedor': ['Fornecedor A', 'Fornecedor B'],
        })
        df_final, _ = processar_mapa_cotacao(cotacao, _base_precos([]))

        assert len(df_final) == 1
        assert df_final.iloc[0]['Valor Cotado (R$)'] == 10.0
        assert df_final.iloc[0]['Fornecedor Cotado'] in ('Fornecedor A', 'Fornecedor B')

    def test_status_vencedor_filtra_so_a_linha_vencedora(self):
        cotacao = pd.DataFrame({
            'Código': ['1268', None],
            'Descrição': ['Parafuso', 'Parafuso'],
            'Qtd': ['10', '10'],
            'Valor Unitário': ['15,00', '9,90'],
            'Fornecedor': ['Fornecedor Caro', 'Fornecedor Barato'],
            'Status': ['', 'Vencedor'],
        })
        df_final, _ = processar_mapa_cotacao(cotacao, _base_precos([]))

        assert len(df_final) == 1
        assert df_final.iloc[0]['Fornecedor Cotado'] == 'Fornecedor Barato'
        assert df_final.iloc[0]['Valor Cotado (R$)'] == 9.90


class TestVariacaoEObservacao:
    def test_preco_muito_acima_da_media_marca_acima_da_media(self):
        cotacao = pd.DataFrame({
            'Código': ['1268'], 'Descrição': ['Parafuso'], 'Qtd': ['10'],
            'Valor Unitário': ['20,00'], 'Fornecedor': ['Fornecedor A'],
        })
        base = _base_precos([
            ['0000001268', 10.0, pd.Timestamp('2026-01-01'), 'Fornecedor X', 10.0, 8.0, 12.0],
        ])
        df_final, aviso = processar_mapa_cotacao(cotacao, base)
        linha = df_final.iloc[0]
        assert linha['Var. vs Médio (%)'] == 100.0
        assert linha['Var. vs Último (%)'] == 100.0
        assert linha['Observação'] == 'Acima da média histórica'

    def test_preco_muito_abaixo_da_media_marca_abaixo_da_media(self):
        cotacao = pd.DataFrame({
            'Código': ['1268'], 'Descrição': ['Parafuso'], 'Qtd': ['10'],
            'Valor Unitário': ['5,00'], 'Fornecedor': ['Fornecedor A'],
        })
        base = _base_precos([
            ['0000001268', 10.0, pd.Timestamp('2026-01-01'), 'Fornecedor X', 10.0, 5.0, 12.0],
        ])
        df_final, _ = processar_mapa_cotacao(cotacao, base)
        linha = df_final.iloc[0]
        assert linha['Var. vs Médio (%)'] == -50.0
        assert linha['Observação'] == 'Abaixo da média histórica'

    def test_aviso_de_escala_dispara_quando_maioria_esta_fora_da_curva(self):
        # Cenário lote vs. unitário: mapa cotado em "R$ por lote" contra um
        # histórico de preço unitário -> razão >10x sistemática em >30% dos
        # itens deve disparar o aviso.
        cotacao = pd.DataFrame({
            'Código': ['1', '2', '3', '4'],
            'Descrição': ['Item 1', 'Item 2', 'Item 3', 'Item 4'],
            'Qtd': ['1', '1', '1', '1'],
            'Valor Unitário': ['1000,00', '2000,00', '1500,00', '10,00'],
            'Fornecedor': ['F1', 'F2', 'F3', 'F4'],
        })
        base = _base_precos([
            ['0000000001', 10.0, pd.Timestamp('2026-01-01'), 'X', 10.0, 8.0, 12.0],
            ['0000000002', 20.0, pd.Timestamp('2026-01-01'), 'X', 20.0, 18.0, 22.0],
            ['0000000003', 15.0, pd.Timestamp('2026-01-01'), 'X', 15.0, 13.0, 17.0],
            ['0000000004', 10.0, pd.Timestamp('2026-01-01'), 'X', 10.0, 8.0, 12.0],
        ])
        df_final, aviso = processar_mapa_cotacao(cotacao, base)
        assert aviso is True

    def test_sem_aviso_quando_precos_estao_na_mesma_escala(self):
        cotacao = pd.DataFrame({
            'Código': ['1268'], 'Descrição': ['Parafuso'], 'Qtd': ['10'],
            'Valor Unitário': ['10,50'], 'Fornecedor': ['Fornecedor A'],
        })
        base = _base_precos([
            ['0000001268', 10.0, pd.Timestamp('2026-01-01'), 'Fornecedor X', 10.0, 8.0, 12.0],
        ])
        _, aviso = processar_mapa_cotacao(cotacao, base)
        assert aviso is False


class TestValorUnitarioComDesconto:
    """Quando a planilha traz TOTAL e Desconto separados do Vl.Unitário
    bruto (formato real do TOTVS, confirmado com arquivo do usuário
    021132-1.xlsx), o valor cotado tem que ser o unitário JÁ com o
    desconto aplicado: (TOTAL - Desconto) / Qtde — nunca o Vl.Unitário
    bruto. Fórmula e nomes de coluna conferidos com a planilha real do
    usuário (que já fazia essa conta manualmente numa coluna auxiliar)."""

    def test_usa_total_menos_desconto_dividido_pela_qtde(self):
        cotacao = pd.DataFrame({
            'Código': ['2892'], 'Descrição': ['Cinta Carga'], 'Qtde': ['2'],
            'Vl.Unitario': ['68,000'], 'TOTAL': ['123,05'], 'Desconto': ['6,80'],
            'Fornecedor': ['Fornecedor A'],
        })
        df_final, _ = processar_mapa_cotacao(cotacao, _base_precos([]))
        # (123,05 - 6,80) / 2 = 58,125
        assert df_final.iloc[0]['Valor Cotado (R$)'] == pytest.approx(58.125)

    def test_desconto_zero_valor_liquido_igual_ao_bruto(self):
        cotacao = pd.DataFrame({
            'Código': ['2892'], 'Descrição': ['Cinta Carga'], 'Qtde': ['2'],
            'Vl.Unitario': ['31,000'], 'TOTAL': ['62,00'], 'Desconto': ['0'],
            'Fornecedor': ['Fornecedor A'],
        })
        df_final, _ = processar_mapa_cotacao(cotacao, _base_precos([]))
        assert df_final.iloc[0]['Valor Cotado (R$)'] == pytest.approx(31.0)

    def test_ignora_vl_unitario_bruto_quando_total_e_desconto_existem(self):
        # Vl.Unitario bruto (100) é bem maior que o líquido calculado (45) —
        # se a função usasse o bruto por engano, o teste pegaria.
        cotacao = pd.DataFrame({
            'Código': ['1268'], 'Descrição': ['Item'], 'Qtde': ['1'],
            'Vl.Unitario': ['100,00'], 'TOTAL': ['100,00'], 'Desconto': ['55,00'],
            'Fornecedor': ['Fornecedor A'],
        })
        df_final, _ = processar_mapa_cotacao(cotacao, _base_precos([]))
        assert df_final.iloc[0]['Valor Cotado (R$)'] == pytest.approx(45.0)

    def test_sem_coluna_total_ou_desconto_usa_vl_unitario_bruto_normalmente(self):
        # Formato antigo (sem TOTAL/Desconto) continua funcionando como
        # antes — não pode quebrar os arquivos que não têm essas colunas.
        cotacao = pd.DataFrame({
            'Código': ['1268'], 'Descrição': ['Parafuso'], 'Qtd': ['10'],
            'Valor Unitário': ['12,50'], 'Fornecedor': ['Fornecedor A'],
        })
        df_final, _ = processar_mapa_cotacao(cotacao, _base_precos([]))
        assert df_final.iloc[0]['Valor Cotado (R$)'] == pytest.approx(12.5)

    def test_total_vazio_cai_pro_vl_unitario_bruto(self):
        cotacao = pd.DataFrame({
            'Código': ['1268'], 'Descrição': ['Item'], 'Qtde': ['1'],
            'Vl.Unitario': ['20,00'], 'TOTAL': [''], 'Desconto': ['5,00'],
            'Fornecedor': ['Fornecedor A'],
        })
        df_final, _ = processar_mapa_cotacao(cotacao, _base_precos([]))
        assert df_final.iloc[0]['Valor Cotado (R$)'] == pytest.approx(20.0)

    def test_melhor_cotacao_considera_o_valor_liquido_nao_o_bruto(self):
        # Fornecedor Caro tem Vl.Unitario bruto MENOR mas desconto pequeno
        # (líquido 90); Fornecedor Barato tem bruto maior mas desconto
        # grande (líquido 45) — o vencedor tem que ser o de líquido menor.
        cotacao = pd.DataFrame({
            'Código': ['1268', None],
            'Descrição': ['Item', 'Item'],
            'Qtde': ['1', '1'],
            'Vl.Unitario': ['95,00', '100,00'],
            'TOTAL': ['95,00', '100,00'],
            'Desconto': ['5,00', '55,00'],
            'Fornecedor': ['Fornecedor Caro Aparente', 'Fornecedor Barato de Verdade'],
        })
        df_final, _ = processar_mapa_cotacao(cotacao, _base_precos([]))
        assert len(df_final) == 1
        assert df_final.iloc[0]['Fornecedor Cotado'] == 'Fornecedor Barato de Verdade'
        assert df_final.iloc[0]['Valor Cotado (R$)'] == pytest.approx(45.0)


class TestRepresentatividade:
    """Representatividade (%): quanto o valor total da linha (Valor Cotado
    × Qtd) pesa dentro do valor total de toda a cotação — ajuda a enxergar
    quais itens concentram o valor (análise ABC/Pareto)."""

    def test_dois_itens_representatividade_soma_100(self):
        cotacao = pd.DataFrame({
            'Código': ['1', '2'],
            'Descrição': ['Item 1', 'Item 2'],
            'Qtd': ['10', '10'],
            'Valor Unitário': ['90,00', '10,00'],
            'Fornecedor': ['F1', 'F2'],
        })
        df_final, _ = processar_mapa_cotacao(cotacao, _base_precos([]))
        # item1: 900 de 1000 -> 90%; item2: 100 de 1000 -> 10%
        linha1 = df_final[df_final['Código'] == '0000000001'].iloc[0]
        linha2 = df_final[df_final['Código'] == '0000000002'].iloc[0]
        assert linha1['Representatividade (%)'] == pytest.approx(90.0)
        assert linha2['Representatividade (%)'] == pytest.approx(10.0)
        assert (linha1['Representatividade (%)'] + linha2['Representatividade (%)']) == pytest.approx(100.0)

    def test_considera_a_quantidade_nao_so_o_preco_unitario(self):
        # Preço unitário igual nos dois, mas quantidades bem diferentes —
        # a representatividade tem que refletir o valor TOTAL da linha,
        # não só o preço unitário.
        cotacao = pd.DataFrame({
            'Código': ['1', '2'],
            'Descrição': ['Item 1', 'Item 2'],
            'Qtd': ['90', '10'],
            'Valor Unitário': ['1,00', '1,00'],
            'Fornecedor': ['F1', 'F2'],
        })
        df_final, _ = processar_mapa_cotacao(cotacao, _base_precos([]))
        linha1 = df_final[df_final['Código'] == '0000000001'].iloc[0]
        linha2 = df_final[df_final['Código'] == '0000000002'].iloc[0]
        assert linha1['Representatividade (%)'] == pytest.approx(90.0)
        assert linha2['Representatividade (%)'] == pytest.approx(10.0)

    def test_item_unico_representa_100_por_cento(self):
        cotacao = pd.DataFrame({
            'Código': ['1268'], 'Descrição': ['Parafuso'], 'Qtd': ['5'],
            'Valor Unitário': ['20,00'], 'Fornecedor': ['Fornecedor A'],
        })
        df_final, _ = processar_mapa_cotacao(cotacao, _base_precos([]))
        assert df_final.iloc[0]['Representatividade (%)'] == pytest.approx(100.0)


class TestColunaValorAlternativa:
    def test_sem_coluna_de_valor_reconhecivel_tenta_outra_coluna_numerica(self):
        # Export "cru" às vezes não tem uma coluna óbvia de valor: a função
        # cai para a primeira coluna "sobrando" (nunca uma já identificada
        # por papel - código, item, descrição, qtd, fornecedor etc.) com
        # número > 0 e diferente da quantidade.
        cotacao = pd.DataFrame({
            'Código': ['SKU-1268'],
            'Descrição': ['Parafuso'],
            'Qtd': ['10'],
            'Coluna Misteriosa': ['25,00'],
            'Fornecedor': ['Fornecedor A'],
        })
        df_final, _ = processar_mapa_cotacao(cotacao, _base_precos([]))
        assert len(df_final) == 1
        assert df_final.iloc[0]['Valor Cotado (R$)'] == 25.0

    def test_sem_nenhum_valor_positivo_item_e_descartado(self):
        cotacao = pd.DataFrame({
            'Código': ['SKU-1268'], 'Descrição': ['Parafuso'], 'Qtd': ['10'],
            'Fornecedor': ['Fornecedor A'],
        })
        df_final, _ = processar_mapa_cotacao(cotacao, _base_precos([]))
        assert df_final.empty

    def test_codigo_puramente_numerico_nao_e_confundido_com_preco(self):
        # Regressão do bug corrigido: quando o código do produto é só
        # dígitos (o formato real do TOTVS, ex. "1268") e o mapa não tem
        # nenhuma coluna reconhecível de valor unitário, o fallback não
        # deve mais considerar a própria coluna de Código (nem Item,
        # Descrição, Qtd, Fornecedor etc.) como candidata a preço - só
        # colunas "sobrando" como "Coluna Misteriosa" entram na varredura.
        cotacao = pd.DataFrame({
            'Código': ['1268'],
            'Descrição': ['Parafuso'],
            'Qtd': ['10'],
            'Coluna Misteriosa': ['25,00'],
            'Fornecedor': ['Fornecedor A'],
        })
        df_final, _ = processar_mapa_cotacao(cotacao, _base_precos([]))
        assert len(df_final) == 1
        assert df_final.iloc[0]['Valor Cotado (R$)'] == 25.0

    def test_codigo_puramente_numerico_sem_nenhuma_coluna_sobrando_e_descartado(self):
        # Se depois de excluir as colunas identificadas não sobrar nenhuma
        # coluna candidata a preço, o item é descartado (não confunde mais
        # o Código com o preço só porque não achou nada melhor).
        cotacao = pd.DataFrame({
            'Código': ['1268'], 'Descrição': ['Parafuso'], 'Qtd': ['10'],
            'Fornecedor': ['Fornecedor A'],
        })
        df_final, _ = processar_mapa_cotacao(cotacao, _base_precos([]))
        assert df_final.empty


class TestPrioridadeRazaoSocial:
    def test_razao_social_tem_prioridade_sobre_fornecedor(self):
        cotacao = pd.DataFrame({
            'Código': ['1268'], 'Descrição': ['Parafuso'], 'Qtd': ['10'],
            'Valor Unitário': ['10,00'],
            'Fornecedor': ['000079'],
            'Razão Social': ['LJ GUERRA E CIA LTDA'],
        })
        df_final, _ = processar_mapa_cotacao(cotacao, _base_precos([]))
        assert df_final.iloc[0]['Fornecedor Cotado'] == 'LJ GUERRA E CIA LTDA'


class TestExtrairNumeroCotacao:
    """extrair_numero_cotacao acha o número da cotação (ex.: "021132") na
    coluna "COTACAO :" do export do TOTVS, repetida em toda linha — usado
    pra nomear os arquivos exportados (PDF/Excel) igual ao arquivo original."""

    def test_acha_o_numero_na_coluna_cotacao(self):
        cotacao = pd.DataFrame({
            'COTACAO :': ['021132', '021132'],
            'Produto': ['1268', '1930'],
        })
        assert extrair_numero_cotacao(cotacao) == '021132'

    def test_sem_coluna_de_cotacao_devolve_none(self):
        cotacao = pd.DataFrame({'Produto': ['1268'], 'Descrição': ['Parafuso']})
        assert extrair_numero_cotacao(cotacao) is None

    def test_cotacao_vazia_devolve_none(self):
        assert extrair_numero_cotacao(pd.DataFrame()) is None

    def test_coluna_de_cotacao_toda_vazia_devolve_none(self):
        cotacao = pd.DataFrame({'COTACAO :': ['', None], 'Produto': ['1268', '1930']})
        assert extrair_numero_cotacao(cotacao) is None

    def test_ignora_linhas_vazias_e_usa_o_primeiro_valor_valido(self):
        cotacao = pd.DataFrame({'COTACAO :': ['', '021132', '021132'], 'Produto': ['x', 'y', 'z']})
        assert extrair_numero_cotacao(cotacao) == '021132'


def test_guarda_todas_as_cotacoes_alem_da_mais_barata():
    cotacao = pd.DataFrame({
        'Item': ['1', '1', '1'], 'Código': ['100', '100', '100'], 'Descrição': ['Parafuso'] * 3,
        'Qtd': [10, 10, 10], 'Fornecedor': ['A', 'B', 'C'], 'Valor Unitário': ['5,00', '4,00', '6,00'],
    })
    df_final, _ = processar_mapa_cotacao(cotacao, _base_precos([]))
    assert list(df_final['Fornecedor Cotado']) == ['B']
    todas = df_final.attrs['cotacoes_todas']
    assert sorted(todas['Fornecedor Cotado']) == ['A', 'B', 'C']
    assert set(todas.columns) >= {'Item', 'Código', 'Qtd', 'Valor Cotado (R$)', 'Fornecedor Cotado'}


def _cotacao_tres_propostas():
    # valor = total da nota por unidade (qtd 1), como no exemplo da área de compras
    return pd.DataFrame({
        'Item': ['1', '1', '1'], 'Código': ['100', '100', '100'], 'Descrição': ['Serviço'] * 3,
        'Qtd': [1, 1, 1], 'Fornecedor': ['A', 'B', 'C'], 'Valor Unitário': ['126500,00', '112000,00', '121440,00'],
    })


def _custo_do_exemplo(df):
    import custo_real as cr
    p = cr.Premissas()
    p.risco_perda['Amarelo'] = 20.0
    p.custo_correcao = {'C': 1500.0}
    fichas = {'A': {'Regime': 'Lucro Real', 'Semáforo': 'Verde'},
              'B': {'Regime': 'Simples Nacional', 'Semáforo': 'Verde'},
              'C': {'Regime': 'Lucro Presumido', 'Semáforo': 'Amarelo'}}
    return cr.custo_unitario(df, fichas, p)


def test_sem_funcao_de_custo_a_melhor_cotacao_e_o_menor_valor():
    df_final, _ = processar_mapa_cotacao(_cotacao_tres_propostas(), _base_precos([]))
    linha = df_final.iloc[0]
    assert linha['Fornecedor Cotado'] == 'B'
    assert linha['Custo Real (R$)'] == pytest.approx(112000.0)  # sem crédito conhecido = o próprio valor


def test_com_funcao_de_custo_a_melhor_cotacao_e_o_menor_custo_real():
    df_final, _ = processar_mapa_cotacao(_cotacao_tres_propostas(), _base_precos([]), _custo_do_exemplo)
    linha = df_final.iloc[0]
    assert linha['Fornecedor Cotado'] == 'A'          # nota mais cara, mas crédito integral
    assert linha['Valor Cotado (R$)'] == pytest.approx(126500.0)
    assert linha['Custo Real (R$)'] == pytest.approx(100000.0)
    todas = df_final.attrs['cotacoes_todas']
    assert sorted(todas['Fornecedor Cotado']) == ['A', 'B', 'C']
