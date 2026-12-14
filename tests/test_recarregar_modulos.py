"""Recarregar módulos locais que mudaram em disco (publicação no Streamlit Cloud com o app no ar)."""
import importlib
import os
import sys
import time

import pytest

import recarregar_modulos as rm


@pytest.fixture
def pasta(tmp_path, monkeypatch):
    (tmp_path / "rm_base.py").write_text("VALOR = 1\n", encoding="utf-8")
    (tmp_path / "rm_topo.py").write_text("import rm_base\n\ndef ler():\n    return rm_base.VALOR\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(rm, "_mtimes", {})
    yield tmp_path
    for n in ("rm_base", "rm_topo"):
        sys.modules.pop(n, None)


def _novo_conteudo(arq, texto, passo=10):
    arq.write_text(texto, encoding="utf-8")
    t = time.time() + passo
    os.utime(arq, (t, t))


def test_sem_mudanca_nao_recarrega(pasta):
    importlib.import_module("rm_topo")
    assert rm.atualizar(str(pasta), inicio_processo=time.time() + 100) == []      # 1ª vez, arquivo mais velho que o processo
    assert rm.atualizar(str(pasta), inicio_processo=time.time() + 100) == []


def test_arquivo_mudou_depois_de_carregado_recarrega_em_ordem_de_dependencia(pasta):
    topo = importlib.import_module("rm_topo")
    assert topo.ler() == 1
    rm.atualizar(str(pasta), inicio_processo=time.time() + 100)                    # grava a linha de base
    _novo_conteudo(pasta / "rm_base.py", "VALOR = 2\nNOVA = 7\n")
    feitos = rm.atualizar(str(pasta), inicio_processo=time.time() + 100)
    assert feitos == ["rm_base", "rm_topo"]                                        # a base antes de quem a usa
    assert sys.modules["rm_base"].NOVA == 7 and sys.modules["rm_topo"].ler() == 2


def test_primeira_chamada_com_arquivo_mais_novo_que_o_processo_recarrega(pasta):
    """Caso do Streamlit Cloud: o processo é antigo e o módulo em memória é de antes da publicação."""
    importlib.import_module("rm_topo")
    _novo_conteudo(pasta / "rm_base.py", "VALOR = 3\n")
    assert "rm_base" in rm.atualizar(str(pasta), inicio_processo=time.time() - 3600)
    assert sys.modules["rm_topo"].ler() == 3


def test_erro_ao_recarregar_nao_derruba(pasta):
    importlib.import_module("rm_topo")
    rm.atualizar(str(pasta), inicio_processo=time.time() + 100)
    _novo_conteudo(pasta / "rm_base.py", "isto nao e python (\n")
    assert isinstance(rm.atualizar(str(pasta), inicio_processo=time.time() + 100), list)     # sem exceção
