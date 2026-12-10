"""Análise por IA (API da Anthropic) do custo real da cotação (sem Streamlit).

Quem calcula é o Python (custo_real.py). A IA recebe os números já calculados e ajuda a
LER o resultado: explica por que o ranking muda, aponta premissas que não combinam com a
realidade de um comprador na Zona Franca de Manaus e monta o checklist de validação.
Ela não recalcula totais nem define o fornecedor do pedido.

Privacidade: só vai para a API o que está em `montar_payload` (nome do fornecedor, UF,
regime, semáforo e valores). Nunca CNPJ, contato, e-mail nem telefone. A chamada é automática
ao carregar uma cotação nova (ver ui_ia.py); mudar premissas depois só pede nova análise por botão.
"""
import json
from datetime import date

import pandas as pd

import custo_real

MODELO_PADRAO = "claude-opus-5-5"
MAX_ITENS_ENVIADOS = 40          # itens com mais economia; o resto vai só como contagem
BETA_FALLBACK = "server-side-fallback-2026-07-01"

CONTEXTO_COMPRADOR = {
    "Sede do comprador": "Manaus/AM, bairro Betânia (Zona Franca de Manaus)",
    "Inscrição na Suframa": "sim, a empresa tem inscrição na Suframa",
    "Inscrições": "estadual (AM) e municipal (Manaus); o serviço tomado em Manaus segue o ISS do município",
    "O que compra": "bens (materiais) e serviços",
    "Vendas": "não vende; no máximo emite NF de remessa",
}
# Os números das inscrições e o CNPJ da empresa NÃO vão para a API: a análise não precisa deles.

