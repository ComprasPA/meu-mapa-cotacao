import json
from types import SimpleNamespace

import pandas as pd
import pytest

import custo_real as cr
import ia_analise as ia


def _cotacoes():
    return pd.DataFrame([
        {"Item": "1", "Código": "S1", "Descrição": "Serviço", "Qtd": 1.0, "Fornecedor Cotado": "A", "Valor Cotado (R$)": 126500.0},
        {"Item": "1", "Código": "S1", "Descrição": "Serviço", "Qtd": 1.0, "Fornecedor Cotado": "B", "Valor Cotado (R$)": 112000.0},
    ])


def _fichas():
    return {
        "A": {"Regime": "Lucro Real", "Semáforo": "Verde", "UF": "SP", "CNPJ": "11.222.333/0001-44",
              "E-mail": "a@a.com", "Contato": "(92) 99999-0000", "Motivo": "tudo certo"},
        "B": {"Regime": "Simples Nacional", "Semáforo": "Amarelo", "UF": "AM", "CNPJ": "55.666.777/0001-88",
              "E-mail": "b@b.com", "Contato": "(92) 98888-0000", "Motivo": "CND pendente"},
    }


def _calculo():
    p = cr.Premissas()
    linhas = cr.calcular_linhas(_cotacoes(), _fichas(), p)
    resumo = cr.resumo_por_fornecedor(linhas, p)
    escolhas = cr.escolha_por_item(linhas)
    por_valor, por_custo = cr.cenarios(escolhas, p)
    return p, resumo, escolhas, por_valor, por_custo


def _payload():
    p, resumo, escolhas, por_valor, por_custo = _calculo()
    return ia.montar_payload(resumo, escolhas, por_valor, por_custo, p, _fichas())


def test_payload_traz_numeros_do_calculo_e_a_uf():
    pl = _payload()
    a = next(f for f in pl["fornecedores"] if f["fornecedor"] == "A")
    assert a["uf_origem"] == "SP" and a["regime"] == cr.REGULAR
    assert a["custo_real_rs"] == pytest.approx(100000.0) and a["credito_aproveitavel_rs"] == pytest.approx(26500.0)
    assert pl["cenario_menor_custo_real"]["Custo real (R$)"] == pytest.approx(100000.0)
    assert pl["itens_em_que_o_fornecedor_muda"] == 1
    assert pl["comprador"]["Inscrição na Suframa"].startswith("sim")


def test_payload_nao_leva_dados_pessoais_nem_cnpj():
    texto = ia.montar_mensagem(_payload(), "frete CIF")
    for proibido in ("11.222.333", "55.666.777", "a@a.com", "b@b.com", "99999-0000", "98888-0000"):
        assert proibido not in texto
    assert "frete CIF" in texto and "Parente" not in texto


def test_payload_serializa_em_json():
    json.dumps(_payload(), ensure_ascii=False)


def test_payload_limita_os_itens_enviados():
    n = ia.MAX_ITENS_ENVIADOS + 10
    esc = pd.DataFrame([{
        "Item": str(i), "Descrição": "x", "Menor valor": "A", "Menor custo real": "B", "Muda o fornecedor": True,
        "Economia (R$)": float(i)} for i in range(n)])
    p, resumo, _, por_valor, por_custo = _calculo()
    pl = ia.montar_payload(resumo, esc, por_valor, por_custo, p, _fichas())
    assert len(pl["itens_que_mais_mudam"]) == ia.MAX_ITENS_ENVIADOS
    assert pl["itens_em_que_o_fornecedor_muda"] == n
    assert pl["itens_que_mais_mudam"][0]["economia_rs"] == float(n - 1)  # maiores economias primeiro


def test_configuracao_le_raiz_e_secao_e_usa_modelo_padrao():
    assert ia.configuracao({"ANTHROPIC_API_KEY": " sk-x "}) == ("sk-x", ia.MODELO_PADRAO)
    assert ia.configuracao({"ANTHROPIC_API_KEY": "k", "ANTHROPIC_MODEL": "claude-sonnet-5-5"}) == ("k", "claude-sonnet-5-5")
    assert ia.configuracao({"anthropic": {"api_key": "k2", "model": "m"}}) == ("k2", "m")
    assert ia.configuracao({}) == ("", ia.MODELO_PADRAO)


def test_configuracao_sem_arquivo_de_secrets_nao_quebra():
    class SemSecrets:
        def __contains__(self, _):
            raise FileNotFoundError("sem secrets.toml")
    assert ia.configuracao(SemSecrets()) == ("", ia.MODELO_PADRAO)


