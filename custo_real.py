"""Custo real da compra: valor da nota menos os créditos de IBS/CBS que ela gera (sem Streamlit).

Com a reforma tributária, o menor valor cotado nem sempre é a melhor condição: o comprador
no regime regular recupera como crédito o IBS/CBS destacado na nota, e esse crédito depende
do regime do fornecedor. Modelo (mesmo do exemplo da área de compras):

    custo real = valor da nota - crédito aproveitável + perda esperada de crédito + custo de correção

- Fornecedor do regime regular: crédito = IBS/CBS destacado = nota x alíq / (1 + alíq)
  (o imposto vai "por fora" do preço; o valor cotado é o total da nota).
- Fornecedor do Simples Nacional PURO (IBS/CBS dentro do DAS): o comprador só se credita do que o DAS
  recolheu, um percentual do valor da nota (LC 214/2025, art. 47). Premissa editável. Sem a
  informação de puro/híbrido no cadastro, o fornecedor do Simples é tratado como puro.
- Fornecedor do Simples HÍBRIDO (optou pelo regime regular do IBS/CBS): destaca o imposto na nota
  e gera crédito cheio, como o regime regular.
- MEI e pessoa física: sem crédito (premissa editável para o MEI).
- Perda esperada = chance de perder o crédito x crédito. O crédito depende de o imposto da
  operação anterior ter sido extinto (pago/split payment) e de a nota sair correta; a chance vem
  do semáforo do fornecedor (editável).
- Custo de correção: custo fixo por fornecedor (ex.: pedir nota corrigida), contado uma vez.

As alíquotas e percentuais são PREMISSAS DE SIMULAÇÃO, não valores oficiais.
"""
import unicodedata
from dataclasses import dataclass, field, replace

import pandas as pd

REGULAR, MEI, PESSOA_FISICA, DESCONHECIDO = "Regular", "MEI", "Pessoa física", "Desconhecido"
# Simples Nacional: o rótulo SEMPRE diz se é puro ou híbrido.
#   puro    = IBS/CBS recolhido dentro do DAS (crédito do comprador limitado ao que o DAS recolheu);
#   híbrido = optou pelo regime regular do IBS/CBS (destaca na nota, crédito cheio como o regular).
# O cadastro costuma trazer só "Simples Nacional": aí não dá para saber, e o cálculo segue como puro.
SIMPLES_PURO, SIMPLES_HIBRIDO = "Simples puro", "Simples híbrido"
SIMPLES = "Simples (puro/híbrido não informado)"
# Quando o cadastro não informa, a FiscalAPI sugere (fiscalapi.py); o que o fornecedor informou sempre vence.
SIMPLES_PURO_API, SIMPLES_HIBRIDO_API = "Simples puro (sugerido pela API)", "Simples híbrido (sugerido pela API)"
SIMPLES_VIA_DAS = (SIMPLES, SIMPLES_PURO, SIMPLES_PURO_API)   # regimes do Simples cujo crédito vem do DAS
SIMPLES_HIBRIDOS = (SIMPLES_HIBRIDO, SIMPLES_HIBRIDO_API)     # destacam IBS/CBS: crédito cheio
TODOS_SIMPLES = SIMPLES_VIA_DAS + SIMPLES_HIBRIDOS
CHAVE_SUGESTAO_API = "Simples sugerido (API)"                 # na ficha: "hibrido" ou "puro"


# Períodos da simulação. Transição 2027-2028 (LC 214/2025, arts. 344 e 347): IBS 0,05% estadual + 0,05% municipal
# = 0,1% e CBS = alíquota de referência fixada pelo Senado menos 0,1 ponto percentual. Referência da CBS de 2027:
# 11,3% (cálculo aprovado pelo TCU em 28/10/2026; vale se o Senado não fixar outra até 22/12/2026).
TRANSICAO = "Transição 2027–2028"
PLENO = "Regime pleno (referência 2033)"
PERIODOS = (TRANSICAO, PLENO)
CBS_REFERENCIA_2027 = 11.3
IBS_TRANSICAO = 0.1
REDUCAO_CBS_TRANSICAO = 0.1


def aliquotas_da_transicao(cbs_referencia=CBS_REFERENCIA_2027):
    """(total IBS+CBS, IBS) em % na transição 2027-2028: CBS = referência − 0,1 p.p.; IBS = 0,1%."""
    cbs = max(float(cbs_referencia) - REDUCAO_CBS_TRANSICAO, 0.0)
    return cbs + IBS_TRANSICAO, IBS_TRANSICAO


