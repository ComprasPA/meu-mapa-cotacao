"""Custo real da compra: valor da nota menos os créditos de IBS/CBS que ela gera (sem Streamlit).

Com a reforma tributária, o menor valor cotado nem sempre é a melhor condição: o comprador
no regime regular recupera como crédito o IBS/CBS destacado na nota, e esse crédito depende
do regime do fornecedor. Modelo (mesmo do exemplo da área de compras):

    custo real = valor da nota - crédito aproveitável + perda esperada de crédito + custo de correção

- Fornecedor do regime regular: crédito = IBS/CBS destacado = nota x alíq / (1 + alíq)
  (o imposto vai "por fora" do preço; o valor cotado é o total da nota).
- Fornecedor do Simples Nacional (IBS/CBS dentro do DAS): o comprador só se credita do que o DAS
  recolheu, um percentual do valor da nota (LC 214/2025, art. 47). Premissa editável.
- MEI e pessoa física: sem crédito (premissa editável para o MEI).
- Perda esperada = chance de perder o crédito x crédito. O crédito depende de o imposto da
  operação anterior ter sido extinto (pago/split payment) e de a nota sair correta; a chance vem
  do semáforo do fornecedor (editável).
- Custo de correção: custo fixo por fornecedor (ex.: pedir nota corrigida), contado uma vez.

As alíquotas e percentuais são PREMISSAS DE SIMULAÇÃO, não valores oficiais.
"""
import unicodedata
from dataclasses import dataclass, field

import pandas as pd

REGULAR, SIMPLES, MEI, PESSOA_FISICA, DESCONHECIDO = "Regular", "Simples", "MEI", "Pessoa física", "Desconhecido"


@dataclass
class Premissas:
    aliquota_total: float = 26.5          # % de IBS + CBS sobre o preço (por fora)
    credito_simples_pct: float = 6.0      # % do valor da nota que o Simples gera de crédito
    credito_mei_pct: float = 0.0          # % do valor da nota que o MEI gera de crédito
    risco_perda: dict = field(default_factory=lambda: {
        "Verde": 0.0, "Amarelo": 5.0, "Sem dados": 10.0, "Vermelho": 100.0})  # % do crédito perdido
    custo_correcao: dict = field(default_factory=dict)  # {fornecedor: R$}


def _sem_acento(txt):
    return unicodedata.normalize("NFKD", str(txt or "")).encode("ascii", "ignore").decode().lower()


def classificar_regime(texto):
    """Regime tributário (texto do cadastro ou da Receita) -> Regular, Simples, MEI, Pessoa física."""
    t = _sem_acento(texto)
    if not t.strip():
        return DESCONHECIDO
    if "pessoa fisica" in t:
        return PESSOA_FISICA
    if "nao optante" in t or "lucro" in t or "regular" in t:
        return REGULAR
    if t.startswith("mei") or " mei" in t:
        return MEI
    if "simples" in t:
        return SIMPLES
    return DESCONHECIDO


def credito_da_nota(nota, regime, p: Premissas):
    """(IBS/CBS destacado na nota, crédito aproveitável antes do risco). Regime desconhecido = regular."""
    if regime in (REGULAR, DESCONHECIDO):
        destacado = nota * p.aliquota_total / (100 + p.aliquota_total)
        return destacado, destacado
    if regime == SIMPLES:
        return 0.0, nota * p.credito_simples_pct / 100
    if regime == MEI:
        return 0.0, nota * p.credito_mei_pct / 100
    return 0.0, 0.0


def calcular_linhas(cotacoes, fichas, p: Premissas):
    """Uma linha por cotação (item x fornecedor) com nota, crédito, perda esperada e custo real.

    `cotacoes`: colunas Item, Código, Descrição, Qtd, Valor Cotado (R$), Fornecedor Cotado.
    `fichas`: {fornecedor: ficha} de fornecedores_situacao.montar_fichas ({} se indisponível).
    """
    linhas = []
    for _, row in cotacoes.iterrows():
        forn = str(row["Fornecedor Cotado"])
        ficha = fichas.get(forn, {})
        regime = classificar_regime(ficha.get("Regime", ""))
        semaforo = ficha.get("Semáforo", "Sem dados")
        nota = float(row["Valor Cotado (R$)"]) * float(row["Qtd"])
        destacado, credito = credito_da_nota(nota, regime, p)
        risco = p.risco_perda.get(semaforo, p.risco_perda.get("Sem dados", 0.0))
        perda = credito * risco / 100
        linhas.append({
            "Item": row["Item"], "Código": row["Código"], "Descrição": row["Descrição"],
            "Qtd": float(row["Qtd"]), "Fornecedor": forn, "Regime": regime, "Semáforo": semaforo,
            "Valor unitário (R$)": float(row["Valor Cotado (R$)"]),
            "Nota (R$)": nota, "IBS/CBS destacado (R$)": destacado,
            "Crédito aproveitável (R$)": credito, "Perda esperada (R$)": perda,
            "Custo real (R$)": nota - credito + perda,
        })
    return pd.DataFrame(linhas)


