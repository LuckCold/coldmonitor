"""Atualizacao do ColdMonitor pelo GitHub Releases (repositorio publico LuckCold/coldmonitor).

- verificar(): consulta a ultima versao publicada (sem login, sem token, sem enviar dados).
- baixar(): baixa o instalador e o .sha256 da mesma versao e confere o hash.
- instalar(): roda o instalador em modo silencioso; ele fecha o ColdMonitor, atualiza e
  reabre (o app ja roda como administrador, entao nao aparece o UAC).
"""
import hashlib
import os
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

URL_API = "https://api.github.com/repos/LuckCold/coldmonitor/releases/latest"
# Reserva sem a API: a pagina redireciona para .../releases/tag/vX.Y.Z (a API anonima aceita so 60
# consultas por hora por IP, e muita operadora divide o mesmo IP entre varios clientes)
URL_ULTIMA = "https://github.com/LuckCold/coldmonitor/releases/latest"
# So baixa arquivos publicados neste endereco (evita seguir um link estranho)
PREFIXO_DOWNLOAD = "https://github.com/LuckCold/coldmonitor/releases/download/"
INTERVALO_S = 86400          # uma verificacao por dia
TAMANHO_MAX = 300 * 2**20    # instalador maior que isso e recusado
_IDIOMA_INNO = {"pt": "brazilianportuguese", "en": "english", "es": "spanish"}


def versao_tupla(v):
    """'v1.10.2' -> (1, 10, 2). Texto invalido -> (0,)."""
    m = re.fullmatch(r"v?(\d+)\.(\d+)(?:\.(\d+))?", (v or "").strip())
    return tuple(int(x or 0) for x in m.groups()) if m else (0,)


def _get(url, timeout, limite, agente):
    req = urllib.request.Request(url, headers={"User-Agent": agente,
                                               "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        dados = r.read(limite + 1)
    if len(dados) > limite:
        raise ValueError("resposta grande demais")
    return dados


def verificar(versao_atual, timeout=15):
    """Retorna {versao, notas, pagina, url_exe, url_sha, tamanho} se houver versao mais nova
    que versao_atual; senao None. Levanta excecao se nao conseguir consultar.

    Tenta a API do GitHub (traz as notas da versao); se ela recusar (limite de consultas por IP,
    fora do ar), usa a pagina da ultima versao, sem as notas."""
    try:
        return _verificar_api(versao_atual, timeout)
    except Exception as erro_api:
        try:
            return _verificar_pagina(versao_atual, timeout)
        except Exception:
            raise erro_api from None


def _verificar_pagina(versao_atual, timeout):
    agente = f"ColdMonitor/{versao_atual}"
    req = urllib.request.Request(URL_ULTIMA, method="HEAD", headers={"User-Agent": agente})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        final = r.geturl()
    m = re.fullmatch(re.escape(URL_ULTIMA.rsplit("/", 1)[0]) + r"/tag/(v?\d+\.\d+(?:\.\d+)?)", final)
    if not m:
        raise ValueError("nao achei a ultima versao na pagina do GitHub")
    tag = m.group(1)
    if versao_tupla(tag) <= versao_tupla(versao_atual):
        return None
    v = tag.lstrip("v")
    base = f"{PREFIXO_DOWNLOAD}{tag}/ColdMonitor-Setup-{v}.exe"
    try:  # so oferece se a versao tiver o instalador e o hash publicados
        _get(base + ".sha256", timeout, 4096, agente)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise
    return {"versao": v, "notas": "", "pagina": final, "url_exe": base, "url_sha": base + ".sha256",
            "tamanho": 0}


def _verificar_api(versao_atual, timeout):
    import json
    agente = f"ColdMonitor/{versao_atual}"
    rel = json.loads(_get(URL_API, timeout, 1_000_000, agente).decode("utf-8"))
    if rel.get("draft") or rel.get("prerelease"):
        return None
    tag = rel.get("tag_name", "")
    if versao_tupla(tag) <= versao_tupla(versao_atual):
        return None
    exe = sha = None
    for a in rel.get("assets", []):
        nome, url = a.get("name", ""), a.get("browser_download_url", "")
        if not url.startswith(PREFIXO_DOWNLOAD):
            continue
        if re.fullmatch(r"ColdMonitor-Setup-[\d.]+\.exe", nome):
            exe = a
        elif re.fullmatch(r"ColdMonitor-Setup-[\d.]+\.exe\.sha256", nome):
            sha = a
    if not exe or not sha:
        return None  # versao publicada sem instalador/hash: nao oferece
    return {"versao": tag.lstrip("v"), "notas": (rel.get("body") or "").strip(),
            "pagina": rel.get("html_url", ""), "url_exe": exe["browser_download_url"],
            "url_sha": sha["browser_download_url"], "tamanho": int(exe.get("size") or 0)}


def baixar(info, versao_atual, progresso=None, pasta=None, timeout=30):
    """Baixa o instalador para uma pasta temporaria e confere o SHA-256.
    progresso(fracao 0..1) e chamado durante o download. Retorna o caminho do .exe."""
    agente = f"ColdMonitor/{versao_atual}"
    esperado = _get(info["url_sha"], timeout, 4096, agente).decode("ascii", "ignore").split()
    if not esperado or not re.fullmatch(r"[0-9a-fA-F]{64}", esperado[0]):
        raise ValueError("arquivo .sha256 invalido")
    esperado = esperado[0].lower()
    pasta = Path(pasta or tempfile.mkdtemp(prefix="ColdMonitor-atualizacao-"))
    destino = pasta / f"ColdMonitor-Setup-{info['versao']}.exe"
    h, total = hashlib.sha256(), 0
    req = urllib.request.Request(info["url_exe"], headers={"User-Agent": agente})
    with urllib.request.urlopen(req, timeout=timeout) as r, open(destino, "wb") as f:
        tamanho = int(r.headers.get("Content-Length") or info.get("tamanho") or 0)
        ultimo = 0
        while True:
            bloco = r.read(256 * 1024)
            if not bloco:
                break
            total += len(bloco)
            if total > TAMANHO_MAX:
                raise ValueError("instalador grande demais")
            h.update(bloco)
            f.write(bloco)
            if progresso and tamanho and time.time() - ultimo > 0.2:
                ultimo = time.time()
                progresso(min(1.0, total / tamanho))
    if h.hexdigest() != esperado:
        try:
            destino.unlink()
        except OSError:
            pass
        raise ValueError("o arquivo baixado nao confere com o SHA-256 publicado")
    if progresso:
        progresso(1.0)
    return destino


def instalar(caminho, idioma="pt"):
    """Inicia o instalador em silencio, separado deste processo (ele fecha o ColdMonitor)."""
    args = [str(caminho), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
            f"/LANG={_IDIOMA_INNO.get(idioma, 'brazilianportuguese')}"]
    DETACHED, NOVO_GRUPO = 0x00000008, 0x00000200
    subprocess.Popen(args, cwd=os.path.dirname(str(caminho)), close_fds=True,
                     creationflags=DETACHED | NOVO_GRUPO)


def precisa_verificar(ultima):
    return time.time() - (ultima or 0) >= INTERVALO_S