# Fornecedor de fora da ZFM vendendo bem material industrializado de origem nacional a comprador habilitado na ZFM
# (LC 214/2025, arts. 445 a 447): alíquotas de IBS e CBS zero na venda; o IBS pago na entrada no Amazonas (70% da
# alíquota, art. 446) vira crédito do próprio comprador, então o efeito líquido é só o crédito presumido de IBS do
# art. 447: 7,5% do valor da operação (Sul e Sudeste, exceto ES) ou 13,5% (Norte, Nordeste, Centro-Oeste e ES).
# ATENÇÃO à vigência (art. 544 da LC 214): os arts. 446 e 447 só produzem efeitos a partir de 01/01/2029. Em 2027 e 2028
# vale só o art. 445 (IBS e CBS zerados na venda): o fornecedor de fora do AM não destaca imposto e o comprador não tem
# crédito algum dele (nem o presumido). O art. 451 (CBS zero de Manaus para Manaus) vale desde 2026.
UFS_CREDITO_PRESUMIDO_7_5 = frozenset({"PR", "SC", "RS", "SP", "RJ", "MG"})
UFS_CREDITO_PRESUMIDO_13_5 = frozenset({"AC", "AP", "PA", "RO", "RR", "TO", "AL", "BA", "CE", "MA", "PB", "PE", "PI",
                                        "RN", "SE", "DF", "GO", "MT", "MS", "ES"})


def credito_presumido_pct(uf):
    """% de crédito presumido de IBS (art. 447) para a UF de origem; None se a UF é AM ou não identificada."""
    uf = str(uf or "").upper()
    if uf in UFS_CREDITO_PRESUMIDO_7_5:
        return 7.5
    if uf in UFS_CREDITO_PRESUMIDO_13_5:
        return 13.5
    return None


@dataclass
class Premissas:
    periodo: str = PLENO                  # só rótulo: as alíquotas efetivas estão em aliquota_total/aliquota_ibs
    aliquota_total: float = 26.5          # % de IBS + CBS sobre o preço (por fora)
    credito_simples_pct: float = 6.0      # % do valor da nota que o Simples gera de crédito
    credito_mei_pct: float = 0.0          # % do valor da nota que o MEI gera de crédito
    aliquota_ibs: float = 17.7            # parte do IBS dentro da alíquota total (CBS = total - IBS)
    manaus_cbs_zero: bool = True          # compra de fornecedor de Manaus (comprador na ZFM): CBS zerada, só crédito de IBS
    zfm_fora_do_am: bool = False   # fornecedor de fora do AM vendendo à ZFM (arts. 445-447): IBS/CBS zero; presumido só de 2029
    risco_perda: dict = field(default_factory=lambda: {
        "Verde": 0.0, "Amarelo": 5.0, "Sem dados": 10.0, "Vermelho": 100.0})  # % do crédito perdido
    custo_correcao: dict = field(default_factory=dict)  # {fornecedor: R$}
    # Só para os cenários de sensibilidade (a tela não expõe): ver cenarios_de_sensibilidade
    sem_credito: bool = False             # o comprador não consegue aproveitar nenhum crédito
    credito_zero_fora_am: bool = False    # hipótese ZFM: regular de fora do AM destaca IBS/CBS zero


def _sem_acento(txt):
    return unicodedata.normalize("NFKD", str(txt or "")).encode("ascii", "ignore").decode().lower()


def classificar_regime(texto):
    """Regime tributário (texto do cadastro ou da Receita) -> Regular, Simples, MEI, Pessoa física."""
    t = _sem_acento(texto)
    if not t.strip():
        return DESCONHECIDO
    if "pessoa fisica" in t:
        return PESSOA_FISICA
    if "simples" in t and "nao optante" not in t:
        # "Simples híbrido" ou "Simples ... regime regular do IBS/CBS": checar antes do "regular" abaixo
        if "hibrid" in t or "regime regular" in t:
            return SIMPLES_HIBRIDO
        if "puro" in t:
            return SIMPLES_PURO
    if "nao optante" in t or "lucro" in t or "regular" in t:
        return REGULAR
    if t.startswith("mei") or " mei" in t:
        return MEI
    if "simples" in t:
        return SIMPLES
    return DESCONHECIDO


