"""Recarrega os módulos locais que mudaram em disco depois de carregados.

No Streamlit Cloud, uma publicação às vezes recarrega o app.py e deixa o servidor com uma versão antiga de
outro módulo (custo_real.py, por exemplo): o app novo chama uma função que o módulo antigo na memória não
tem e dá AttributeError até alguém reiniciar o app. `atualizar()` é chamada no topo do app.py, antes de
importar os módulos locais, e recarrega os que ficaram para trás.
"""
import importlib
import os
import re
import sys
import time

_IGNORAR = {"__main__", "app", "conftest", "recarregar_modulos"}
_mtimes = {}          # módulo -> mtime do arquivo na última vez em que o vimos (vale enquanto o processo viver)


def _inicio_do_processo():
    """Quando o processo começou (segundos desde a época) ou None se não der para saber."""
    try:
        import psutil
        return psutil.Process().create_time()
    except Exception:
        pass
    try:
        return os.stat("/proc/self").st_ctime        # Linux (Streamlit Cloud)
    except Exception:
        return None


def _locais(base):
    """{nome: arquivo} dos módulos já importados que são .py da pasta do app."""
    achados = {}
    for nome, mod in list(sys.modules.items()):
        arq = getattr(mod, "__file__", None)
        if not arq or nome in _IGNORAR or not arq.endswith(".py"):
            continue
        if os.path.dirname(os.path.abspath(arq)) == base:
            achados[nome] = arq
    return achados


def _em_ordem_de_dependencia(arquivos):
    """Dependências antes de quem as importa (leitura simples dos import/from do código-fonte)."""
    deps = {}
    for nome, arq in arquivos.items():
        try:
            fonte = open(arq, encoding="utf-8").read()
        except OSError:
            fonte = ""
        usados = set(re.findall(r"^\s*(?:from|import)\s+([A-Za-z_][A-Za-z0-9_]*)", fonte, flags=re.M))
        deps[nome] = {u for u in usados if u in arquivos and u != nome}
    ordem, visitados = [], set()

    def visita(n, pilha=()):
        if n in visitados or n in pilha:
            return
        for d in sorted(deps[n]):
            visita(d, pilha + (n,))
        visitados.add(n)
        ordem.append(n)

    for n in sorted(deps):
        visita(n)
    return ordem


def atualizar(base=None, inicio_processo=None):
    """Recarrega os módulos locais cujo arquivo mudou. Devolve a lista de módulos recarregados."""
    base = os.path.abspath(base or os.path.dirname(os.path.abspath(__file__)))
    inicio = inicio_processo if inicio_processo is not None else _inicio_do_processo()
    arquivos = _locais(base)
    mudou = False
    for nome, arq in arquivos.items():
        try:
            mt = os.path.getmtime(arq)
        except OSError:
            continue
        anterior = _mtimes.get(nome)
        if anterior is None:
            # 1ª vez que vemos o módulo neste processo: se o arquivo é mais novo que o processo, a cópia em
            # memória pode ser antiga (publicação feita com o app já no ar)
            mudou = mudou or (inicio is not None and mt > inicio + 1)
        elif mt != anterior:
            mudou = True
        _mtimes[nome] = mt
    if not mudou:
        return []
    recarregados = []
    importlib.invalidate_caches()
    for nome in _em_ordem_de_dependencia(arquivos):
        try:
            importlib.reload(sys.modules[nome])
            recarregados.append(nome)
        except Exception:
            pass          # módulo com erro: deixa o app mostrar o erro real ao importá-lo
    return recarregados
