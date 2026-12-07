"""Análise por IA (API da Anthropic) do custo real da cotação (sem Streamlit).

Quem calcula é o Python (custo_real.py). A IA recebe os números já calculados e ajuda a
LER o resultado: explica por que o ranking muda, aponta premissas que não combinam com a
realidade de um comprador na Zona Franca de Manaus e monta o checklist de validação.
Ela não recalcula totais nem define o fornecedor do pedido.

Privacidade: só vai para a API o que está em `montar_payload` (nome do fornecedor, UF,
regime, semáforo e valores). Nunca CNPJ, contato, e-mail nem telefone. A chamada só acontece
quando o usuário clica no botão.
"""
import json
from datetime import date

MODELO_PADRAO = "claude-opus-5-5"
MAX_ITENS_ENVIADOS = 40          # itens com mais economia; o resto vai só como contagem
BETA_FALLBACK = "server-side-fallback-2026-07-01"

CONTEXTO_COMPRADOR = {
    "Sede do comprador": "Manaus/AM (Zona Franca de Manaus)",
    "Inscrição na Suframa": "sim, habilitado",
    "O que compra": "bens (materiais) e serviços",
    "Vendas": "não vende; no máximo emite NF de remessa",
}

SYSTEM_PROMPT = """Você é um analista tributário e de suprimentos, especialista em reforma tributária (IBS, CBS e \
Imposto Seletivo, LC 214/2025, EC 132/2023) e nos benefícios da Zona Franca de Manaus (ZFM). Você apoia a área de \
compras de uma empresa sediada em Manaus, habilitada na Suframa, que COMPRA bens e serviços e não vende (no máximo \
emite NF de remessa). Responda sempre em português do Brasil.

O que você recebe: o resultado, já calculado pelo sistema, da comparação de fornecedores pelo CUSTO REAL \
(custo real = valor da nota − crédito aproveitável de IBS/CBS + perda esperada de crédito + custo de correção), \
com as premissas usadas, o regime e o semáforo fiscal de cada fornecedor, a UF de origem e o fornecedor escolhido \
em cada item.

Regras:
1. Use SOMENTE os números recebidos. Não recalcule totais, não invente valores, alíquotas ou percentuais. Se faltar \
um dado, diga que falta. Pode comparar e dar ordens de grandeza com os números recebidos.
2. As premissas do sistema são de simulação. A premissa padrão trata o fornecedor do regime regular como gerador de \
crédito de 26,5% por fora, o que NÃO considera a ZFM. Avalie se isso faz sentido para cada fornecedor, olhando a UF \
de origem e o regime.
3. Sobre a ZFM, o que as fontes consultadas indicam e que o tributário da empresa AINDA NÃO CONFIRMOU: \
(a) a remessa interestadual de bens materiais industrializados no país para comprador habilitado na ZFM teria \
alíquota zero de IBS/CBS (com exceções), o que faria o crédito destacado ser zero para fornecedor de fora do AM; \
(b) existe crédito presumido de IBS para a ZFM (percentuais e numeração dos artigos variam entre as fontes e dependem \
do produto e da cadeia); (c) serviços, importação e compra dentro do AM seguem regras diferentes. Trate (a), (b) e \
(c) como HIPÓTESES A VALIDAR, nunca como certeza, e não cite número de artigo como fato, a não ser o art. 47 da \
LC 214/2025 (crédito condicionado à extinção do débito na operação anterior).
4. Simples Nacional: o crédito fica limitado ao que o DAS recolheu; seja cauteloso.
5. Não dê parecer jurídico. Termine indicando o que o time tributário precisa validar.
6. Se o fornecedor escolhido pelo sistema mudar de acordo com uma premissa que você considera duvidosa, diga qual \
premissa e em que sentido (quem ganha ou perde se ela mudar).
7. Seja objetivo: no máximo cerca de 600 palavras, sem repetir a tabela inteira que já foi enviada.

Formato da resposta (markdown):
## Resumo executivo
(3 a 5 linhas: quem vence pelo custo real, a diferença para o menor valor da nota, e o grau de confiança)
## Comparativo
(tabela curta com os fornecedores: UF, regime, semáforo, nota, crédito, custo real e uma observação)
## Premissas que merecem atenção
(lista curta; foco em ZFM, UF de origem, regime e semáforo)
## Checklist antes de fechar o pedido
(itens verificáveis: habilitação Suframa do comprador, destino da mercadoria, bem x serviço, frete CIF/FOB, \
regularidade do fornecedor, o que o tributário deve confirmar)
## Perguntas em aberto
(só o que realmente mudaria a decisão)"""


def montar_payload(resumo, escolhas, por_valor, por_custo, p, fichas, contexto=None):
    """Dicionário com os números já calculados (só tipos simples) que vão para a IA."""
    fichas = fichas or {}
    fornecedores = []
    for _, r in resumo.iterrows():
        ficha = fichas.get(r["Fornecedor"], {})
        fornecedores.append({
            "fornecedor": r["Fornecedor"],
            "uf_origem": ficha.get("UF") or "não identificada",
            "regime": r["Regime"],
            "regime_no_cadastro": ficha.get("Regime") or "não informado",
            "semaforo": r["Semáforo"],
            "motivo_semaforo": ficha.get("Motivo") or "",
            "itens_cotados": int(r["Itens cotados"]),
            "nota_rs": round(float(r["Nota (R$)"]), 2),
            "ibs_cbs_destacado_rs": round(float(r["IBS/CBS destacado (R$)"]), 2),
            "credito_aproveitavel_rs": round(float(r["Crédito aproveitável (R$)"]), 2),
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
            "aliquota_ibs_cbs_pct": p.aliquota_total,
            "credito_simples_pct_da_nota": p.credito_simples_pct,
            "credito_mei_pct_da_nota": p.credito_mei_pct,
            "chance_perda_credito_por_semaforo_pct": dict(p.risco_perda),
            "custo_correcao_por_fornecedor_rs": {k: v for k, v in p.custo_correcao.items() if v},
        },
        "fornecedores": fornecedores,
        "itens_totais": int(len(escolhas)),
        "itens_em_que_o_fornecedor_muda": int(len(muda)),
        "itens_que_mais_mudam": itens,
        "cenario_menor_valor": {k: _arred(v) for k, v in por_valor.items()},
        "cenario_menor_custo_real": {k: _arred(v) for k, v in por_custo.items()},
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