def regime_da_ficha(ficha):
    """Regime da ficha do fornecedor. O que o cadastro informa (puro/híbrido) vem primeiro; só se ele traz
    "Simples" sem dizer qual, vale a sugestão da API (ficha[CHAVE_SUGESTAO_API]), se houver."""
    ficha = ficha or {}
    regime = classificar_regime(ficha.get("Regime", ""))
    if regime == SIMPLES:
        sugestao = ficha.get(CHAVE_SUGESTAO_API)
        if sugestao == "hibrido":
            return SIMPLES_HIBRIDO_API
        if sugestao == "puro":
            return SIMPLES_PURO_API
    return regime


def credito_da_nota(nota, regime, p: Premissas, na_zfm=False):
    """(IBS/CBS destacado na nota, crédito aproveitável antes do risco). Regime desconhecido = regular.

    `na_zfm`: fornecedor estabelecido em Manaus vendendo a comprador na ZFM. Pelo art. 451 da LC 214/2025
    a CBS tem alíquota zero nessa venda de bem de origem nacional e o IBS segue a regra geral: o destacado
    (e o crédito) é só o do IBS (`p.aliquota_ibs`). Leitura do texto da lei, a validar com o tributário.

    Simples híbrido destaca o IBS/CBS na nota e gera crédito cheio, como o regular; o Simples puro
    (ou sem informação de puro/híbrido) só gera o percentual recolhido no DAS."""
    if regime in (REGULAR, DESCONHECIDO) + SIMPLES_HIBRIDOS:
        aliquota = min(p.aliquota_ibs, p.aliquota_total) if (na_zfm and p.manaus_cbs_zero) else p.aliquota_total
        destacado = nota * aliquota / (100 + aliquota)
        return destacado, destacado
    if regime in SIMPLES_VIA_DAS:
        return 0.0, nota * p.credito_simples_pct / 100
    if regime == MEI:
        return 0.0, nota * p.credito_mei_pct / 100
    return 0.0, 0.0


def parte_do_ibs(regime, p: Premissas, na_zfm=False):
    """Fração do crédito que é de IBS (o resto é CBS). Fornecedor de Manaus com CBS zero: tudo IBS. Nos demais, a
    divisão acompanha a alíquota (IBS dentro do total). No Simples puro o crédito sai do DAS, e a mesma divisão é
    só uma aproximação."""
    if na_zfm and p.manaus_cbs_zero and regime in (REGULAR, DESCONHECIDO) + SIMPLES_HIBRIDOS:
        return 1.0
    if p.aliquota_total <= 0:
        return 0.0
    return min(p.aliquota_ibs, p.aliquota_total) / p.aliquota_total


def regra_zfm(ficha, regime, p: Premissas):
    """Regra de crédito pela origem do fornecedor, com o comprador na ZFM: ('manaus', None), ('fora', pct) ou ('', None).

    'manaus': fornecedor de Manaus (art. 451, CBS zero; vale para regular, desconhecido e Simples híbrido).
    'fora': fornecedor de outra UF, com crédito presumido de IBS (art. 447) de `pct`% do valor da operação (só no
    regime pleno, pois o art. 447 produz efeitos a partir de 2029); 'fora_zero': a mesma venda na transição 2027-2028,
    com IBS/CBS zerados (art. 445) e nenhum crédito."""
    if ficha.get("Manaus") and p.manaus_cbs_zero and regime in (REGULAR, DESCONHECIDO) + SIMPLES_HIBRIDOS:
        return "manaus", None
    uf = str(ficha.get("UF") or "")
    if p.zfm_fora_do_am and uf and uf != "AM" and credito_presumido_pct(uf) is not None:
        if p.periodo == TRANSICAO:
            return "fora_zero", None
        return "fora", credito_presumido_pct(uf)
    return "", None


def rotulo_origem(ficha, regime, p: Premissas):
    """Texto curto da origem e da regra de crédito: 'SP · crédito presumido 7,5%', 'AM · Manaus (CBS zero)'."""
    uf = str(ficha.get("UF") or "") or "UF não identificada"
    regra, pct = regra_zfm(ficha, regime, p)
    if regra == "manaus":
        return f"{uf} · Manaus (CBS zero)"
    if regra == "fora":
        return f"{uf} · fora da ZFM, crédito presumido de IBS {str(pct).replace('.', ',')}%"
    if regra == "fora_zero":
        return f"{uf} · fora da ZFM, IBS/CBS zero e sem crédito (presumido só a partir de 2029)"
    return uf


