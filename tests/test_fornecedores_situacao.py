import pandas as pd

import fornecedores_situacao as fs


def _cadastro():
    return pd.DataFrame([
        {"FORNECEDOR": "ALFA COMERCIO LTDA", "CNPJ": "11.222.333/0001-81", "REGIME_TRIBUTARIO": "Lucro Real",
         "CONTATO": "(92) 99999-1111", "VENDEDOR": "Ana", "EMAIL": "a@alfa.com", "TELEFONE_FIXO": ""},
        {"FORNECEDOR": "BETA & CIA LTDA", "CNPJ": "04555666000100", "REGIME_TRIBUTARIO": "",
         "CONTATO": "", "VENDEDOR": "", "EMAIL": "", "TELEFONE_FIXO": "(92) 3333-4444"},
        {"FORNECEDOR": "GAMA MATERIAIS ELETRICOS", "CNPJ": "77888999000155", "REGIME_TRIBUTARIO": "MEI",
         "CONTATO": "", "VENDEDOR": "", "EMAIL": "", "TELEFONE_FIXO": ""},
    ])


def _situacao():
    return pd.DataFrame([
        {"CNPJ": "11222333000181", "SITUACAO_CADASTRAL": "Ativa", "REGIME_RECEITA": "Lucro",
         "CONSULTADO_EM": "2026-11-29", "CND": "regular", "PROTESTOS": "sem protesto",
         "SEMAFORO": "Verde", "MOTIVO_SEMAFORO": "regime conhecido e regularidade confirmada", "NOME": ""},
        # CNPJ sem zero à esquerda, como o Sheets devolve número
        {"CNPJ": "4555666000100", "SITUACAO_CADASTRAL": "Baixada", "REGIME_RECEITA": "Simples Nacional",
         "CONSULTADO_EM": "2026-11-29", "CND": "pendente", "PROTESTOS": "pendente",
         "SEMAFORO": "Vermelho", "MOTIVO_SEMAFORO": "situação cadastral: baixada", "NOME": ""},
    ])


def test_normalizar_nome_tira_acento_pontuacao_e_sufixo():
    assert fs.normalizar_nome("Alfa Comércio Ltda.") == "ALFA COMERCIO"
    assert fs.normalizar_nome("BETA & CIA LTDA") == "BETA E CIA"
    assert fs.normalizar_nome("Delta Indústria S.A.") == "DELTA INDUSTRIA"
    assert fs.normalizar_nome("CASA A") == "CASA A"  # "A" solto não é sufixo


def test_cnpj_completa_zeros_e_formata():
    assert fs.cnpj_14("4555666000100") == "04555666000100"
    assert fs.formatar_cnpj("11222333000181") == "11.222.333/0001-81"


def test_ficha_verde_traz_dados_do_cadastro_e_da_situacao():
    f = fs.montar_fichas(["Alfa Comercio"], _cadastro(), _situacao())[0]
    assert f["Semáforo"] == "Verde" and f["Leitura"] == "Apto para compra"
    assert f["CNPJ"] == "11.222.333/0001-81"
    assert f["Regime"] == "Lucro Real" and f["Contato"] == "(92) 99999-1111" and f["E-mail"] == "a@alfa.com"
    assert f["CND"] == "regular" and f["Consultado em"] == "2026-11-29"


def test_ficha_vermelha_acha_cnpj_mesmo_sem_zero_a_esquerda():
    f = fs.montar_fichas(["BETA E CIA"], _cadastro(), _situacao())[0]
    assert f["Semáforo"] == "Vermelho" and f["Motivo"] == "situação cadastral: baixada"
    assert f["Regime"] == "Simples Nacional"  # cadastro vazio: usa o regime da Receita
    assert f["Telefone fixo"] == "(92) 3333-4444"


def test_no_cadastro_sem_consulta_fiscal_fica_sem_dados():
    f = fs.montar_fichas(["Gama Materiais Eletricos Ltda"], _cadastro(), _situacao())[0]
    assert f["Semáforo"] == "Sem dados" and f["Motivo"] == "sem consulta de situação fiscal"
    assert f["Regime"] == "MEI"


def test_fornecedor_desconhecido_fica_sem_dados():
    f = fs.montar_fichas(["Empresa Nova Que Nao Existe"], _cadastro(), _situacao())[0]
    assert f["Semáforo"] == "Sem dados" and f["Motivo"] == "fornecedor não localizado no cadastro"
    assert f["CNPJ"] == ""


def test_nome_contido_no_cadastro_casa_se_for_unico():
    f = fs.montar_fichas(["GAMA MATERIAIS"], _cadastro(), _situacao())[0]
    assert f["CNPJ"] == "77.888.999/0001-55"


def test_bases_vazias_nao_quebram():
    f = fs.montar_fichas(["Qualquer"], pd.DataFrame(columns=["FORNECEDOR"]), pd.DataFrame())[0]
    assert f["Semáforo"] == "Sem dados"


def test_icone_por_nome():
    fichas = {"X": {"Semáforo": "Vermelho"}}
    assert fs.icone(fichas, "X") == "🔴" and fs.icone(fichas, "Y") == "⚪"


def test_uf_do_endereco():
    from fornecedores_situacao import uf_do_endereco
    assert uf_do_endereco("RUA X, 10, CENTRO, MANAUS - AM, 69000-000") == "AM"
    assert uf_do_endereco("AV. PAULISTA 1000 SAO PAULO/SP 01310-100") == "SP"
    assert uf_do_endereco("Rua das Flores, 5 - Belém - PA") == "PA"
    assert uf_do_endereco("") == "" and uf_do_endereco(None) == ""
    assert uf_do_endereco("RUA DE SEM UF 10") == ""