def test_uf_fora_do_am():
    assert ia.uf_fora_do_am(_fichas()) == ["A"]
    assert ia.uf_fora_do_am({}) == []
    assert ia.uf_fora_do_am({"X": {"UF": ""}}) == []


class _ClienteFalso:
    def __init__(self, resposta=None, erro=None):
        self.chamadas = []
        self._resposta, self._erro = resposta, erro
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream))

    def _stream(self, **kwargs):
        self.chamadas.append(kwargs)
        if self._erro:
            raise self._erro
        resposta = self._resposta

        class Fluxo:
            def __enter__(self_):
                return self_

            def __exit__(self_, *a):
                return False

            def get_final_message(self_):
                return resposta
        return Fluxo()


def _resposta(texto="## Resumo executivo\nA vence.", stop="end_turn"):
    return SimpleNamespace(
        content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=texto)],
        stop_reason=stop, model="claude-opus-5-5",
        usage=SimpleNamespace(input_tokens=1200, output_tokens=450))


def test_analisar_devolve_texto_e_usa_a_configuracao_esperada():
    cli = _ClienteFalso(_resposta())
    r = ia.analisar(_payload(), "obs", "chave", ia.MODELO_PADRAO, cliente=cli)
    assert r["texto"].startswith("## Resumo executivo") and r["tokens_saida"] == 450
    k = cli.chamadas[0]
    assert k["model"] == "claude-opus-5-5" and k["thinking"] == {"type": "adaptive"}
    assert k["system"] == ia.SYSTEM_PROMPT and k["messages"][0]["role"] == "user"
    assert "obs" in k["messages"][0]["content"]
    assert "temperature" not in k and "budget_tokens" not in str(k)


def test_analisar_recusa_vira_erro_amigavel():
    with pytest.raises(ia.ErroIA, match="recusou"):
        ia.analisar(_payload(), "", "k", cliente=_ClienteFalso(_resposta(stop="refusal")))


def test_analisar_sem_texto_vira_erro():
    resp = _resposta()
    resp.content = [SimpleNamespace(type="thinking", thinking="")]
    with pytest.raises(ia.ErroIA, match="não devolveu texto"):
        ia.analisar(_payload(), "", "k", cliente=_ClienteFalso(resp))


def test_analisar_avisa_quando_a_resposta_foi_cortada():
    r = ia.analisar(_payload(), "", "k", cliente=_ClienteFalso(_resposta(stop="max_tokens")))
    assert "cortada" in r["texto"]


def test_analisar_traduz_erros_da_api():
    import anthropic
    import httpx2
    req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")

    def resp(status):
        return httpx2.Response(status, request=req, json={"error": {"type": "x", "message": "m"}})

    casos = [
        (anthropic.AuthenticationError("m", response=resp(401), body=None), "chave"),
        (anthropic.RateLimitError("m", response=resp(429), body=None), "Limite"),
        (anthropic.NotFoundError("m", response=resp(404), body=None), "Modelo não encontrado"),
        (anthropic.APIConnectionError(request=req), "conexão"),
        (anthropic.InternalServerError("m", response=resp(500), body=None), "500"),
    ]
    for erro, trecho in casos:
        with pytest.raises(ia.ErroIA, match=trecho):
            ia.analisar(_payload(), "", "k", cliente=_ClienteFalso(erro=erro))


def test_prompt_nao_trata_a_zfm_como_certeza():
    assert "HIPÓTESES A VALIDAR" in ia.SYSTEM_PROMPT
    assert "não vende" in ia.SYSTEM_PROMPT and "Suframa" in ia.SYSTEM_PROMPT


# --- diagnóstico automático: cenários e histórico ---------------------------------------

def _cotacoes_tres():
    # item 1: A (regular, SP) mais barato na nota; B (regular, AM) um pouco mais caro
    return pd.DataFrame([
        {"Item": "1", "Código": "P1", "Descrição": "Notebook", "Qtd": 1.0, "Fornecedor Cotado": "A", "Valor Cotado (R$)": 1000.0},
        {"Item": "1", "Código": "P1", "Descrição": "Notebook", "Qtd": 1.0, "Fornecedor Cotado": "B", "Valor Cotado (R$)": 1050.0},
    ])


def _fichas_uf():
    return {"A": {"Regime": "Lucro Real", "Semáforo": "Verde", "UF": "SP"},
            "B": {"Regime": "Lucro Real", "Semáforo": "Verde", "UF": "AM"}}


