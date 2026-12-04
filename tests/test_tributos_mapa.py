import datetime
from decimal import Decimal

import openpyxl
import pandas as pd

import ncm_cadastro
import rtc_client as rc
import tributos_mapa as tm


def _df_final():
    return pd.DataFrame([
        {"Item": "1", "Código": "0000000001", "Descrição": "Parafuso", "Qtd": 100.0,
         "Fornecedor Cotado": "Forn A", "Valor Cotado (R$)": 12.0},
        {"Item": "2", "Código": "0000000002", "Descrição": "Serviço", "Qtd": 1.0,
         "Fornecedor Cotado": "Forn B", "Valor Cotado (R$)": 500.0},
        {"Item": "3", "Código": "0000000003", "Descrição": "Porca", "Qtd": 10.0,
         "Fornecedor Cotado": "Forn A", "Valor Cotado (R$)": 5.0},
    ], index=[10, 11, 12])


def test_preparar_linhas_separa_itens_sem_ncm_e_guarda_posicoes():
    linhas, posicoes, sem = tm.preparar_linhas(_df_final(), {"0000000001": "73181500", "0000000003": "73181600"})
    assert [l["ncm"] for l in linhas] == ["73181500", "73181600"]
    assert [l["base"] for l in linhas] == [1200.0, 50.0]
    assert posicoes == [10, 12]
    assert list(sem["Item"]) == ["2"]


def test_tabela_e_resumo_por_fornecedor_voltam_para_a_linha_de_origem():
    df = _df_final()
    linhas, posicoes, _ = tm.preparar_linhas(df, {"0000000001": "73181500", "0000000003": "73181600"})
    corpo = {"objetos": [
        {"nObj": 1, "estadoItem": "CALCULADO", "tribCalc": {"IBSCBS": {"gIBSCBS": {
            "vBC": "1200.00", "gIBSUF": {"pIBSUF": "0.10", "vIBSUF": "1.20"},
            "gIBSMun": {"pIBSMun": "0.00", "vIBSMun": "0.00"}, "vIBS": "1.20",
            "gCBS": {"pCBS": "0.90", "vCBS": "10.80"}}}}},
        {"nObj": 2, "estadoItem": "INCONSISTENCIA_ENTRADA",
         "erros": [{"code": "REG-011", "title": "NCM não vinculada", "detail": "NCM x cClassTrib"}]},
    ]}
    res = rc.interpretar_resposta(corpo, {"X-CALC-APP-VERSION": "1.7.3"})
    tab = tm.tabela_resultado(df, posicoes, linhas, res)
    assert list(tab["Fornecedor"]) == ["Forn A", "Forn A"]
    assert tab.loc[0, "Total tributos (R$)"] == 12.0
    assert pd.isna(tab.loc[1, "Total tributos (R$)"])
    assert tab.loc[1, "Status"] == "Erro na entrada" and "REG-011" in tab.loc[1, "Observação"]
    resumo = tm.resumo_por_fornecedor(tab)
    assert list(resumo["Fornecedor"]) == ["Forn A"]
    assert resumo.loc[0, "CBS (R$)"] == 10.8 and resumo.loc[0, "Base (R$)"] == 1200.0


def test_resumo_vazio_quando_nada_calculou():
    tab = pd.DataFrame({"Fornecedor": ["A"], "Base (R$)": [1.0], "CBS (R$)": [None],
                        "IBS (R$)": [None], "Total tributos (R$)": [None]})
    assert tm.resumo_por_fornecedor(tab).empty


def _planilha(tmp_path, linhas):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Código SysMat", "Código ERP", "Código ERP 2", "Código ERP 3", "NCM"])
    for l in linhas:
        ws.append(l)
    caminho = tmp_path / "ExtracaoItensBusca_20261007_1323.xlsx"
    wb.save(caminho)
    return str(caminho)


def test_carregar_ncm_normaliza_codigo_e_ignora_ncm_invalido(tmp_path):
    caminho = _planilha(tmp_path, [
        ["1", "0000000001", "", "", "73181500"],
        ["2", "2", "", "", "7318.16.00"],          # ERP sem zeros, NCM com pontos
        ["3", "None", "", "", "73181500"],         # sem ERP
        ["4", "0000000004", "", "", "None"],       # sem NCM
        ["5", "0000000005", "", "", "00001709"],   # 8 dígitos (código de serviço): entra, a API é quem recusa
        ["6", "0000000006", "0000000007", "", "12345"],  # NCM curto
    ])
    mapa = ncm_cadastro.carregar_ncm_por_codigo(caminho)
    assert mapa == {"0000000001": "73181500", "0000000002": "73181600", "0000000005": "00001709"}


def test_sem_planilha_devolve_vazio(tmp_path, monkeypatch):
    monkeypatch.setenv("CADASTRO_PRODUTOS_XLSX", str(tmp_path / "nao_existe.xlsx"))
    assert ncm_cadastro.carregar_ncm_por_codigo() == {}