SYSTEM_PROMPT = """Você é um analista tributário e de suprimentos, especialista em reforma tributária (IBS, CBS e \
Imposto Seletivo, LC 214/2025, EC 132/2023) e nos benefícios da Zona Franca de Manaus (ZFM). Você apoia a área de \
compras de uma empresa sediada em Manaus (AM), com inscrição na Suframa e inscrições estadual e municipal em Manaus, que COMPRA bens e serviços e não vende (no máximo \
emite NF de remessa). Responda sempre em português do Brasil.

O que você recebe: o resultado, já calculado pelo sistema, da comparação de fornecedores pelo CUSTO REAL \
(custo real = valor da nota − crédito aproveitável de IBS/CBS + perda esperada de crédito + custo de correção), \
com as premissas usadas, o regime e o semáforo fiscal de cada fornecedor, a UF de origem e o fornecedor escolhido \
em cada item.

Regras:
1. Use SOMENTE os números recebidos. Não recalcule totais, não invente valores, alíquotas ou percentuais. Se faltar \
um dado, diga que falta. Pode comparar e dar ordens de grandeza com os números recebidos.
2. As premissas do sistema são de simulação. A premissa padrão trata o fornecedor do regime regular como gerador de \
crédito à alíquota informada em "aliquota_ibs_cbs_pct" por fora (o "periodo_da_simulacao" diz se é a transição 2027–2028, com \
IBS 0,1% e CBS de referência menos 0,1 ponto percentual, ou o regime pleno de 26,5%). Para fornecedor de Manaus ("em_manaus": true, comprador também na ZFM) o sistema aplica, se \
"cbs_zero_fornecedor_manaus" for true, a leitura do art. 451 da LC 214/2025: CBS com alíquota zero e crédito só de IBS \
(no regime pleno cerca de 15% da nota; na transição quase nada, pois o IBS é só 0,1%). Avalie se isso faz sentido para cada fornecedor, olhando a UF de origem, se é de Manaus e o regime.
3. Sobre a ZFM, o que as fontes consultadas indicam e que o tributário da empresa AINDA NÃO CONFIRMOU: \
(a) a remessa de bem material industrializado nacional por fornecedor de fora da ZFM para comprador habilitado na ZFM tem \
alíquota zero de IBS/CBS (art. 445 da LC 214/2025), com exceções; \
(b) o comprador do regime regular habilitado tem crédito presumido de IBS (art. 447): 7,5% do valor para Sul e Sudeste (exceto ES) e \
13,5% para Norte, Nordeste, Centro-Oeste e ES, mas os arts. 446 e 447 só produzem efeitos a partir de 01/01/2029 (art. 544, IV); \
o sistema aplica o presumido no regime pleno ("regra_zfm" começando com "fora_do_am_credito_presumido") e, na transição 2027–2028, \
trata a venda de fora do AM como IBS/CBS zero e sem crédito ("fora_do_am_aliquota_zero_sem_credito"), se \
"credito_presumido_fornecedor_de_fora_do_am" for true; (c) serviços e importação seguem regras diferentes; (d) bem importado vendido dentro da ZFM não tem a CBS zerada. \
Trate (a) a (d) e a leitura do art. 451 usada para fornecedor de Manaus como HIPÓTESES A VALIDAR pelo tributário, \
nunca como certeza, e não cite número de artigo como fato, a não ser o art. 47 da LC 214/2025 (crédito condicionado à \
extinção do débito na operação anterior) e, ao explicar o crédito de fornecedor de Manaus, o art. 451.
4. Simples Nacional: SEMPRE diga se o fornecedor é Simples puro (IBS/CBS dentro do DAS, crédito limitado ao que o DAS \
recolheu; seja cauteloso) ou Simples híbrido (optou pelo regime regular do IBS/CBS, destaca na nota e gera crédito \
cheio como o regular). Se o regime vier como "Simples puro (sugerido pela API)" ou "Simples híbrido (sugerido pela \
API)", é uma sugestão da consulta à Receita, não o que o fornecedor informou: diga isso. Se vier como "Simples \
(puro/híbrido não informado)", diga isso e que o sistema calculou como puro; peça para confirmar qual é, pois um \
híbrido geraria bem mais crédito.
5. Não dê parecer jurídico. Termine indicando o que o time tributário precisa validar.
6. Os "cenarios_de_sensibilidade" já foram calculados pelo sistema (o primeiro é a base). Eles mostram o pedido \
fechado pelo menor custo real sob premissas favoráveis e desfavoráveis. A tela já exibe a tabela deles ao comprador: \
NÃO repita a tabela, interprete-a. Diga em quantos cenários cada fornecedor continua vencendo, quais cenários \
invertem o resultado e por quê.
7. O foco é a NOVA TRIBUTAÇÃO (IBS e CBS): o comprador quer saber (a) qual é a melhor compra, (b) qual é o melhor cenário para comprar e (c) o que dá mais crédito. Responda a essas três perguntas de forma direta, no começo, com nomes de fornecedores e números recebidos. Pode recomendar a proposta que se sustenta em mais cenários e dizer em que condição a recomendação muda, mas a decisão de compra é sempre do comprador; deixe isso claro numa frase.
8. Use "historico_de_precos" (preço cotado contra o histórico de compras) para apontar o que é favorável (abaixo da \
média) e prejudicial (acima do último preço pago ou da média). Se não houver histórico, diga que falta.
9. Seja objetivo: no máximo cerca de 800 palavras, frases curtas, sem jargão desnecessário. O leitor é um comprador, \
não um tributarista.

Formato da resposta (markdown, exatamente estes títulos):
## Melhor compra
(comece com UM destes selos: ✅ Pode seguir, ⚠️ Seguir com ressalvas ou 🛑 Revisar antes de fechar; depois: qual proposta ou combinação de fornecedores comprar pelo custo real, quanto isso custa de fato (custo real) contra a nota, a diferença para o menor valor da nota, em quantos cenários isso se mantém e o grau de confiança)
## Quem gera mais crédito
(ranking de crédito aproveitável por fornecedor, SEMPRE com IBS e CBS separados (credito_ibs_rs e credito_cbs_rs), em R$ e em % da nota, e por quê: regime, UF de origem, semáforo; diga quem gera menos crédito e o que isso custa)
## Melhor cenário para comprar
(qual cenário recebido é mais favorável, qual é o mais prejudicial e o mais plausível de se discutir, e o que o comprador pode fazer para ficar no cenário favorável: priorizar fornecedor regular do AM, exigir nota com destaque de IBS/CBS, confirmar regularidade, etc.)
## Cenários
(uma linha por cenário, na ordem recebida: o que muda, quem vence, se é favorável ou prejudicial à proposta vencedora)
## Por fornecedor
(para cada fornecedor, em ordem de importância: **Nome** e dois marcadores curtos, "✅ Favorável:" e "⚠️ Desfavorável:", com UF, regime, semáforo, crédito, preço contra o histórico e o que mais pesar)
## Preço contra o histórico
(2 a 4 linhas)
## Antes de fechar o pedido
(checklist verificável: vigência e regularidade da inscrição Suframa do comprador (a empresa já tem inscrição; confirme só se está vigente e se o item tem benefício), destino da mercadoria, bem x serviço, frete CIF/FOB, regularidade do fornecedor, o que o tributário deve confirmar)
## Perguntas em aberto
(só o que realmente mudaria a decisão)"""


def regra_zfm_texto(ficha, regime, p):
    """Regra de crédito pela origem, para a IA: 'manaus_cbs_zero', 'fora_do_am_credito_presumido_7,5%' ou ''."""
    regra, pct = custo_real.regra_zfm(ficha, regime, p)
    if regra == "manaus":
        return "manaus_cbs_zero"
    if regra == "fora":
        return f"fora_do_am_credito_presumido_{str(pct).replace('.', ',')}%"
    if regra == "fora_zero":
        return "fora_do_am_aliquota_zero_sem_credito"
    return ""