def test_cenarios_comecam_pela_base_e_trazem_os_favoraveis_e_desfavoraveis():
    cen = cr.cenarios_de_sensibilidade(_cotacoes_tres(), _fichas_uf(), cr.Premissas())
    nomes = [c["nome"] for c in cen]
    assert nomes[0] == "Base"
    assert {"Sem risco fiscal", "Risco fiscal maior", "Crédito não aproveitado",
            "ZFM: de fora do AM sem crédito"} <= set(nomes)
    base = cen[0]
    assert base["itens_que_mudam_vs_base"] == 0 and base["ranking_cobertura_completa"][0]["fornecedor"] == "A"


def test_cenario_sem_credito_iguala_custo_real_a_nota():
    cen = {c["nome"]: c for c in cr.cenarios_de_sensibilidade(_cotacoes_tres(), _fichas_uf(), cr.Premissas())}
    assert cen["Crédito não aproveitado"]["custo_real_rs"] == pytest.approx(1000.0)


def test_cenario_zfm_zera_credito_de_fora_do_am_e_inverte_o_vencedor():
    cen = {c["nome"]: c for c in cr.cenarios_de_sensibilidade(_cotacoes_tres(), _fichas_uf(), cr.Premissas())}
    zfm = cen["ZFM: de fora do AM sem crédito"]
    # A (SP) perde o crédito: 1000 > B (AM) 1050 - crédito de 26,5% por fora (~219,96)
    assert zfm["itens_por_fornecedor"] == {"B": 1}
    assert zfm["itens_que_mudam_vs_base"] == 1


def test_cenario_zfm_so_aparece_com_fornecedor_de_fora_do_am():
    todas_am = {"A": {"Regime": "Lucro Real", "Semáforo": "Verde", "UF": "AM"},
                "B": {"Regime": "Lucro Real", "Semáforo": "Verde", "UF": "AM"}}
    nomes = [c["nome"] for c in cr.cenarios_de_sensibilidade(_cotacoes_tres(), todas_am, cr.Premissas())]
    assert not any(n.startswith("ZFM") for n in nomes)
    assert [c["nome"] for c in cr.cenarios_de_sensibilidade(_cotacoes_tres(), {}, cr.Premissas())][0] == "Base"


def test_cenarios_nao_alteram_as_premissas_da_tela():
    p = cr.Premissas()
    cr.cenarios_de_sensibilidade(_cotacoes_tres(), _fichas_uf(), p)
    assert p.risco_perda["Amarelo"] == 5.0 and not p.sem_credito and not p.credito_zero_fora_am


def test_payload_leva_cenarios_e_historico_e_serializa():
    p, resumo, escolhas, por_valor, por_custo = _calculo()
    cen = cr.cenarios_de_sensibilidade(_cotacoes(), _fichas(), p)
    hist = ia.resumo_historico(pd.DataFrame([
        {"Item": "1", "Descrição": "Serviço", "Fornecedor Cotado": "A", "Var. vs Médio (%)": 12.0, "Var. vs Último (%)": 8.0},
        {"Item": "2", "Descrição": "Outro", "Fornecedor Cotado": "B", "Var. vs Médio (%)": "", "Var. vs Último (%)": ""},
        {"Item": "3", "Descrição": "Barato", "Fornecedor Cotado": "B", "Var. vs Médio (%)": -9.0, "Var. vs Último (%)": -2.0},
    ]))
    pl = ia.montar_payload(resumo, escolhas, por_valor, por_custo, p, _fichas(), cenarios=cen, historico=hist)
    json.dumps(pl, ensure_ascii=False)
    assert pl["cenarios_de_sensibilidade"][0]["nome"] == "Base"
    h = pl["historico_de_precos"]
    assert h["itens_com_historico"] == 2 and h["itens_sem_historico"] == 1
    assert h["acima_da_media_historica_5pct_ou_mais"] == 1 and h["abaixo_da_media_historica_5pct_ou_mais"] == 1
    assert h["maiores_altas_vs_media"][0]["item"] == "1" and h["maiores_quedas_vs_media"][0]["item"] == "3"


def test_resumo_historico_sem_dados():
    assert ia.resumo_historico(None) == {"itens_com_historico": 0, "itens_sem_historico": 0}
    assert ia.resumo_historico(pd.DataFrame([{"Item": "1"}]))["itens_com_historico"] == 0


