"""Identificacao automatica de jogos, para nao precisar cadastrar cada um na mao.

Um processo e tratado como jogo quando:
  1. o executavel esta numa pasta de biblioteca de jogos (Steam, Epic, GOG, Xbox, EA, Ubisoft,
     Riot, Rockstar, Battle.net...), mesmo rodando em janela; ou
  2. fica em tela cheia na frente por um tempo (TEMPO_TELA_CHEIA) e nao e um programa comum
     (navegador, player de video, launcher...). Esse e "aprendido" e lembrado na config.
A lista manual das Configuracoes continua valendo para o que nao for identificado.
"""
import os

# Trechos de caminho (minusculas, com as barras) das bibliotecas de jogos mais comuns
PASTAS_JOGOS = (
    "\\steamapps\\common\\", "\\epic games\\", "\\gog games\\", "\\gog galaxy\\games\\",
    "\\xboxgames\\", "\\riot games\\", "\\ea games\\", "\\electronic arts\\",
    "\\ubisoft game launcher\\games\\", "\\ubisoft\\ubisoft game launcher\\games\\",
    "\\rockstar games\\", "\\battle.net\\games\\", "\\blizzard entertainment\\",
    "\\amazon games\\library\\", "\\itch\\apps\\", "\\games\\",
)
# Pedacos de nome de executaveis que ficam nessas pastas mas nao sao o jogo
NAO_E_O_JOGO = (
    "launcher", "crash", "report", "helper", "update", "setup", "install", "unins", "redist",
    "dxsetup", "easyanticheat", "battleye", "beservice", "eac_", "service", "overlay",
    "cefprocess", "webview", "bootstrap", "prereq", "uploader", "handler", "server.exe",
    "steamwebhelper", "unitycrash", "ue4prereq", "vc_redist", "dotnet", "start_protected",
)
# Programas que ficam em tela cheia sem serem jogos
NAO_JOGOS = {
    "chrome.exe", "msedge.exe", "firefox.exe", "opera.exe", "opera_gx.exe", "brave.exe",
    "vivaldi.exe", "iexplore.exe", "vlc.exe", "mpc-hc.exe", "mpc-hc64.exe", "mpc-be64.exe",
    "potplayermini.exe", "potplayermini64.exe", "mpv.exe", "wmplayer.exe", "video.ui.exe",
    "microsoft.media.player.exe", "netflix.exe", "explorer.exe", "applicationframehost.exe",
    "shellexperiencehost.exe", "startmenuexperiencehost.exe", "searchhost.exe", "lockapp.exe",
    "textinputhost.exe", "powerpnt.exe", "winword.exe", "excel.exe", "acrord32.exe",
    "obs64.exe", "obs32.exe", "discord.exe", "spotify.exe", "teams.exe", "ms-teams.exe",
    "zoom.exe", "code.exe", "claude.exe", "python.exe", "pythonw.exe", "coldmonitor.exe",
    "steam.exe", "epicgameslauncher.exe", "galaxyclient.exe", "battle.net.exe",
    "eadesktop.exe", "upc.exe", "riotclientux.exe", "riotclientservices.exe",
    "photos.exe", "microsoft.photos.exe", "mspaint.exe", "snippingtool.exe", "screenclippinghost.exe",
}
TEMPO_TELA_CHEIA = 60  # segundos seguidos em tela cheia para aprender como jogo
MAX_APRENDIDOS = 60


def nome_de(exe):
    return os.path.basename(exe or "").lower()


def em_pasta_de_jogo(exe):
    """True se o executavel esta numa biblioteca de jogos e nao parece launcher/ajudante."""
    if not exe:
        return False
    caminho = exe.lower()
    if not any(p in caminho for p in PASTAS_JOGOS):
        return False
    nome = nome_de(caminho)
    return nome.endswith(".exe") and not any(x in nome for x in NAO_E_O_JOGO)


def pode_ser_jogo(nome):
    """Para tela cheia: descarta navegadores, players, o proprio Windows etc."""
    nome = (nome or "").lower()
    return bool(nome) and nome not in NAO_JOGOS and not any(x in nome for x in NAO_E_O_JOGO)


class Aprendiz:
    """Lembra quem ficou em tela cheia tempo bastante para ser jogo."""

    def __init__(self, tempo=TEMPO_TELA_CHEIA):
        self.tempo = tempo
        self.atual, self.desde = None, None

    def observar(self, nome, agora):
        """Chame com o processo em tela cheia na frente (ou None). Retorna o nome quando
        ele completa o tempo minimo (uma vez por sequencia)."""
        if not nome or not pode_ser_jogo(nome):
            self.atual = None
            return None
        if nome != self.atual:
            self.atual, self.desde = nome, agora
            return None
        if self.desde is not None and agora - self.desde >= self.tempo:
            self.desde = None  # ja aprendido nesta sequencia
            return nome
        return None