def resumo_historico(df_final):
    """Preço cotado contra o histórico de compras (só números agregados), a partir do df_final do Mapa."""
    vazio = {"itens_com_historico": 0, "itens_sem_historico": 0}
    if df_final is None or len(df_final) == 0 or "Var. vs Médio (%)" not in df_final.columns:
        return vazio
    df = df_final.copy()
    df["_med"] = pd.to_numeric(df["Var. vs Médio (%)"], errors="coerce")
    df["_ult"] = pd.to_numeric(df["Var. vs Último (%)"], errors="coerce") if "Var. vs Último (%)" in df.columns else float("nan")
    com = df[df["_med"].notna()]
    out = {"itens_com_historico": int(len(com)), "itens_sem_historico": int(len(df) - len(com))}
    if com.empty:
        return out
    ult = com["_ult"].dropna()
    out.update({
        "acima_da_media_historica_5pct_ou_mais": int((com["_med"] >= 5).sum()),
        "dentro_de_5pct_da_media": int(((com["_med"] > -5) & (com["_med"] < 5)).sum()),
        "abaixo_da_media_historica_5pct_ou_mais": int((com["_med"] <= -5).sum()),
        "acima_do_ultimo_preco_pago": int((ult > 0).sum()),
        "abaixo_do_ultimo_preco_pago": int((ult < 0).sum()),
        "variacao_media_vs_media_historica_pct": round(float(com["_med"].mean()), 1),
    })

    def itens(sub):
        return [{"item": str(r["Item"]), "descricao": str(r["Descrição"])[:60], "fornecedor": str(r["Fornecedor Cotado"]),
                 "var_vs_media_pct": round(float(r["_med"]), 1)} for _, r in sub.iterrows()]
    out["maiores_altas_vs_media"] = itens(com.sort_values("_med", ascending=False).head(5).query("_med > 0"))
    out["maiores_quedas_vs_media"] = itens(com.sort_values("_med").head(3).query("_med < 0"))
    return out


def montar_payload(resumo, escolhas, por_valor, por_custo, p, fichas, contexto=None,
                   cenarios=None, historico=None):
    """Dicionário com os números já calculados (só tipos simples) que vão para a IA."""
    fichas = fichas or {}
    fornecedores = []
    for _, r in resumo.iterrows():
        ficha = fichas.get(r["Fornecedor"], {})
        fornecedores.append({
            "fornecedor": r["Fornecedor"],
            "uf_origem": ficha.get("UF") or "não identificada",
            "em_manaus": bool(ficha.get("Manaus")),
            "regra_zfm": regra_zfm_texto(ficha, r["Regime"], p),
            "regime": r["Regime"],
            "regime_no_cadastro": ficha.get("Regime") or "não informado",
            "semaforo": r["Semáforo"],
            "motivo_semaforo": ficha.get("Motivo") or "",
            "itens_cotados": int(r["Itens cotados"]),
            "nota_rs": round(float(r["Nota (R$)"]), 2),
            "ibs_cbs_destacado_rs": round(float(r["IBS/CBS destacado (R$)"]), 2),
            "credito_aproveitavel_rs": round(float(r["Crédito aproveitável (R$)"]), 2),
            "credito_ibs_rs": round(float(r["Crédito IBS (R$)"]), 2),
            "credito_cbs_rs": round(float(r["Crédito CBS (R$)"]), 2),
            "credito_pct_da_nota": round(float(r["Crédito aproveitável (R$)"]) / float(r["Nota (R$)"]) * 100, 1)
                                   if float(r["Nota (R$)"]) else 0.0,
            "perda_esperada_rs": round(float(r["Perda esperada (R$)"]), 2),
            "custo_correcao_rs": round(float(r["Custo de correção (R$)"]), 2),
            "custo_real_rs": round(float(r["Custo real (R$)"]), 2),
        })
    muda = escolhas[escolhas["Muda o fornecedor"]].sort_values("Economia (R$)", ascending=False)
    itens = [{
        "item": str(l["Item"]), "descricao": str(l["Descrição"])[:80],
        "menor_valor": l["Menor valor"], "menor_custo_real": l["Menor custo real"],
        "economia_rs": round(float(l["Economia (R$)"]), 2),
    } for _, l in muda.head(MAX_ITENS_ENVIADOS).iterrows()]
    return {
        "data": date.today().isoformat(),
        "comprador": dict(contexto or CONTEXTO_COMPRADOR),
        "premissas": {
            "periodo_da_simulacao": p.periodo,
            "aliquota_ibs_cbs_pct": p.aliquota_total,
            "credito_simples_puro_pct_da_nota": p.credito_simples_pct,
            "credito_mei_pct_da_nota": p.credito_mei_pct,
            "aliquota_ibs_pct_dentro_do_total": p.aliquota_ibs,
            "cbs_zero_fornecedor_manaus": p.manaus_cbs_zero,
            "credito_presumido_fornecedor_de_fora_do_am": p.zfm_fora_do_am,
            "chance_perda_credito_por_semaforo_pct": dict(p.risco_perda),
            "custo_correcao_por_fornecedor_rs": {k: v for k, v in p.custo_correcao.items() if v},
        },
        "fornecedores": fornecedores,
        "itens_totais": int(len(escolhas)),
        "itens_em_que_o_fornecedor_muda": int(len(muda)),
        "itens_que_mais_mudam": itens,
        "cenario_menor_valor": {k: _arred(v) for k, v in por_valor.items()},
        "cenario_menor_custo_real": {k: _arred(v) for k, v in por_custo.items()},
        "cenarios_de_sensibilidade": [
            {k: (_arred(v) if not isinstance(v, (list, dict)) else v) for k, v in c.items()}
            for c in (cenarios or [])],
        "historico_de_precos": historico or {},
    }


