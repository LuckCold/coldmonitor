"""Tabela de desempenho (benchmarks.json): carrega, valida e atualiza pela internet.

- A copia "embutida" vem no instalador (sempre disponivel, mesmo offline).
- Se "url_benchmarks" estiver configurada, uma vez por semana o ColdMonitor baixa
  <url> e <url>.sha256, confere o hash, valida o conteudo e, se a versao for mais
  nova, salva em %LOCALAPPDATA%\\ColdMonitor\\benchmarks.json.
- Uma tabela invalida ou corrompida nunca substitui a que esta em uso.
"""
import hashlib
import json
import time
import urllib.request

INTERVALO_S = 7 * 86400
_LIMITES = (10, 2000)  # indice plausivel


def validar(d):
    """Levanta ValueError se a tabela nao tiver o formato esperado."""
    if not isinstance(d, dict) or d.get("formato") != 1 or not isinstance(d.get("versao"), str):
        raise ValueError("formato/versao ausente")
    for chave, campos in (("gpus", ("indice", "fonte_w")), ("cpus", ("indice", "soquete"))):
        tab = d.get(chave)
        if not isinstance(tab, dict) or len(tab) < 5:
            raise ValueError(f"'{chave}' vazio")
        for nome, v in tab.items():
            if not all(c in v for c in campos):
                raise ValueError(f"{chave}/{nome} incompleto")
            if not _LIMITES[0] <= float(v["indice"]) <= _LIMITES[1]:
                raise ValueError(f"{chave}/{nome}: indice fora do normal")
    for chave, tab in (("gpus_atuais", "gpus"), ("cpus_atuais", "cpus")):
        if not all(m in d[tab] for m in d.get(chave, [])):
            raise ValueError(f"'{chave}' cita modelo inexistente")
    return d


def _ler(caminho):
    try:
        return validar(json.loads(caminho.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError, KeyError):
        return None


def carregar(embutida, baixada):
    """Retorna (tabela, origem) - a mais nova entre a embutida e a baixada."""
    e, b = _ler(embutida), _ler(baixada)
    if b and (not e or b["versao"] > e["versao"]):
        return b, "atualizada"
    if e:
        return e, "embutida"
    raise RuntimeError("benchmarks.json embutido ausente ou invalido")


def atualizar(url, destino, versao_atual, timeout=15):
    """Baixa e instala uma tabela nova. Retorna a versao instalada ou None."""
    def baixar(u):
        req = urllib.request.Request(u, headers={"User-Agent": "ColdMonitor"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read(2_000_000)

    conteudo = baixar(url)
    esperado = baixar(url + ".sha256").decode("ascii", "ignore").split()[0].lower()
    if hashlib.sha256(conteudo).hexdigest() != esperado:
        raise ValueError("hash nao confere")
    d = validar(json.loads(conteudo.decode("utf-8")))
    if d["versao"] <= versao_atual:
        return None
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_suffix(".tmp")
    tmp.write_bytes(conteudo)
    tmp.replace(destino)
    return d["versao"]


def precisa_verificar(ultima):
    return time.time() - (ultima or 0) >= INTERVALO_S