def calcular_linhas(cotacoes, fichas, p: Premissas):
    """Uma linha por cotação (item x fornecedor) com nota, crédito, perda esperada e custo real.

    `cotacoes`: colunas Item, Código, Descrição, Qtd, Valor Cotado (R$), Fornecedor Cotado.
    `fichas`: {fornecedor: ficha} de fornecedores_situacao.montar_fichas ({} se indisponível).
    """
    linhas = []
    for _, row in cotacoes.iterrows():
        forn = str(row["Fornecedor Cotado"])
        ficha = fichas.get(forn, {})
        regime = regime_da_ficha(ficha)
        semaforo = ficha.get("Semáforo", "Sem dados")
        nota = float(row["Valor Cotado (R$)"]) * float(row["Qtd"])
        destacado, credito = credito_da_nota(nota, regime, p, na_zfm=bool(ficha.get("Manaus")))
        uf = str(ficha.get("UF") or "")
        regra, pct_presumido = regra_zfm(ficha, regime, p)
        if p.credito_zero_fora_am and uf and uf != "AM" and regime in (REGULAR, DESCONHECIDO) + SIMPLES_HIBRIDOS:
            destacado, credito, regra = 0.0, 0.0, ""
        elif regra == "fora":
            destacado, credito = 0.0, nota * pct_presumido / 100      # alíquota zero na venda; só o crédito presumido
        elif regra == "fora_zero":
            destacado, credito = 0.0, 0.0                             # transição: IBS/CBS zero e sem crédito presumido
        if p.sem_credito:
            credito = 0.0
        risco = p.risco_perda.get(semaforo, p.risco_perda.get("Sem dados", 0.0))
        perda = credito * risco / 100
        parte_ibs = 1.0 if regra == "fora" else parte_do_ibs(regime, p, na_zfm=bool(ficha.get("Manaus")))
        linhas.append({
            "Item": row["Item"], "Código": row["Código"], "Descrição": row["Descrição"],
            "Qtd": float(row["Qtd"]), "Fornecedor": forn, "Regime": regime, "Semáforo": semaforo,
            "UF": uf, "Origem": rotulo_origem(ficha, regime, p), "Regra ZFM": regra,
            "Valor unitário (R$)": float(row["Valor Cotado (R$)"]),
            "Nota (R$)": nota, "IBS/CBS destacado (R$)": destacado,
            "IBS destacado (R$)": destacado * parte_ibs, "CBS destacado (R$)": destacado * (1 - parte_ibs),
            "Crédito aproveitável (R$)": credito, "Perda esperada (R$)": perda,
            "Crédito IBS (R$)": credito * parte_ibs, "Crédito CBS (R$)": credito * (1 - parte_ibs),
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
        "IBS destacado (R$)": ("IBS destacado (R$)", "sum"), "CBS destacado (R$)": ("CBS destacado (R$)", "sum"),
        "Crédito aproveitável (R$)": ("Crédito aproveitável (R$)", "sum"),
        "Crédito IBS (R$)": ("Crédito IBS (R$)", "sum"), "Crédito CBS (R$)": ("Crédito CBS (R$)", "sum"),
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


def _cenario(nome, descricao, cotacoes, fichas, p):
    linhas = calcular_linhas(cotacoes, fichas, p)
    resumo = resumo_por_fornecedor(linhas, p)
    escolhas = escolha_por_item(linhas)
    _, por_custo = cenarios(escolhas, p)
    _, pelo_custo, _ = ranking_fornecedores(resumo)
    custo = resumo.set_index("Fornecedor")["Custo real (R$)"]
    return {
        "nome": nome, "descricao": descricao,
        "nota_rs": float(por_custo["Nota (R$)"]), "custo_real_rs": float(por_custo["Custo real (R$)"]),
        "itens_por_fornecedor": {k: int(v) for k, v in escolhas["Menor custo real"].value_counts().items()},
        "itens_que_mudam_vs_menor_valor": int(escolhas["Muda o fornecedor"].sum()),
        "ranking_cobertura_completa": [{"fornecedor": f, "custo_real_rs": float(custo[f])} for f in pelo_custo],
        "_vencedores": dict(zip(escolhas["Código"].astype(str), escolhas["Menor custo real"])),
    }


def cenarios_de_sensibilidade(cotacoes, fichas, p: Premissas):
    """O pedido fechado pelo menor custo real sob premissas alternativas (favoráveis e desfavoráveis).

    O primeiro é sempre a base (premissas da tela). Cada cenário traz o custo real do pedido, quantos
    itens cada fornecedor leva, o ranking de quem cotou tudo e `itens_que_mudam_vs_base`
    (itens cujo vencedor é outro que não o da base). O cenário da ZFM só entra se algum fornecedor for de
    fora do AM; é hipótese a validar com o tributário, não regra confirmada.
    """
    fichas = fichas or {}
    risco = dict(p.risco_perda)
    ufs_fora = any(f.get("UF") and f["UF"] != "AM" for f in fichas.values())
    ha_manaus = any(f.get("Manaus") for f in fichas.values())
    definicoes = [
        ("Base", "Premissas da tela", replace(p, risco_perda=risco)),
        ("Sem risco fiscal", "Favorável: todos os fornecedores mantêm o crédito (nenhuma perda esperada)",
         replace(p, risco_perda={k: 0.0 for k in risco})),
        *(([("Manaus sem CBS zero", "Favorável: a CBS não é zerada nas compras de fornecedores de Manaus (por exemplo, "
            "bem importado), então o crédito volta a ser o cheio (IBS + CBS)", replace(p, risco_perda=risco, manaus_cbs_zero=False))]
           if p.manaus_cbs_zero else
           [("Manaus com CBS zero", "Desfavorável: CBS com alíquota zero nas compras de fornecedores de Manaus "
             "(art. 451 da LC 214/2025), então o crédito é só o do IBS", replace(p, risco_perda=risco, manaus_cbs_zero=True))])
          if ha_manaus else []),
        ("Risco fiscal maior", "Desfavorável: chance de perder o crédito sobe para 25% (amarelo) e 50% (não avaliado)",
         replace(p, risco_perda={**risco, "Amarelo": max(risco.get("Amarelo", 0.0), 25.0),
                                 "Sem dados": max(risco.get("Sem dados", 0.0), 50.0)})),
        ("Crédito não aproveitado", "Desfavorável: o comprador não vende, então o crédito pode não virar redução de "
                                    "custo (sem ressarcimento ou compensação); custo real = valor da nota",
         replace(p, risco_perda=risco, sem_credito=True)),
    ]
    if ufs_fora and not (p.zfm_fora_do_am and p.periodo == TRANSICAO):      # na transição a base já é "sem crédito"
        definicoes.append((
            "ZFM: de fora do AM sem crédito", "Desfavorável: fornecedor de fora do AM vende à ZFM com IBS/CBS zero "
            "(art. 445) e o crédito presumido do art. 447 não é aproveitado, então não gera crédito",
            replace(p, risco_perda=risco, credito_zero_fora_am=True, zfm_fora_do_am=False)))
    resultado = [_cenario(n, d, cotacoes, fichas, q) for n, d, q in definicoes]
    base = resultado[0]["_vencedores"]
    for c in resultado:
        c["itens_que_mudam_vs_base"] = sum(1 for k, v in c["_vencedores"].items() if base.get(k) != v)
        del c["_vencedores"]
    return resultado


def premissas_do_estado(estado, fornecedores=()):
    """Premissas a partir dos widgets da tela (st.session_state); sem widget, valem os padrões.

    As chaves são as de ui_custo_real. Lido no começo da execução, antes de a seção ser
    desenhada, para que a escolha do melhor fornecedor use as premissas já editadas.
    """
    p = Premissas()
    p.periodo = estado.get("cr_periodo", TRANSICAO)
    if p.periodo == TRANSICAO:
        p.aliquota_total, p.aliquota_ibs = aliquotas_da_transicao(estado.get("cr_cbs_ref", CBS_REFERENCIA_2027))
    else:
        p.periodo = PLENO
        p.aliquota_total = float(estado.get("cr_aliq", p.aliquota_total))
        p.aliquota_ibs = float(estado.get("cr_ibs", p.aliquota_ibs))
    p.credito_simples_pct = float(estado.get("cr_simples", p.credito_simples_pct))
    p.credito_mei_pct = float(estado.get("cr_mei", p.credito_mei_pct))
    p.manaus_cbs_zero = bool(estado.get("cr_manaus", p.manaus_cbs_zero))
    p.zfm_fora_do_am = bool(estado.get("cr_zfm_fora", True))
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