def resumo_por_fornecedor(linhas, p: Premissas):
    """Totais por fornecedor (formato do exemplo): nota, destaque, crédito, risco, correção, custo real."""
    if linhas.empty:
        return pd.DataFrame()
    g = linhas.groupby("Fornecedor", sort=False)
    r = g.agg(**{
        "Regime": ("Regime", "first"), "Semáforo": ("Semáforo", "first"), "Itens cotados": ("Código", "nunique"),
        "Nota (R$)": ("Nota (R$)", "sum"), "IBS/CBS destacado (R$)": ("IBS/CBS destacado (R$)", "sum"),
        "Crédito aproveitável (R$)": ("Crédito aproveitável (R$)", "sum"),
        "Perda esperada (R$)": ("Perda esperada (R$)", "sum"),
    }).reset_index()
    r["Preço sem IBS/CBS (R$)"] = r["Nota (R$)"] - r["IBS/CBS destacado (R$)"]
    r["Custo de correção (R$)"] = r["Fornecedor"].map(lambda f: float(p.custo_correcao.get(f, 0.0)))
    r["Custo real (R$)"] = (r["Nota (R$)"] - r["Crédito aproveitável (R$)"]
                            + r["Perda esperada (R$)"] + r["Custo de correção (R$)"])
    return r


def ranking_fornecedores(resumo):
    """Ranking pela nota e pelo custo real, só entre quem cotou todos os itens (cobertura completa)."""
    if resumo.empty:
        return [], [], []
    maximo = resumo["Itens cotados"].max()
    completos = resumo[resumo["Itens cotados"] == maximo]
    parciais = resumo[resumo["Itens cotados"] < maximo]["Fornecedor"].tolist()
    pela_nota = completos.sort_values("Nota (R$)")["Fornecedor"].tolist()
    pelo_custo = completos.sort_values("Custo real (R$)")["Fornecedor"].tolist()
    return pela_nota, pelo_custo, parciais


def escolha_por_item(linhas):
    """Por item: a cotação de menor valor x a de menor custo real (por unidade, mesma qtd)."""
    registros = []
    for _, g in linhas.groupby("Código", sort=False):
        menor_valor = g.sort_values(["Nota (R$)", "Custo real (R$)"]).iloc[0]
        menor_custo = g.sort_values(["Custo real (R$)", "Nota (R$)"]).iloc[0]
        registros.append({
            "Item": g["Item"].iloc[0], "Código": g["Código"].iloc[0], "Descrição": g["Descrição"].iloc[0],
            "Cotações": len(g),
            "Menor valor": menor_valor["Fornecedor"], "Nota (menor valor)": menor_valor["Nota (R$)"],
            "Custo real (menor valor)": menor_valor["Custo real (R$)"],
            "Menor custo real": menor_custo["Fornecedor"], "Nota (menor custo)": menor_custo["Nota (R$)"],
            "Custo real (menor custo)": menor_custo["Custo real (R$)"],
            "Muda o fornecedor": menor_valor["Fornecedor"] != menor_custo["Fornecedor"],
            "Economia (R$)": menor_valor["Custo real (R$)"] - menor_custo["Custo real (R$)"],
        })
    return pd.DataFrame(registros)


def cenarios(escolhas, p: Premissas):
    """Fechar tudo pelo menor valor x pelo menor custo real: nota, custo real e fornecedores usados.

    O custo de correção entra uma vez por fornecedor usado em cada cenário.
    """
    def total(col_forn, col_nota, col_custo):
        usados = set(escolhas[col_forn])
        correcao = sum(float(p.custo_correcao.get(f, 0.0)) for f in usados)
        return {"Nota (R$)": escolhas[col_nota].sum(),
                "Custo real (R$)": escolhas[col_custo].sum() + correcao,
                "Fornecedores": len(usados), "Correção (R$)": correcao}
    return (total("Menor valor", "Nota (menor valor)", "Custo real (menor valor)"),
            total("Menor custo real", "Nota (menor custo)", "Custo real (menor custo)"))


def premissas_do_estado(estado, fornecedores=()):
    """Premissas a partir dos widgets da tela (st.session_state); sem widget, valem os padrões.

    As chaves são as de ui_custo_real. Lido no começo da execução, antes de a seção ser
    desenhada, para que a escolha do melhor fornecedor use as premissas já editadas.
    """
    p = Premissas()
    p.aliquota_total = float(estado.get("cr_aliq", p.aliquota_total))
    p.credito_simples_pct = float(estado.get("cr_simples", p.credito_simples_pct))
    p.credito_mei_pct = float(estado.get("cr_mei", p.credito_mei_pct))
    for nome, chave in (("Verde", "cr_r_verde"), ("Amarelo", "cr_r_amarelo"),
                        ("Sem dados", "cr_r_semdados"), ("Vermelho", "cr_r_vermelho")):
        p.risco_perda[nome] = float(estado.get(chave, p.risco_perda[nome]))
    for forn in fornecedores:
        p.custo_correcao[forn] = float(estado.get(f"cr_corr_{forn}", 0.0))
    return p


def custo_unitario(cotacoes, fichas, p: Premissas):
    """Custo real por unidade de cada cotação (mesmo índice de `cotacoes`): é o 'preço menos crédito'."""
    linhas = calcular_linhas(cotacoes, fichas, p)
    qtd = linhas["Qtd"].where(linhas["Qtd"] > 0, 1.0)
    return pd.Series((linhas["Custo real (R$)"] / qtd).to_numpy(), index=cotacoes.index)