def test_payload_do_diagnostico_continua_sem_dados_pessoais():
    p, resumo, escolhas, por_valor, por_custo = _calculo()
    cen = cr.cenarios_de_sensibilidade(_cotacoes(), _fichas(), p)
    texto = ia.montar_mensagem(ia.montar_payload(resumo, escolhas, por_valor, por_custo, p, _fichas(), cenarios=cen))
    for proibido in ("11.222.333", "a@a.com", "99999-0000"):
        assert proibido not in texto


def test_prompt_pede_favoravel_e_desfavoravel_por_fornecedor_e_nao_repete_tabela():
    assert "✅ Favorável" in ia.SYSTEM_PROMPT and "⚠️ Desfavorável" in ia.SYSTEM_PROMPT
    assert "NÃO repita a tabela" in ia.SYSTEM_PROMPT and "decisão de compra é sempre do comprador" in ia.SYSTEM_PROMPT


def test_payload_traz_percentual_de_credito_por_fornecedor():
    a = next(f for f in _payload()["fornecedores"] if f["fornecedor"] == "A")
    assert a["credito_pct_da_nota"] == pytest.approx(26.5 / 126.5 * 100, abs=0.1)


def test_prompt_responde_as_tres_perguntas_da_nova_tributacao():
    for titulo in ("## Melhor compra", "## Quem gera mais crédito", "## Melhor cenário para comprar"):
        assert titulo in ia.SYSTEM_PROMPT


def test_tabela_de_credito_ordena_pelo_percentual_da_nota():
    import ui_ia
    p, resumo, *_ = _calculo()
    t = ui_ia.tabela_credito(resumo)
    assert list(t["Fornecedor"]) == ["A", "B"]          # A (regular, 20,9%) antes de B (Simples, 6%)
    assert t["IBS (% da nota)"].iloc[0].endswith("%") and t["CBS (% da nota)"].iloc[0].endswith("%")
    assert "% da nota" not in t.columns and "Crédito aproveitável" not in t.columns   # IBS e CBS sempre separados
    assert {"Crédito IBS", "Crédito CBS"} <= set(t.columns)


def test_resumo_matriz_e_payload_trazem_ibs_e_cbs_separados():
    import ui_custo_real
    import ia_analise
    p, resumo, *_ = _calculo()
    for _, r in resumo.iterrows():
        assert r["Crédito IBS (R$)"] + r["Crédito CBS (R$)"] == pytest.approx(r["Crédito aproveitável (R$)"])
        assert r["IBS destacado (R$)"] + r["CBS destacado (R$)"] == pytest.approx(r["IBS/CBS destacado (R$)"])
    m = ui_custo_real._matriz(resumo)
    for rotulo in ("IBS destacado", "CBS destacado", "Crédito de IBS", "Crédito de CBS"):
        assert rotulo in m.index
    assert "Crédito aproveitável" not in m.index and "IBS/CBS destacado" not in m.index


def test_tabela_de_credito_mostra_quantos_itens_cada_fornecedor_cotou():
    import ui_ia
    p, resumo, *_ = _calculo()
    n = int(resumo["Itens cotados"].max())
    t = ui_ia.tabela_credito(resumo, n + 5)
    assert all(v.endswith(f"/{n + 5:02d}") for v in t["Itens cotados"])
    assert all(len(v.split("/")[0]) == 2 for v in t["Itens cotados"])        # casas preenchidas: 05/18
    assert list(ui_ia.tabela_credito(resumo, 120)["Itens cotados"])[0].count("/") == 1
    assert all(len(v.split("/")[0]) == 3 for v in ui_ia.tabela_credito(resumo, 120)["Itens cotados"])  # total com 3 dígitos
    assert list(t.columns).index("Itens cotados") == 3          # logo depois do semáforo
    assert ui_ia.tabela_credito(resumo)["Itens cotados"].iloc[0].isdigit()   # sem total: só o número


def test_html_tabela_escapa_e_nao_deixa_dois_cifroes_virarem_latex():
    import ui_ia
    df = pd.DataFrame({"Forn <b>": ["A & B"], "Valor": ["R$ 1,00 e R$ 2,00"]})
    h = ui_ia.html_tabela(df, {"th_bg": "#111111"})
    assert "$" not in h and "&#36;" in h
    assert "<b>" not in h and "&lt;b&gt;" in h and "A &amp; B" in h
    assert "#111111" in h and "<table>" in h
    assert "\n\n" not in h   # linha em branco quebraria o bloco HTML no markdown
