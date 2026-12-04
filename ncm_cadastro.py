"""NCM por Código ERP, lido da extração do cadastro de produtos (SysMat).

A planilha fica no projeto consulta-cadastro-produtos (fora do git, só na
máquina local). Sem ela (ex.: Streamlit Cloud) o resultado é um dict vazio.
"""
import glob
import os
import re
import warnings

from logica_cotacao import normalizar_codigo

PASTA_PADRAO = os.path.join(os.path.expanduser("~"), "Documents", "consulta-cadastro-produtos", "base")
COLUNAS_ERP = ("Código ERP", "Código ERP 2", "Código ERP 3")


def achar_planilha():
    caminho = os.environ.get("CADASTRO_PRODUTOS_XLSX")
    if caminho:
        return caminho if os.path.isfile(caminho) else None
    achados = sorted(glob.glob(os.path.join(PASTA_PADRAO, "ExtracaoItensBusca_*.xlsx")))
    return achados[-1] if achados else None


def carregar_ncm_por_codigo(caminho=None):
    """Devolve {codigo_normalizado_10_digitos: ncm_8_digitos}. Só NCMs com 8 dígitos."""
    caminho = caminho or achar_planilha()
    if not caminho or not os.path.isfile(caminho):
        return {}
    import openpyxl
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        wb = openpyxl.load_workbook(caminho, read_only=True, data_only=True)
    ws = wb.active
    linhas = ws.iter_rows(values_only=True)
    cab = [str(c or "").strip() for c in next(linhas, [])]
    if "NCM" not in cab:
        return {}
    i_ncm = cab.index("NCM")
    i_erp = [cab.index(c) for c in COLUNAS_ERP if c in cab]
    mapa = {}
    for r in linhas:
        ncm = re.sub(r"\D", "", str(r[i_ncm] or ""))
        if len(ncm) != 8:
            continue
        for i in i_erp:
            bruto = r[i]
            if bruto in (None, "", "None"):
                continue
            codigo = normalizar_codigo(bruto)
            if codigo:
                mapa.setdefault(codigo, ncm)
    wb.close()
    return mapa