def _arred(v):
    return round(float(v), 2) if isinstance(v, float) else v


def montar_mensagem(payload, observacoes=""):
    """Texto do usuário: os dados em JSON e, se houver, o que a pessoa quer saber a mais."""
    partes =["Dados da cotação (calculados pelo sistema):", "```json",
              json.dumps(payload, ensure_ascii=False, indent=1), "```"]
    if observacoes and observacoes.strip():
        partes += ["", "Contexto informado pela área de compras:", observacoes.strip()]
    partes += ["", "Faça a análise no formato combinado."]
    return "\n".join(partes)


def configuracao(secrets):
    """(chave, modelo) a partir dos secrets do Streamlit; chave vazia se não configurada.

    Aceita ANTHROPIC_API_KEY na raiz ou dentro de [anthropic] (api_key / model).
    """
    def pegar(chave, secao_chave=None):
        try:
            if chave in secrets:
                return str(secrets[chave]).strip()
            if "anthropic" in secrets and secao_chave and secao_chave in secrets["anthropic"]:
                return str(secrets["anthropic"][secao_chave]).strip()
        except Exception:
            pass
        return ""
    return pegar("ANTHROPIC_API_KEY", "api_key"), (pegar("ANTHROPIC_MODEL", "model") or MODELO_PADRAO)


class ErroIA(Exception):
    """Falha ao consultar a IA, com mensagem pronta para mostrar ao usuário."""


def analisar(payload, observacoes, chave, modelo=MODELO_PADRAO, cliente=None):
    """Chama a API e devolve {'texto', 'modelo', 'tokens_entrada', 'tokens_saida'}.

    `cliente` permite injetar um cliente falso nos testes.
    """
    import anthropic
    cliente = cliente or anthropic.Anthropic(api_key=chave)
    try:
        with cliente.beta.messages.stream(
            model=modelo,
            max_tokens=16000,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": montar_mensagem(payload, observacoes)}],
            thinking={"type": "adaptive"},
            output_config={"effort": "medium"},
            betas=[BETA_FALLBACK],
            fallbacks="default",
        ) as fluxo:
            resposta = fluxo.get_final_message()
    except anthropic.AuthenticationError:
        raise ErroIA("A chave da API foi recusada. Confira o valor de ANTHROPIC_API_KEY nos secrets.")
    except anthropic.PermissionDeniedError:
        raise ErroIA("A chave não tem permissão para este modelo.")
    except anthropic.NotFoundError:
        raise ErroIA(f"Modelo não encontrado: {modelo}. Ajuste ANTHROPIC_MODEL nos secrets.")
    except anthropic.RateLimitError:
        raise ErroIA("Limite de uso da API atingido. Tente novamente em alguns minutos.")
    except anthropic.APIConnectionError:
        raise ErroIA("Sem conexão com a API da Anthropic. Tente novamente.")
    except anthropic.APIStatusError as e:
        raise ErroIA(f"A API respondeu com erro {e.status_code}: {getattr(e, 'message', e)}")

    if resposta.stop_reason == "refusal":
        raise ErroIA("A IA recusou esta solicitação. Reformule o contexto informado e tente de novo.")
    texto = "\n".join(b.text for b in resposta.content if b.type == "text").strip()
    if not texto:
        raise ErroIA("A IA não devolveu texto. Tente novamente.")
    if resposta.stop_reason == "max_tokens":
        texto += "\n\n_(resposta cortada pelo limite de tamanho)_"
    return {"texto": texto, "modelo": resposta.model,
            "tokens_entrada": resposta.usage.input_tokens, "tokens_saida": resposta.usage.output_tokens}


def uf_fora_do_am(fichas):
    """Fornecedores cuja UF de origem é conhecida e diferente de AM (para o aviso da tela)."""
    return [nome for nome, f in (fichas or {}).items() if f.get("UF") and f["UF"] != "AM"]


