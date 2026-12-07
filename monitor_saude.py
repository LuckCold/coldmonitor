"""ColdMonitor - temperatura e uso de CPU/GPU, RAM e disco, com diagnostico do PC.

Fontes:
  - GPU NVIDIA: nvidia-smi (nao precisa de admin)
  - Temperatura da CPU: LibreHardwareMonitorLib.dll embutida (precisa de admin)
  - Uso de CPU, RAM e disco: psutil
"""
import sys

# Trabalhador do teste de estabilidade (estresse.py): o .exe e chamado de novo com esta opcao.
# Fica antes de tudo: nao carrega a janela nem passa pela trava de "ja esta aberto".
if __name__ == "__main__" and sys.argv[1:2] == ["--estresse-trabalho"]:
    import estresse
    estresse.trabalho(sys.argv[2:])
    sys.exit(0)

import csv
import ctypes
import ctypes.wintypes
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
from collections import deque
from datetime import datetime
from pathlib import Path

import psutil
import pystray
import fps
import idiomas
import laudo
import jogos as idjogos
import apoio
import estresse
import novidades
import pecas
import tabela
import upgrades
import atualizacao
import rtss
import tela
from analise import (Achado, Diagnostico, Energia, Historico, Sessoes, Tendencia,
                     montar_amostra, texto_sessao)
from idiomas import t, n, moeda
from idiomas import t as tr  # para funcoes onde "t" e nome de variavel (temperatura)
import floco
from PIL import ImageTk
from PIL import Image, ImageDraw, ImageFont

NOME_APP = "ColdMonitor"
VERSAO = "1.8.1"
_mutex = None  # trava de instancia unica (criada no __main__)
CONGELADO = getattr(sys, "frozen", False)  # rodando como .exe do PyInstaller
BASE = Path(sys.executable).parent if CONGELADO else Path(__file__).resolve().parent
LHM_DIR = (Path(sys._MEIPASS) / "lhm") if CONGELADO else BASE / "tools" / "LibreHardwareMonitor"
# Dados do usuario (config, historico, logs) ficam fora da pasta do programa,
# para sobreviver a atualizacoes e funcionar instalado em "Arquivos de Programas".
DADOS = Path(os.environ.get("LOCALAPPDATA", BASE)) / NOME_APP if CONGELADO else BASE
CONFIG_FILE = DADOS / "monitor_config.json"
PASTA_LOGS_TESTE = DADOS / "testes"   # logs dos testes de estabilidade (os 50 mais recentes)
LOG_DIR = DADOS / "logs"
_RECURSOS = Path(sys._MEIPASS) if CONGELADO else BASE  # arquivos que vem junto com o programa
PRESENTMON = (_RECURSOS / "presentmon" / "PresentMon.exe" if CONGELADO
              else BASE / "tools" / "PresentMon" / "PresentMon.exe")
BENCH_EMBUTIDA = _RECURSOS / "benchmarks.json"
BENCH_BAIXADA = DADOS / "benchmarks.json"


def migrar_dados_antigos():
    """Copia config/historico/logs de versoes antigas (que guardavam tudo junto do .exe)."""
    import shutil
    DADOS.mkdir(parents=True, exist_ok=True)
    if (DADOS / "monitor_config.json").exists():
        return
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    # versoes anteriores (quando se chamava "Monitor de Saude")
    for antiga in (local / "MonitorSaude", local / "Programs" / "MonitorSaude", BASE):
        if antiga == DADOS or not (antiga / "monitor_config.json").exists():
            continue
        for nome in ("monitor_config.json", "historico.db"):
            if (antiga / nome).exists():
                shutil.copy2(antiga / nome, DADOS / nome)
        if (antiga / "logs").is_dir():
            shutil.copytree(antiga / "logs", DADOS / "logs", dirs_exist_ok=True)
        return

DEFAULTS = {
    "idioma": "auto",            # auto (idioma do Windows), pt, en, es
    "tema": "sistema",           # sistema (segue o Windows), escuro (Gelo), claro (Geada)
    "moeda": "",                 # simbolo da moeda; vazio = padrao do idioma
    "limite_cpu": 85,        # graus C para alertar
    "limite_gpu": 83,
    "intervalo_s": 2,
    "log_a_cada_s": 60,
    "sempre_no_topo": False,
    # Onde mostrar as metricas: "barra" (texto fixo na barra de tarefas)
    # ou "bandeja" (icones perto do relogio, so quando minimizado)
    "exibicao": "barra",
    # Ao clicar no X da janela: "perguntar", "minimizar" (continua monitorando) ou "sair"
    "ao_fechar": "perguntar",
    # Opcoes: cpu_temp, gpu_temp, cpu_uso, gpu_uso, ram
    "metricas": ["cpu_temp", "cpu_uso", "gpu_temp", "gpu_uso"],
    "barra_margem_direita": 12,  # distancia (px) ate os icones perto do relogio
    # Overlay por cima de jogos: "jogos" (jogo da lista ou app em tela cheia na frente),
    # "sempre" ou "desligado"
    "overlay": "jogos",
    "jogos": ["pxgme.exe"],  # cadastrados na mao (os que a deteccao automatica nao achar)
    "detectar_jogos": True,  # pasta de jogos (Steam, Epic...) ou tela cheia por 1 min: ver jogos.py
    "jogos_auto": [],        # identificados automaticamente (lembrados entre execucoes)
    "overlay_posicao": "topo-centro",  # topo-esquerda/centro/direita, baixo-esquerda/direita
    "overlay_tamanho": 11,
    "overlay_opacidade": 0.85,
    "overlay_estilo": "completo",   # completo (rotulos e unidades) | compacto (mais curto)
    # O que aparece no overlay (independente da barra de tarefas); veja OVERLAY_GRUPOS
    "overlay_itens": ["fps", "cpu_temp", "cpu_uso", "gpu_temp", "gpu_uso", "gpu_w"],
    "overlay_recolher": False,      # recolhido num icone pequeno; expande ao passar o mouse
    "overlay_livre": [0.5, 0.05],   # posicao "livre" (arrastada): fracao da area do jogo
    "overlay_rtss": True,           # com o RivaTuner (RTSS) aberto, desenha dentro do jogo
    # Estimativa de energia (sem medidor na tomada)
    "tarifa_kwh": 0.90,          # R$ por kWh com impostos (veja na sua conta de luz)
    "consumo_resto_w": 45,       # placa-mae, RAM, discos, ventoinhas, perifericos
    "eficiencia_fonte": 0.85,    # fonte 80 Plus Bronze ~ 0,85
    "monitor_w": 25,             # monitor(es), somado so com a tela ligada (0 = nao contar)
    # Pecas que o Windows nao consegue identificar (preenchidas pelo usuario)
    "pecas_manuais": {"fonte": "", "cooler": "", "gabinete": ""},
    "medir_fps": True,           # PresentMon nos jogos da lista (FPS e gargalo por frame)
    # Tabela de desempenho: endereco do benchmarks.json para atualizar sozinho (ex.: raw do
    # GitHub). Vazio = usa so a tabela que veio no instalador.
    "url_tabela": "https://raw.githubusercontent.com/LuckCold/coldmonitor-dados/main/benchmarks.json",
    "benchmarks_verificado_em": 0,
    # Versao nova do ColdMonitor (GitHub Releases): avisa e atualiza com um clique
    "verificar_atualizacao": True,
    "atualizacao_verificada_em": 0,
    "atualizacao_pulada": "",    # versao que a pessoa escolheu pular
}
METRICAS = {
    "cpu_temp": "CPU - temperatura",
    "gpu_temp": "GPU - temperatura",
    "cpu_uso": "CPU - uso",
    "gpu_uso": "GPU - uso",
    "ram": "Memoria RAM",
}
# Itens que a pessoa pode escolher para o overlay, em colunas por grupo (chave, rotulo)
OVERLAY_GRUPOS = [
    ("Jogo / aplicativo", [("fps", "FPS"), ("fps_low", "FPS 1% low"), ("frametime", "Frametime (ms)"),
                           ("gargalo", "Gargalo (CPU ou GPU)"), ("app_cpu", "CPU do aplicativo"),
                           ("app_ram", "RAM do aplicativo"), ("hora", "Relógio")]),
    ("CPU", [("cpu_nome", "Modelo"), ("cpu_temp", "Temperatura"), ("cpu_uso", "Uso"),
             ("cpu_nucleo", "Núcleo mais usado"), ("cpu_w", "Consumo (W)"), ("cpu_clock", "Frequência")]),
    ("GPU", [("gpu_nome", "Modelo"), ("gpu_driver", "Versão do driver"), ("gpu_temp", "Temperatura"),
             ("gpu_hotspot", "Hot spot"), ("gpu_uso", "Uso"), ("gpu_clock", "Frequência"),
             ("gpu_w", "Consumo (W)"), ("vram", "Memória de vídeo (VRAM)"), ("gpu_fan", "Ventoinha")]),
    ("Sistema", [("ram", "Memória RAM (%)"), ("ram_gb", "Memória RAM em uso (GB)"),
                 ("disco_temp", "Temperatura do disco"), ("disco_io", "Disco (leitura/escrita)"),
                 ("rede", "Internet (download/upload)")]),
]
OVERLAY_ITENS = [k for _, itens in OVERLAY_GRUPOS for k, _ in itens]
HIST = 150  # pontos no grafico (150 x 2s = 5 min)
NO_WINDOW = 0x08000000

# Cores
# Temas: "escuro" = Gelo, "claro" = Geada. A cor indica o estado (frio / morno / quente),
# nao qual peca. O overlay, a barra de tarefas e a bandeja ficam sempre no escuro (ver no_escuro).
PALETAS = {
    "escuro": dict(BG="#070d17", CARD="#0f1a2b", FG="#e6f2fb", MUTED="#8ea6bd",
                   OK="#9ddcff", WARN="#f2b54a", HOT="#ff5d5d", INFO="#5f86a8",
                   CPU="#9ddcff", GPU="#5f86a8", BTN="#1a2a40", BTN_ATIVO="#22324a",
                   TEXTO2="#c9dbea", APAGADO="#5d7590", DESTAQUE="#9ddcff", ABA_HOVER="#0b1422",
                   FAIXA="#12305a", FAIXA_BTN="#1a4a86", FAIXA_BTN_ATIVO="#2360a8",
                   PRIMARIO="#2a6db0", PRIMARIO_ATIVO="#3580c8", PRIMARIO_FG="#e6f2fb",
                   JOGOS="#b9a3ff", PARADO="#22324a"),
    "claro": dict(BG="#e9f0f7", CARD="#ffffff", FG="#0f2340", MUTED="#4a6180",
                  OK="#2f80c9", WARN="#b86e00", HOT="#d4373b", INFO="#7b8da6",
                  CPU="#2f80c9", GPU="#7b8da6", BTN="#dce6f1", BTN_ATIVO="#c9d8e8",
                  TEXTO2="#2a3f5c", APAGADO="#7b8da6", DESTAQUE="#2f80c9", ABA_HOVER="#dfe8f2",
                  FAIXA="#dcebf8", FAIXA_BTN="#c4dbf1", FAIXA_BTN_ATIVO="#aecdec",
                  PRIMARIO="#2f80c9", PRIMARIO_ATIVO="#2a6fb0", PRIMARIO_FG="#ffffff",
                  JOGOS="#7b5cd6", PARADO="#c9d6e3"),
}


def windows_claro():
    """True se o Windows estiver com o modo claro nos aplicativos."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 1
    except OSError:
        return False


def _tema_escolhido():
    """Le so o "tema" da config (a janela e montada com as cores ja definidas)."""
    try:
        tema = json.loads(CONFIG_FILE.read_text(encoding="utf-8")).get("tema", "sistema")
    except (OSError, ValueError, AttributeError):
        tema = "sistema"
    tema = os.environ.get("COLDMONITOR_TEMA", tema)  # para testes: forca um tema sem mexer na config
    if tema not in PALETAS:
        tema = "claro" if windows_claro() else "escuro"
    return tema


TEMA = _tema_escolhido()
_P, _E = PALETAS[TEMA], PALETAS["escuro"]
BG, CARD, FG, MUTED = _P["BG"], _P["CARD"], _P["FG"], _P["MUTED"]
OK, WARN, HOT, INFO = _P["OK"], _P["WARN"], _P["HOT"], _P["INFO"]  # frio, morno, quente
CPU_COLOR, GPU_COLOR = _P["CPU"], _P["GPU"]
CHAVE_TESTE = {"cpu": "teste_ultimo", "ram": "teste_ultimo_ram", "gpu": "teste_ultimo_gpu",  # ultimo resultado
               "jogo": "teste_ultimo_jogo"}
# resultados que sao "deu problema": o card mostra o aviso do log em destaque
CHAVES_ERRO = ("instavel", "erro_inicio", "erro_teste", "quente_demais", "sem_sensor", "sem_memoria", "desligou",
               "app_fechou")
BTN, BTN_ATIVO, TEXTO2, APAGADO = _P["BTN"], _P["BTN_ATIVO"], _P["TEXTO2"], _P["APAGADO"]
DESTAQUE, ABA_HOVER = _P["DESTAQUE"], _P["ABA_HOVER"]
FAIXA, FAIXA_BTN, FAIXA_BTN_ATIVO = _P["FAIXA"], _P["FAIXA_BTN"], _P["FAIXA_BTN_ATIVO"]
PRIMARIO, PRIMARIO_ATIVO, PRIMARIO_FG = _P["PRIMARIO"], _P["PRIMARIO_ATIVO"], _P["PRIMARIO_FG"]
CORES_ENERGIA = {"jogos": _P["JOGOS"], "uso": _P["GPU"], "parado": _P["PARADO"]}
_PARA_ESCURO = {_P[k]: _E[k] for k in ("FG", "MUTED", "OK", "WARN", "HOT")}


def no_escuro(cor):
    """Cor equivalente do tema escuro (overlay, barra de tarefas e bandeja: sempre escuros)."""
    return _PARA_ESCURO.get(cor, cor)


PRIMEIRA_VEZ = False


def load_config():
    if CONGELADO:
        try:
            migrar_dados_antigos()
        except OSError:
            pass
    global PRIMEIRA_VEZ
    cfg = dict(DEFAULTS)
    salvo = {}
    if CONFIG_FILE.exists():
        try:
            salvo = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            cfg.update(salvo)
        except (OSError, ValueError):
            pass
    if salvo and "overlay_itens" not in salvo:
        # versoes antigas: o overlay seguia o estilo + as metricas da barra
        estilo = salvo.get("overlay_estilo", "completo")
        if estilo == "fps":
            cfg["overlay_itens"] = ["fps"]
        elif estilo == "compacto":
            cfg["overlay_itens"] = ["fps", "cpu_temp", "gpu_temp"]
        else:
            met = [m for m in cfg["metricas"] if m in OVERLAY_ITENS]
            cfg["overlay_itens"] = ["fps"] + met + (["gpu_w"] if "gpu_temp" in met or "gpu_uso" in met else [])
    if cfg.get("overlay_estilo") not in ("completo", "compacto"):
        cfg["overlay_estilo"] = "compacto"
    cfg["overlay_itens"] = [k for k in cfg["overlay_itens"] if k in OVERLAY_ITENS]
    for antiga in ("bandeja", "abrir_lhm_ao_iniciar", "url_benchmarks"):  # opcoes que nao existem mais
        cfg.pop(antiga, None)
    PRIMEIRA_VEZ = not salvo  # instalacao nova: mostra o tour em vez das novidades
    save_config(cfg)  # grava chaves novas que ainda nao existiam no arquivo
    return cfg


def save_config(cfg):
    """Grava num arquivo temporario e troca de uma vez: se o PC desligar no meio (num teste de estresse,
    por exemplo), fica o arquivo antigo inteiro, nunca um pela metade."""
    tmp = CONFIG_FILE.with_name(CONFIG_FILE.name + ".tmp")
    try:
        CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(json.dumps(cfg, indent=2, ensure_ascii=False))
            f.flush()
            os.fsync(f.fileno())
        for tentativa in range(10):   # o antivirus ou outra leitura pode prender o arquivo por um instante
            try:
                os.replace(tmp, CONFIG_FILE)
                break
            except PermissionError:
                if tentativa == 9:
                    raise
                time.sleep(0.05)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass


def num(text):
    """'45,3 °C' -> 45.3 (aceita virgula ou ponto)."""
    if text is None:
        return None
    m = re.search(r"-?\d+(?:[.,]\d+)?", str(text))
    return float(m.group().replace(",", ".")) if m else None


# ---------------------------------------------------------------- leitores
def read_gpu():
    try:
        out = subprocess.run(
            ["nvidia-smi",
             "--query-gpu=name,temperature.gpu,utilization.gpu,memory.used,memory.total,fan.speed,power.draw",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5, creationflags=NO_WINDOW,
        ).stdout.strip().splitlines()[0]
        name, temp, util, mu, mt, fan, power = [p.strip() for p in out.split(",")]
        return {"nome": name, "temp": num(temp), "uso": num(util), "vram_usada": num(mu),
                "vram_total": num(mt), "fan": num(fan), "watts": num(power)}
    except (OSError, IndexError, ValueError, subprocess.SubprocessError):
        return None


def nome_curto(nome):
    """'AMD Ryzen 7 5700X 8-Core Processor' -> 'Ryzen 7 5700X';
    'NVIDIA GeForce RTX 3060' -> 'RTX 3060' (o overlay tem pouco espaco)."""
    nome = re.sub(r"\((R|TM|tm|r)\)", "", nome or "")
    nome = re.sub(r"\d+-Core|@\s*[\d.]+\s*GHz|with Radeon.*$|\b\d+th Gen\b", " ", nome, flags=re.I)
    nome = re.sub(r"\b(AMD|Intel|NVIDIA|GeForce|Radeon|Core|Processor|Graphics|CPU)\b", " ", nome)
    return " ".join(nome.split()) or "?"


def ler_info_fixa(nome_gpu=None):
    """Dados que nao mudam com o PC ligado: modelo da CPU e versao do driver de video (registro,
    sem abrir programas). Para NVIDIA, a versao vira o numero conhecido (32.0.15.6094 -> 560.94)."""
    import winreg
    info = {}
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            info["cpu_nome"] = nome_curto(winreg.QueryValueEx(k, "ProcessorNameString")[0])
    except OSError:
        pass
    classe = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    placas = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, classe) as raiz:
            for i in range(winreg.QueryInfoKey(raiz)[0]):
                try:
                    with winreg.OpenKey(raiz, winreg.EnumKey(raiz, i)) as k:
                        desc = winreg.QueryValueEx(k, "DriverDesc")[0]
                        versao = winreg.QueryValueEx(k, "DriverVersion")[0]
                        placas.append((desc, versao))
                except OSError:
                    continue
    except OSError:
        pass
    placas = [p for p in placas if "basic" not in p[0].lower() and "microsoft" not in p[0].lower()]
    if placas:
        alvo = (nome_gpu or "").lower()
        desc, versao = next((p for p in placas if alvo and (p[0].lower() in alvo or alvo in p[0].lower())),
                            next((p for p in placas if "nvidia" in p[0].lower() or "radeon" in p[0].lower()),
                                 placas[0]))
        if "nvidia" in desc.lower():
            dig = "".join(versao.split(".")[-2:])[-5:]
            versao = f"{dig[:3]}.{dig[3:]}" if len(dig) == 5 else versao
        info["gpu_driver"] = versao
        info.setdefault("gpu_nome", nome_curto(desc))
    return info


def eh_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except OSError:
        return False


# Tipos de sensor mostrados no painel de detalhes: tipo -> (titulo do grupo, unidade, casas)
TIPOS_SENSOR = {
    "Temperature": ("Temperaturas", "°C", 1),
    "Fan": ("Ventoinhas", "RPM", 0),
    "Control": ("Controle das ventoinhas", "%", 0),
    "Power": ("Consumo", "W", 1),
    "Load": ("Uso", "%", 1),
    "Clock": ("Frequências", "MHz", 0),
    "Voltage": ("Tensões", "V", 3),
    "Data": ("Dados", "GB", 1),
    "SmallData": ("Memória", "MB", 0),
    "Throughput": ("Transferência", "MB/s", 1),
}


class SensoresHW:
    """Le todos os sensores (CPU, GPU, placa-mae, ventoinhas, discos, RAM) pela
    LibreHardwareMonitorLib.dll, dentro deste processo.

    Usado so pela thread de coleta (a biblioteca nao e thread-safe).
    """

    LENTOS = ("Storage", "Memory")  # mudam devagar: atualizados a cada 30 s (leveza)
    INTERVALO_LENTOS = 30

    def __init__(self):
        self.hardware = None
        self.erro = None
        self.ultimo_lento = 0

    def _abrir(self):
        if not eh_admin():
            self.erro = t("Precisa rodar como administrador")
            return False
        try:
            import clr  # pythonnet
            sys.path.append(str(LHM_DIR))
            clr.AddReference(str(LHM_DIR / "LibreHardwareMonitorLib.dll"))
            from LibreHardwareMonitor.Hardware import Computer
            pc = Computer()
            for opcao in ("IsCpuEnabled", "IsGpuEnabled", "IsMotherboardEnabled", "IsMemoryEnabled",
                          "IsStorageEnabled", "IsControllerEnabled"):
                setattr(pc, opcao, True)
            pc.Open()
            self._pc = pc  # manter referencia viva
            self.hardware = list(pc.Hardware)
            return True
        except Exception as e:  # DLL ausente, driver bloqueado, etc.
            self.erro = t("Falha ao carregar sensores: {e}", e=e)[:80]
            return False

    def _coletar(self, hw, nome_pai, saida, atualizar=True):
        if atualizar:
            hw.Update()
        nome_hw = f"{nome_pai} › {hw.Name}" if nome_pai else str(hw.Name)
        for s in hw.Sensors:
            tipo = str(s.SensorType)
            if tipo not in TIPOS_SENSOR or s.Value is None:
                continue
            val = float(s.Value)
            mn = float(s.Min) if s.Min is not None else None
            mx = float(s.Max) if s.Max is not None else None
            if tipo == "Throughput":  # vem em B/s
                val, mn, mx = [v / 2**20 if v is not None else None for v in (val, mn, mx)]
            saida.append({"id": str(s.Identifier), "hw": nome_hw, "hw_tipo": str(hw.HardwareType),
                          "tipo": tipo, "nome": str(s.Name), "valor": val, "min": mn, "max": mx})
        for sub in hw.SubHardware:
            self._coletar(sub, nome_hw, saida, atualizar)

    def ler(self):
        """Retorna ((temp_cpu, nome_ou_motivo), lista_de_sensores)."""
        if self.hardware is None and not self._abrir():
            return (None, self.erro), []
        sensores = []
        agora = time.time()
        lentos = agora - self.ultimo_lento >= self.INTERVALO_LENTOS
        if lentos:
            self.ultimo_lento = agora
        for hw in self.hardware:
            atualizar = lentos or str(hw.HardwareType) not in self.LENTOS
            self._coletar(hw, "", sensores, atualizar)
        candidatos = []
        for s in sensores:
            if s["tipo"] != "Temperature" or not s["hw_tipo"].startswith("Cpu"):
                continue
            prioridade = 0
            for i, chave in enumerate(("Tctl/Tdie", "Tdie", "Tctl", "Package")):
                if chave.lower() in s["nome"].lower():
                    prioridade = 10 - i
                    break
            candidatos.append((prioridade, s["valor"], s["nome"]))
        if not candidatos:
            return (None, t("Sensor da CPU nao encontrado")), sensores
        candidatos.sort(key=lambda c: (c[0], c[1]), reverse=True)
        _, val, nome = candidatos[0]
        return (val, nome), sensores


def gpu_de_sensores(sensores):
    """Dados da GPU direto da LibreHardwareMonitorLib (NVIDIA, AMD ou Intel), sem abrir o
    nvidia-smi a cada leitura. Retorna None se nao houver GPU dedicada nos sensores."""
    g, nome = {}, None
    for s in sensores:
        if not s["hw_tipo"].startswith("Gpu"):
            continue
        nome = nome or s["hw"]
        if s["hw"] != nome:
            continue  # so a primeira GPU
        tipo, sn = s["tipo"], s["nome"].lower()
        if tipo == "Temperature" and sn in ("gpu core", "gpu temperature", "gpu vr soc") and "temp" not in g:
            g["temp"] = s["valor"]
        elif tipo == "Load" and sn == "gpu core":
            g["uso"] = s["valor"]
        elif tipo == "Power" and sn in ("gpu package", "gpu power", "gpu core") and "watts" not in g:
            g["watts"] = s["valor"]
        elif tipo == "SmallData" and sn == "gpu memory used":
            g["vram_usada"] = s["valor"]
        elif tipo == "SmallData" and sn == "gpu memory total":
            g["vram_total"] = s["valor"]
        elif tipo == "Control" and sn.startswith("gpu fan") and "fan" not in g:
            g["fan"] = s["valor"]
    if "temp" not in g or "uso" not in g:
        return None
    return {"nome": nome, "temp": g["temp"], "uso": g["uso"], "watts": g.get("watts"),
            "vram_usada": g.get("vram_usada", 0), "vram_total": g.get("vram_total", 0) or 1,
            "fan": g.get("fan")}


def read_system():
    disco = psutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\")
    mem = psutil.virtual_memory()
    return {"cpu_uso": psutil.cpu_percent(interval=None), "ram_pct": mem.percent,
            "ram_usada": mem.used / 2**30, "ram_total": mem.total / 2**30,
            "disco_pct": disco.percent, "disco_livre": disco.free / 2**30}


# ---------------------------------------------------------------- alertas
def notificar(titulo, msg):
    """Notificacao do Windows via balao da bandeja (sem dependencias extras)."""
    titulo = titulo.replace("'", "''")
    msg = msg.replace("'", "''")
    script = (
        "Add-Type -AssemblyName System.Windows.Forms;"
        "$n=New-Object System.Windows.Forms.NotifyIcon;"
        "$n.Icon=[System.Drawing.SystemIcons]::Warning;$n.Visible=$true;"
        f"$n.ShowBalloonTip(8000,'{titulo}','{msg}','Warning');"
        "Start-Sleep 9;$n.Dispose()"
    )
    subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", script],
                     creationflags=NO_WINDOW)


def reabrir_como_admin():
    """Reabre este programa elevado (o Windows mostra o UAC para o usuario confirmar)."""
    if CONGELADO:
        exe, args = sys.executable, "--reaberto"
    else:
        exe = sys.executable.replace("python.exe", "pythonw.exe")
        args = f'"{Path(__file__).resolve()}" --reaberto'
    ret = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, args, str(BASE), 1)
    return ret > 32


# ---------------------------------------------------------------- bandeja
_FONT_CACHE = {}


def _fonte(tamanho):
    if tamanho not in _FONT_CACHE:
        try:
            _FONT_CACHE[tamanho] = ImageFont.truetype("segoeuib.ttf", tamanho)
        except OSError:
            _FONT_CACHE[tamanho] = ImageFont.load_default()
    return _FONT_CACHE[tamanho]


def icone_numero(texto, cor):
    """Desenha o numero grande, com contorno escuro, num icone 64x64 transparente."""
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    tamanho = 52 if len(texto) <= 2 else 38
    f = _fonte(tamanho)
    x0, y0, x1, y1 = d.textbbox((0, 0), texto, font=f, stroke_width=3)
    pos = ((64 - (x1 - x0)) / 2 - x0, (64 - (y1 - y0)) / 2 - y0)
    d.text(pos, texto, font=f, fill=cor, stroke_width=3, stroke_fill="#000000")
    return img


class Bandeja:
    """Um icone por metrica na area de notificacao (perto do relogio)."""

    def __init__(self, ao_abrir, ao_sair, ao_apoiar=None):
        self.ao_abrir, self.ao_sair, self.ao_apoiar = ao_abrir, ao_sair, ao_apoiar
        self.icones = {}
        self.ultimos = {}  # chave -> (texto, cor, dica)

    def mostrar(self, chaves):
        for chave in list(self.icones):
            if chave not in chaves:
                self.icones.pop(chave).stop()
        for chave in chaves:
            if chave in self.icones or chave not in METRICAS:
                continue
            texto, cor, dica = self.ultimos.get(chave, ("--", no_escuro(MUTED), t(METRICAS[chave])))
            itens = [pystray.MenuItem(t("Abrir monitor"), lambda *_: self.ao_abrir(), default=True)]
            if self.ao_apoiar and apoio.opcoes():
                itens.append(pystray.MenuItem(t("Apoiar o ColdMonitor ♥"), lambda *_: self.ao_apoiar()))
            itens.append(pystray.MenuItem(t("Sair"), lambda *_: self.ao_sair()))
            menu = pystray.Menu(*itens)
            icone = pystray.Icon(f"monitor_{chave}", icone_numero(texto, cor), dica, menu)
            icone.run_detached()
            self.icones[chave] = icone

    def esconder(self):
        for icone in self.icones.values():
            icone.stop()
        self.icones.clear()

    def atualizar(self, valores):
        for chave, (texto, cor, dica) in valores.items():
            if self.ultimos.get(chave) == (texto, cor, dica):
                continue
            self.ultimos[chave] = (texto, cor, dica)
            icone = self.icones.get(chave)
            if icone:
                icone.icon = icone_numero(texto, cor)
                icone.title = dica[:127]


# ---------------------------------------------------------------- barra de tarefas
_u32 = ctypes.windll.user32
_u32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p] + [ctypes.c_int] * 4 + [ctypes.c_uint]


class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


def _rect(hwnd):
    r = _RECT()
    _u32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(r))
    return r


def _tela_cheia_em_primeiro_plano():
    """True se um jogo/video em tela cheia esta na frente (para esconder o widget)."""
    h = _u32.GetForegroundWindow()
    if not h:
        return False
    buf = ctypes.create_unicode_buffer(64)
    _u32.GetClassNameW(ctypes.c_void_p(h), buf, 64)
    if buf.value in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
        return False
    r = _rect(h)
    return (r.left <= 0 and r.top <= 0 and r.right >= _u32.GetSystemMetrics(0)
            and r.bottom >= _u32.GetSystemMetrics(1))


_NOMES_PID = {}


def _processo_da_janela(hwnd):
    """Nome do executavel dono da janela (ex.: 'pxgme.exe'), em minusculas."""
    pid = ctypes.wintypes.DWORD()
    _u32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
    if pid.value not in _NOMES_PID:
        try:
            _NOMES_PID[pid.value] = psutil.Process(pid.value).name().lower()
        except (psutil.Error, ValueError):
            return ""
    return _NOMES_PID[pid.value]


_EXES_PID = {}


def _exe_da_janela(hwnd):
    """Caminho completo do executavel dono da janela ('' se o Windows nao deixar ler)."""
    pid = ctypes.wintypes.DWORD()
    _u32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
    if pid.value not in _EXES_PID:
        try:
            _EXES_PID[pid.value] = psutil.Process(pid.value).exe()
        except (psutil.Error, ValueError, OSError):
            return ""
    return _EXES_PID[pid.value]


def _jogo_em_primeiro_plano(jogos, detectar=True):
    """hwnd do jogo na frente, ou None. Jogo = da lista, de uma pasta de jogos (detectar) ou
    qualquer app em tela cheia (com detectar, menos navegador, player de video etc.)."""
    h = _u32.GetForegroundWindow()
    if not h:
        return None
    nome = _processo_da_janela(h)
    if _tela_cheia_em_primeiro_plano() and (not detectar or idjogos.pode_ser_jogo(nome)):
        return h
    lista = {j.strip().lower() for j in jogos if j.strip()}
    if lista and nome in lista:
        return h
    return h if detectar and idjogos.em_pasta_de_jogo(_exe_da_janela(h)) else None


def _apps_com_janela():
    """Executaveis com janelas visiveis agora (para escolher o jogo nas opcoes)."""
    ignorar = {"explorer.exe", "coldmonitor.exe", "monitorsaude.exe", "python.exe", "pythonw.exe",
               "applicationframehost.exe", "textinputhost.exe", "shellexperiencehost.exe",
               "searchhost.exe", "startmenuexperiencehost.exe", "systemsettings.exe", ""}
    nomes = set()

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(h, _):
        if _u32.IsWindowVisible(h) and _u32.GetWindowTextLengthW(h) > 0:
            r = _rect(h)
            if r.right - r.left > 300 and r.bottom - r.top > 200:
                nomes.add(_processo_da_janela(h))
        return True

    _u32.EnumWindows(cb, 0)
    return sorted(nomes - ignorar)


def _area_util_da_janela(hwnd):
    """Area interna (sem barra de titulo) da janela, em coordenadas de tela, limitada ao monitor."""
    cr = _RECT()
    _u32.GetClientRect(ctypes.c_void_p(hwnd), ctypes.byref(cr))
    pt = ctypes.wintypes.POINT(0, 0)
    _u32.ClientToScreen(ctypes.c_void_p(hwnd), ctypes.byref(pt))
    mon = _monitor_da_janela(hwnd)
    return _RECT(max(pt.x, mon.left), max(pt.y, mon.top),
                 min(pt.x + cr.right, mon.right), min(pt.y + cr.bottom, mon.bottom))


class TextoVivo:
    """Linhas de texto colorido que se atualizam sem piscar.

    Os rotulos sao criados uma vez e depois so tem texto/cor trocados. Cada rotulo
    guarda a maior largura que ja precisou, entao o texto nao "pula" quando um numero
    passa de 9 para 10 (ou de 99 para 100).
    """

    def __init__(self, pai, bg, fonte):
        self.pai, self.bg = pai, bg
        self.estrutura = None
        self.pecas = []  # [[(caixa, label, largura_max_px), ...], ...]
        self.trocar_fonte(fonte)

    @staticmethod
    def modelo(texto):
        """Texto usado para medir a largura: reserva espaco para 3 digitos ("9%" ocupa o mesmo
        que "100%"); numeros com virgula, hora ou fracao ("4,5GHz", "22:31") so trocam digito por 0."""
        m = re.sub(r"(?<![\d,.:/])\d+(?![\d,.:/])", lambda d: "0" * max(3, len(d.group())), texto)
        return re.sub(r"\d", "0", m)

    def largura(self, pedacos):
        """Largura (px) que uma linha ocupa depois de desenhada."""
        return sum(self._medidor.measure(self.modelo(txt)) + 1 for txt, _ in pedacos)

    def trocar_fonte(self, fonte):
        from tkinter import font as tkfont
        self.fonte = fonte
        self._medidor = tkfont.Font(family=fonte[0], size=fonte[1])
        self.estrutura = None  # recria com a fonte nova

    def atualizar(self, linhas, colocar_linha, ao_criar=None):
        """Retorna True se o tamanho total pode ter mudado (precisa reposicionar)."""
        estrutura = [len(l) for l in linhas]
        mudou = False
        if estrutura != self.estrutura:
            for w in self.pai.winfo_children():
                w.destroy()
            self.pecas = []
            altura = self._medidor.metrics("linespace")
            for i, pedacos in enumerate(linhas):
                frame = tk.Frame(self.pai, bg=self.bg)
                colocar_linha(frame, i)
                linha = []
                for _ in pedacos:
                    # caixa de largura fixa (em pixels): o texto dentro troca sem mexer no resto
                    caixa = tk.Frame(frame, bg=self.bg, width=1, height=altura)
                    caixa.pack_propagate(False)
                    caixa.pack(side="left")
                    lb = tk.Label(caixa, bg=self.bg, bd=0, padx=0, pady=0, font=self.fonte, anchor="w")
                    lb.pack(fill="both", expand=True)
                    if ao_criar:
                        ao_criar(lb)
                        ao_criar(caixa)
                    linha.append([caixa, lb, 0, None])  # caixa, rotulo, largura, assinatura
                self.pecas.append(linha)
            self.estrutura = estrutura
            mudou = True
        for linha, pedacos in zip(self.pecas, linhas):
            for peca, (texto, cor) in zip(linha, pedacos):
                caixa, lb, larg, _ = peca
                if lb.cget("text") != texto or lb.cget("fg") != cor:
                    lb.config(text=texto, fg=cor)
                modelo = self.modelo(texto)
                assinatura = re.sub(r"\d", "", texto)
                if peca[3] != assinatura:
                    # outro item passou a ocupar este lugar: recomeca a largura
                    peca[3] = assinatura
                    larg = 0
                precisa = self._medidor.measure(modelo) + 1
                if precisa > larg or larg == 0:  # so cresce: nunca "encolhe e pula"
                    peca[2] = precisa
                    caixa.config(width=precisa)
                    mudou = True
        return mudou


_UIA = None  # AutomationElement e afins (UI Automation do .NET), carregados na primeira leitura


def _espacos_da_barra():
    """Espacos livres da barra de tarefas principal, lidos pela UI Automation.

    Retorna {"direita": (x1, x2), "esquerda": (x1, x2)} em coordenadas de tela: a direita vai
    do ultimo icone de aplicativo ate os icones do relogio; a esquerda e o maior vao antes
    disso (no Windows 11 com icones centralizados, o lado esquerdo costuma estar vazio).
    None se nao der para ler (o chamador cai no comportamento antigo).
    """
    global _UIA
    try:
        barra = _u32.FindWindowW("Shell_TrayWnd", None)
        if not barra:
            return None
        if _UIA is None:
            import clr  # pythonnet: as DLLs da UI Automation ficam no GAC do .NET Framework
            chave = ", Version=4.0.0.0, Culture=neutral, PublicKeyToken=31bf3856ad364e35"
            clr.AddReference("UIAutomationClient" + chave)
            clr.AddReference("UIAutomationTypes" + chave)
            from System import IntPtr
            from System.Windows.Automation import AutomationElement, TreeScope, Condition
            _UIA = (AutomationElement, TreeScope, Condition, IntPtr)
        AutomationElement, TreeScope, Condition, IntPtr = _UIA
        rb = _rect(barra)
        tray = _u32.FindWindowExW(barra, None, "TrayNotifyWnd", None)
        fim = _rect(tray).left if tray else rb.right - 260
        raiz = AutomationElement.FromHandle(IntPtr(barra))
        todos = raiz.FindAll(TreeScope.Descendants, Condition.TrueCondition)
        ocupado = []
        for i in range(todos.Count):
            c = todos[i].Current
            classe = c.ClassName or ""
            if classe.startswith("SystemTray") or classe in (
                    "TrayNotifyWnd", "ReBarWindow32", "MSTaskSwWClass", "MSTaskListWClass",
                    "Windows.UI.Input.InputSite.WindowClass", "Taskbar.TaskbarFrameAutomationPeer"):
                continue  # molduras que cobrem a barra toda, e o relogio
            r = c.BoundingRectangle
            if r.IsEmpty or r.Width <= 0 or r.Width >= (rb.right - rb.left) / 2:
                continue
            x1, x2 = int(r.Left), int(r.Right)
            if x2 <= rb.left or x1 >= fim:
                continue
            ocupado.append((max(x1, rb.left), min(x2, fim)))
        if not ocupado:
            return {"direita": (rb.left, fim), "esquerda": (rb.left, rb.left)}
        ocupado.sort()
        vaos, x = [], rb.left
        for x1, x2 in ocupado:
            if x1 > x:
                vaos.append((x, x1))
            x = max(x, x2)
        esquerda = max(vaos, key=lambda v: v[1] - v[0]) if vaos else (rb.left, rb.left)
        return {"direita": (x, fim), "esquerda": esquerda}
    except Exception:
        return None


class BarraTarefas:
    """Texto fixo sobre a area vazia da barra de tarefas, a esquerda dos icones do relogio.

    O Windows 11 nao permite colocar widgets dentro da barra, entao esta e uma janelinha
    sem borda, sempre no topo, posicionada em cima dela (mesma tecnica do TrafficMonitor).

    Para nao cobrir os icones dos aplicativos, mede o espaco livre e escolhe, nesta ordem:
    lado direito (texto completo, sem rotulos, so temperaturas), depois o lado esquerdo
    (mesma sequencia) e, se nada couber, avisa (ao_sem_espaco) para mostrar os icones do relogio.
    """
    CHAVE = "#202020"  # cor tornada transparente (proxima da barra escura)

    def __init__(self, root, ao_abrir, ao_menu):
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.configure(bg=self.CHAVE)
        self.win.attributes("-topmost", True)
        self.win.attributes("-transparentcolor", self.CHAVE)
        self.frame = tk.Frame(self.win, bg=self.CHAVE)
        self.frame.pack()
        # floco de neve (derrete quando algo esquenta) + linhas de texto
        self.icone = tk.Label(self.frame, bg=self.CHAVE, bd=0)
        self.icone.grid(row=0, column=0, padx=(0, 6))
        self.linhas_frame = tk.Frame(self.frame, bg=self.CHAVE)
        self.linhas_frame.grid(row=0, column=1)
        self.texto = TextoVivo(self.linhas_frame, self.CHAVE, ("Segoe UI Semibold", 9))
        self.ao_abrir, self.ao_menu = ao_abrir, ao_menu
        self.ao_sem_espaco = None   # chamado com True/False quando a faixa deixa de caber / volta a caber
        self._bind(self.icone)
        self.linhas = []
        self.variantes = []         # [completo, sem rotulos, so temperaturas]
        self.nivel = 0              # qual variante esta desenhada
        self.lado = "direita"
        self.sem_espaco = False
        self.espacos = None         # ultimo _espacos_da_barra() (lido numa thread)
        self._lendo = False
        self.margem = 12
        self.visivel = False
        self.win.withdraw()

    def _ler_espacos(self):
        """Le os espacos livres a cada 2 s, fora da thread da interface (a leitura leva ~70 ms)."""
        while True:
            if self.visivel:
                self.espacos = _espacos_da_barra()
            time.sleep(2)

    def _largura(self, linhas):
        colunas = {}
        for i, pedacos in enumerate(linhas):
            colunas[i // 2] = max(colunas.get(i // 2, 0), self.texto.largura(pedacos))
        return self.icone.winfo_reqwidth() + 6 + sum(colunas.values()) + 14 * max(0, len(colunas) - 1)

    def _escolher(self):
        """(lado, nivel) que cabe primeiro, ou None se nada couber."""
        esp = self.espacos
        if esp is None or not self.variantes:
            return "direita", 0            # sem leitura: como sempre foi
        folga = self.margem + 8
        for lado in ("direita", "esquerda"):
            x1, x2 = esp[lado]
            for nivel, linhas in enumerate(self.variantes):
                if self._largura(linhas) + folga <= x2 - x1:
                    return lado, nivel
        return None

    def _desenhar(self):
        linhas = self.variantes[min(self.nivel, len(self.variantes) - 1)] if self.variantes else []
        if linhas == self.linhas:
            return False
        self.linhas = linhas

        def colocar(frame, i):
            frame.grid(row=i % 2, column=i // 2, sticky="w", padx=(0 if i < 2 else 14, 0))
            self._bind(frame)

        return self.texto.atualizar(linhas, colocar, ao_criar=self._bind)

    def _avisar_espaco(self, sem):
        if sem != self.sem_espaco:
            self.sem_espaco = sem
            if self.ao_sem_espaco:
                self.ao_sem_espaco(sem)

    def _bind(self, w):
        w.bind("<Button-1>", lambda e: self.ao_abrir())
        w.bind("<Button-3>", lambda e: self.ao_menu(e.x_root, e.y_root))

    def mostrar(self):
        if not self._lendo:
            self._lendo = True
            threading.Thread(target=self._ler_espacos, daemon=True).start()
        if not self.visivel:
            self.visivel = True
            self.win.deiconify()
            self.manter_no_lugar()

    def esconder(self):
        self.visivel = False
        self.win.withdraw()
        self._avisar_espaco(False)

    def set_icone(self, foto):
        if self.icone.cget("image") != str(foto):
            self.icone.config(image=foto)

    def atualizar(self, variantes):
        """variantes: [completo, sem rotulos, so temperaturas]; cada uma e uma lista de linhas,
        e cada linha uma lista de pedacos (texto, cor)."""
        self.variantes = variantes
        if self._desenhar():
            self.manter_no_lugar()  # so reposiciona quando a largura muda

    def manter_no_lugar(self):
        if not self.visivel:
            return
        if _tela_cheia_em_primeiro_plano():
            self.win.withdraw()
            return
        escolha = self._escolher()
        if escolha is None:                 # nao cabe nem encolhida: icones perto do relogio
            self.win.withdraw()
            self._avisar_espaco(True)
            return
        self._avisar_espaco(False)
        self.lado, nivel = escolha
        if nivel != self.nivel:
            self.nivel = nivel
            self._desenhar()
        if self.win.state() == "withdrawn":
            self.win.deiconify()
        barra = _u32.FindWindowW("Shell_TrayWnd", None)
        if not barra:
            return
        rb = _rect(barra)
        tray = _u32.FindWindowExW(barra, None, "TrayNotifyWnd", None)
        direita = _rect(tray).left if tray else rb.right - 260
        self.win.update_idletasks()
        w, h = self.win.winfo_reqwidth(), self.win.winfo_reqheight()
        if self.lado == "esquerda" and self.espacos:
            x1, x2 = self.espacos["esquerda"]
            x = x2 - w - self.margem         # encostada nos icones, como do lado direito
        else:
            x = direita - w - self.margem
        y = rb.top + (rb.bottom - rb.top - h) // 2
        hwnd = int(self.win.wm_frame(), 16)
        # HWND_TOPMOST, sem roubar o foco: a barra de tarefas tenta ficar por cima ao ser clicada
        _u32.SetWindowPos(ctypes.c_void_p(hwnd), ctypes.c_void_p(-1), x, y, w, h, 0x0010 | 0x0040)


# ---------------------------------------------------------------- overlay em jogos
POSICOES_OVERLAY = {
    "topo-esquerda": "Topo - esquerda",
    "topo-centro": "Topo - centro",
    "topo-direita": "Topo - direita",
    "baixo-esquerda": "Embaixo - esquerda",
    "baixo-direita": "Embaixo - direita",
    "livre": "Livre (arrastada)",
}


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_ulong), ("rcMonitor", _RECT), ("rcWork", _RECT),
                ("dwFlags", ctypes.c_ulong)]


def _monitor_da_janela(hwnd):
    """Retangulo do monitor onde esta a janela (o jogo); monitor principal se nao houver."""
    _u32.MonitorFromWindow.restype = ctypes.c_void_p
    _u32.MonitorFromWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    mon = _u32.MonitorFromWindow(ctypes.c_void_p(hwnd or 0), 1)  # MONITOR_DEFAULTTOPRIMARY
    info = _MONITORINFO()
    info.cbSize = ctypes.sizeof(_MONITORINFO)
    if mon and _u32.GetMonitorInfoW(ctypes.c_void_p(mon), ctypes.byref(info)):
        return info.rcMonitor
    return _RECT(0, 0, _u32.GetSystemMetrics(0), _u32.GetSystemMetrics(1))


def _area_de_trabalho(widget):
    """Area livre (sem a barra de tarefas) do monitor onde esta a janela do widget."""
    try:
        hwnd = int(widget.winfo_toplevel().wm_frame(), 16)
        _u32.MonitorFromWindow.restype = ctypes.c_void_p
        _u32.MonitorFromWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        mon = _u32.MonitorFromWindow(ctypes.c_void_p(hwnd), 2)  # MONITOR_DEFAULTTONEAREST
        info = _MONITORINFO()
        info.cbSize = ctypes.sizeof(_MONITORINFO)
        if mon and _u32.GetMonitorInfoW(ctypes.c_void_p(mon), ctypes.byref(info)):
            w = info.rcWork
            return w.left, w.top, w.right, w.bottom
    except Exception:
        pass
    return 0, 0, widget.winfo_screenwidth(), widget.winfo_screenheight() - 48


class Overlay:
    """Faixa semitransparente sempre no topo, que deixa os cliques passarem para o jogo.

    Funciona em jogos em janela sem borda ("tela cheia em janela") e na maioria dos jogos
    em tela cheia do Windows 10/11 (otimizacoes de tela cheia). Jogos em tela cheia
    exclusiva antiga podem cobri-la.
    """
    FUNDO = "#070d17"

    def __init__(self, root):
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.configure(bg=self.FUNDO)
        self.win.attributes("-topmost", True)
        self.label_frame = tk.Frame(self.win, bg=self.FUNDO, padx=10, pady=4,
                                    highlightthickness=2, highlightbackground=self.FUNDO)
        self.label_frame.pack()
        self.icone = tk.Label(self.label_frame, bg=self.FUNDO, bd=0)
        self.icone.pack(side="left", padx=(0, 6))
        self.conteudo = tk.Frame(self.label_frame, bg=self.FUNDO)
        self.conteudo.pack(side="left")
        self.dica = tk.Label(self.win, bg="#12305a", fg="#e6f2fb", font=("Segoe UI", 9))
        self.texto = TextoVivo(self.conteudo, self.FUNDO, ("Segoe UI Semibold", 11))
        self.pedacos = None
        self.visivel = False
        self.posicao = "topo-esquerda"
        self.livre = (0.5, 0.05)
        self.tamanho = 11
        self.editando = False
        self.win.withdraw()
        self._click_through_ok = False

    def _estilo_ex(self, cliques_passam):
        hwnd = int(self.win.wm_frame(), 16)
        GWL_EXSTYLE = -20
        estilo = _u32.GetWindowLongW(ctypes.c_void_p(hwnd), GWL_EXSTYLE)
        # LAYERED | TOOLWINDOW (fora do Alt+Tab) | NOACTIVATE; TRANSPARENT = cliques passam
        estilo |= 0x80000 | 0x80 | 0x08000000
        estilo = estilo | 0x20 if cliques_passam else estilo & ~0x20
        _u32.SetWindowLongW(ctypes.c_void_p(hwnd), GWL_EXSTYLE, estilo)

    def _click_through(self):
        self._estilo_ex(True)
        self._click_through_ok = True

    def configurar(self, posicao, tamanho, opacidade, livre=None):
        self.posicao, self.tamanho = posicao, tamanho
        if livre:
            self.livre = tuple(livre)
        self.win.attributes("-alpha", opacidade)
        self.pedacos = None  # forca redesenho com a nova fonte

    def set_icone(self, foto):
        if self.icone.cget("image") != str(foto):
            self.icone.config(image=foto)

    def referencia(self):
        """Retangulo em que o overlay e posicionado: area do jogo ou monitor."""
        self.win.update_idletasks()
        w, h = self.win.winfo_reqwidth(), self.win.winfo_reqheight()
        alvo = getattr(self, "alvo", None)
        if alvo and _u32.IsWindow(ctypes.c_void_p(alvo)):
            r = _area_util_da_janela(alvo)
            if r.right - r.left >= w + 20 and r.bottom - r.top >= h + 20:
                return r
        return _monitor_da_janela(_u32.GetForegroundWindow())

    # --- modo arrastar: os cliques deixam de passar, o usuario arrasta e solta
    def editar(self, ao_soltar, texto_dica):
        self.editando = True
        self.mostrar(True)
        self._estilo_ex(False)
        self.label_frame.config(highlightbackground="#5f86a8")
        self.dica.config(text=texto_dica)
        self.dica.pack(fill="x")
        self._ao_soltar = ao_soltar
        self._marcar_arrastaveis(self.win)
        self.posicionar()

    def _marcar_arrastaveis(self, w):
        tags = w.bindtags()
        if "ArrastarOverlay" not in tags:
            w.bindtags(("ArrastarOverlay",) + tags)
        for filho in w.winfo_children():
            self._marcar_arrastaveis(filho)
        w.bind_class("ArrastarOverlay", "<ButtonPress-1>", self._ao_pressionar)
        w.bind_class("ArrastarOverlay", "<B1-Motion>", self._ao_mover)
        w.bind_class("ArrastarOverlay", "<ButtonRelease-1>", self._ao_largar)

    def _ao_pressionar(self, e):
        if self.editando:
            self._ofs = (e.x_root - self.win.winfo_rootx(), e.y_root - self.win.winfo_rooty())

    def _ao_mover(self, e):
        if self.editando and getattr(self, "_ofs", None):
            x, y = e.x_root - self._ofs[0], e.y_root - self._ofs[1]
            hwnd = int(self.win.wm_frame(), 16)
            _u32.SetWindowPos(ctypes.c_void_p(hwnd), ctypes.c_void_p(-1), x, y, 0, 0,
                              0x0001 | 0x0010 | 0x0040)  # NOSIZE | NOACTIVATE | SHOWWINDOW

    def _ao_largar(self, e):
        if not self.editando or not getattr(self, "_ofs", None):
            return
        self._ofs = None
        self.win.update_idletasks()
        x, y = self.win.winfo_rootx(), self.win.winfo_rooty()
        self.dica.pack_forget()
        self.label_frame.config(highlightbackground=self.FUNDO)
        self.win.update_idletasks()
        w, h = self.win.winfo_reqwidth(), self.win.winfo_reqheight()
        r = self.referencia()
        fx = (x - r.left) / max(1, (r.right - r.left - w))
        fy = (y - r.top) / max(1, (r.bottom - r.top - h))
        self.livre = (min(1.0, max(0.0, fx)), min(1.0, max(0.0, fy)))
        self.posicao = "livre"
        self.editando = False
        self._estilo_ex(True)
        self._ao_soltar(self.livre)
        self.posicionar()

    def atualizar(self, pedacos):
        if pedacos == self.pedacos:
            return
        self.pedacos = pedacos
        if self.texto.fonte[1] != self.tamanho:
            self.texto.trocar_fonte(("Segoe UI Semibold", self.tamanho))
        mudou = self.texto.atualizar([pedacos], lambda f, i: f.pack())
        if self.editando:
            self._marcar_arrastaveis(self.win)  # rotulos recriados tambem arrastam
        if self.visivel and mudou:
            self.posicionar()

    def mostrar(self, sim):
        if sim and not self.visivel:
            self.visivel = True
            self.win.deiconify()
            if not self._click_through_ok:
                self.win.update_idletasks()
                self._click_through()
            self.posicionar()
        elif not sim and self.visivel:
            self.visivel = False
            self.win.withdraw()

    def posicionar(self, alvo=None):
        """Coloca no canto escolhido e reafirma o topo. Com `alvo` (hwnd do jogo), usa a area
        interna da janela do jogo; senao, o monitor da janela em primeiro plano."""
        self.alvo = alvo if alvo is not None else getattr(self, "alvo", None)
        if self.editando:
            if getattr(self, "_ofs", None):
                return  # o usuario esta arrastando: nao mexer
        r = self.referencia()
        w, h = self.win.winfo_reqwidth(), self.win.winfo_reqheight()
        if self.posicao == "livre":  # posicao arrastada, em fracao da area (vale p/ qualquer tamanho)
            x = r.left + int(self.livre[0] * (r.right - r.left - w))
            y = r.top + int(self.livre[1] * (r.bottom - r.top - h))
        else:
            m = 8
            vert, horiz = self.posicao.split("-")
            x = {"esquerda": r.left + m, "centro": r.left + (r.right - r.left - w) // 2,
                 "direita": r.right - w - m}[horiz]
            y = r.top + m if vert == "topo" else r.bottom - h - m
        hwnd = int(self.win.wm_frame(), 16)
        _u32.SetWindowPos(ctypes.c_void_p(hwnd), ctypes.c_void_p(-1), x, y, w, h, 0x0010 | 0x0040)


def escutar_atalho(fila):
    """Atalhos globais (thread propria):
    Ctrl+Shift+F10 = mostra/esconde o overlay   Ctrl+Shift+F9 = arrastar o overlay."""
    mods = 0x0002 | 0x0004 | 0x4000  # CTRL | SHIFT | NOREPEAT
    atalhos = {1: (0x79, "overlay"), 2: (0x78, "arrastar")}
    registrados = {i for i, (vk, _) in atalhos.items() if _u32.RegisterHotKey(None, i, mods, vk)}
    if not registrados:
        return  # outro programa ja usa os atalhos
    msg = ctypes.wintypes.MSG()
    while _u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        if msg.message == 0x0312 and msg.wParam in registrados:  # WM_HOTKEY
            fila.put(("cmd", atalhos[msg.wParam][1]))


# ---------------------------------------------------------------- interface
def barra_titulo_escura(janela):
    """Barra de titulo no modo do tema e na cor do fundo (Windows 10 20H1+ / 11); ignora se nao suportar."""
    try:
        janela.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(janela.winfo_id())
        dwm = ctypes.windll.dwmapi
        ligado = ctypes.c_int(1 if TEMA == "escuro" else 0)
        dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(ligado), 4)  # USE_IMMERSIVE_DARK_MODE
        r, g, b = (int(BG[i:i + 2], 16) for i in (1, 3, 5))
        cor = ctypes.c_int(r | g << 8 | b << 16)
        dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(cor), 4)  # CAPTION_COLOR (Windows 11)
    except (AttributeError, OSError, tk.TclError):
        pass


def desenhar_floco(canvas, cor, derretendo=False):
    """Floco de 6 bracos com pontas em V; derretendo=True encolhe o floco e pinga uma gota."""
    import math
    canvas.delete("all")
    w, h = int(canvas["width"]), int(canvas["height"])
    r = min(w, h) * (0.36 if derretendo else 0.44)
    cx, cy = w / 2, (r + 3 if derretendo else h / 2)
    larg = max(2, round(r / 6))
    for k in range(6):
        a = math.radians(-90 + 60 * k)
        c, s = math.cos(a), math.sin(a)
        p = lambda ao_longo, lado: (cx + ao_longo * c - lado * s, cy + ao_longo * s + lado * c)
        canvas.create_line(cx, cy, *p(r, 0), fill=cor, width=larg, capstyle="round")
        for lado in (-1, 1):
            canvas.create_line(*p(r * 0.55, 0), *p(r * 0.8, lado * r * 0.25), fill=cor,
                               width=max(2, larg - 1), capstyle="round")
    if derretendo:  # gota: ponta em cima, redonda embaixo
        gy, gr = h - 7, max(3, r * 0.28)
        canvas.create_polygon(cx, gy - gr * 2.4, cx - gr, gy, cx + gr, gy, fill=cor, outline="")
        canvas.create_oval(cx - gr, gy - gr, cx + gr, gy + gr, fill=cor, outline="")


class Card(tk.Frame):
    def __init__(self, master, titulo):
        super().__init__(master, bg=CARD, padx=16, pady=10)
        self.titulo = tk.Label(self, text=t(titulo), bg=CARD, fg=MUTED, font=("Segoe UI", 10))
        self.titulo.pack(anchor="w")
        # Numeros em Bahnschrift (vem no Windows 10/11): estreita e firme, a "voz" do ColdMonitor
        self.valor = tk.Label(self, text="--", bg=CARD, fg=FG, font=("Bahnschrift SemiBold", 28))
        self.valor.pack(anchor="w")
        self.sub = tk.Label(self, text="", bg=CARD, fg=MUTED, font=("Segoe UI", 9))
        self.sub.pack(anchor="w")

    def set(self, valor, sub="", cor=FG):
        self.valor.config(text=valor, fg=cor)
        self.sub.config(text=sub)


class App:
    def __init__(self, root, evento_mostrar=None):
        self.root = root
        self.evento_mostrar = evento_mostrar
        self.cfg = load_config()
        idiomas.definir(self.cfg["idioma"], self.cfg["moeda"], arquivo_instalador=BASE / "idioma.txt")
        self.q = queue.Queue()
        self.carregar_tabela()
        self.medidor = fps.MedidorFPS(PRESENTMON)
        self.aprendiz_jogos = idjogos.Aprendiz()
        self.fps_atual = None
        self.extras, self._rede_ant = {}, None
        self._disco_ant, self._app_proc = None, None
        self.info_fixa = {}  # modelo da CPU/GPU e driver de video (lidos uma vez, em segundo plano)
        threading.Thread(target=lambda: self.info_fixa.update(ler_info_fixa()), daemon=True).start()
        threading.Thread(target=self.verificar_tabela, daemon=True).start()
        self.proc = psutil.Process()
        self.proc.cpu_percent(None)
        self.uso_proprio = ""
        self.uso_proprio_quando = 0
        self.hist_cpu = deque([None] * HIST, maxlen=HIST)
        self.hist_gpu = deque([None] * HIST, maxlen=HIST)
        self.ultimo_alerta = {"cpu": 0, "gpu": 0}
        self.ultimo_log = 0
        self.max_sessao = {"cpu": None, "gpu": None}

        root.title(f"{NOME_APP} by LuckCold")  # a barra do Windows usa uma fonte so
        icone = (Path(sys._MEIPASS) if CONGELADO else BASE) / "icone.ico"
        if icone.exists():
            try:
                root.iconbitmap(default=str(icone))  # vale tambem para as janelas filhas
            except tk.TclError:
                pass
        png = icone.with_suffix(".png")
        if png.exists():  # icone grande e nitido na barra de tarefas e no Alt+Tab
            try:
                self._icone_png = tk.PhotoImage(file=str(png))
                root.iconphoto(True, self._icone_png)
            except tk.TclError:
                pass
        root.configure(bg=BG)
        barra_titulo_escura(root)
        root.minsize(1060, 660)
        root.attributes("-topmost", self.cfg["sempre_no_topo"])

        # Barra inferior (botoes) ocupa a largura toda
        barra = self.barra_inferior = tk.Frame(root, bg=BG)
        barra.pack(side="bottom", fill="x", padx=16, pady=(0, 10))

        # Inteligencia: historico, diagnostico, energia, sessoes e tendencias
        self.hist = Historico(DADOS / "historico.db")
        self.hist.limpar_antigas()
        self.energia = Energia(self.hist, self.cfg)
        self.tela = tela.EstadoTela()  # monitor ligado/apagado e tempo sem teclado/mouse
        self.sessoes = Sessoes(self.hist, self.cfg)
        self.diag = Diagnostico(self.cfg)
        self.tend = Tendencia(self.hist)
        self.tend_cache = ([], t("Calculando..."))
        self.tend_quando = 0
        self.ultimo_diag = 0
        self.achados_mostrados = None
        self.notificados = {}

        # Coluna direita: abas Saude / Sensores / Jogos / Energia
        from tkinter import ttk
        # Faixa de "versao nova" (aparece em cima de tudo so quando houver atualizacao)
        self.nova_versao = None
        self.atualizando = False
        self._avisado = None
        self.faixa = tk.Frame(root, bg=FAIXA, padx=16, pady=8)
        self.faixa_txt = tk.Label(self.faixa, text="", bg=FAIXA, fg=FG, font=("Segoe UI Semibold", 10))
        self.faixa_txt.pack(side="left")
        botao = dict(bg=FAIXA_BTN, fg=FG, relief="flat", activebackground=FAIXA_BTN_ATIVO,
                     activeforeground=FG, padx=10, font=("Segoe UI", 9))
        self.faixa_btns = []
        for texto, cmd in (("Pular esta versão", self.pular_versao), ("Depois", self.esconder_faixa),
                           ("Novidades", self.mostrar_novidades)):
            b = tk.Button(self.faixa, text=t(texto), command=cmd, **botao)
            b.pack(side="right", padx=(6, 0))
            self.faixa_btns.append(b)
        self.btn_atualizar = tk.Button(self.faixa, text=t("Atualizar agora"), command=self.atualizar_agora,
                                       **dict(botao, bg=PRIMARIO, activebackground=PRIMARIO_ATIVO,
                                              fg=PRIMARIO_FG, activeforeground=PRIMARIO_FG,
                                              font=("Segoe UI Semibold", 9)))
        self.btn_atualizar.pack(side="right", padx=(6, 0))
        self.faixa_btns.append(self.btn_atualizar)

        direita = tk.Frame(root, bg=BG)
        direita.pack(side="right", fill="both", expand=True, padx=(0, 16), pady=(12, 8))
        self._direita = direita
        estilo = ttk.Style(root)
        estilo.theme_use("clam")
        # Abas planas: so o texto, a selecionada em gelo sobre um fundo levemente azulado
        estilo.configure("TNotebook", background=BG, borderwidth=0, tabmargins=(0, 0, 0, 0),
                         bordercolor=CARD, lightcolor=CARD, darkcolor=CARD)
        estilo.configure("TNotebook.Tab", background=BG, foreground=MUTED, padding=(16, 8),
                         borderwidth=0, lightcolor=BG, darkcolor=BG, bordercolor=BG,
                         focuscolor=BG, font=("Segoe UI", 10))
        estilo.map("TNotebook.Tab", background=[("selected", CARD), ("active", ABA_HOVER)],
                   foreground=[("selected", OK), ("active", FG)],
                   lightcolor=[("selected", CARD)], bordercolor=[("selected", CARD)],
                   font=[("selected", ("Segoe UI Semibold", 10))])
        self.abas = ttk.Notebook(direita)
        self.abas.pack(fill="both", expand=True)
        abas = {}
        self.nomes_abas = ("Saúde", "Meu PC", "Upgrades", "Sensores", "Jogos", "Energia", "Testes")
        for nome in self.nomes_abas:
            f = tk.Frame(self.abas, bg=BG, padx=4, pady=8)
            self.abas.add(f, text=t(nome))
            abas[nome] = f
        self.montar_saude(abas["Saúde"])
        self.pecas_dados = None
        self.vram_mb = None
        self.caminhos_jogos = dict(self.cfg.get("jogos_caminhos") or {})
        self.montar_meu_pc(abas["Meu PC"])
        self.aba_upgrades = abas["Upgrades"]
        self.montar_upgrades(abas["Upgrades"])
        self.abas.bind("<<NotebookTabChanged>>", self._ao_trocar_aba)
        self.montar_detalhes(abas["Sensores"])
        self.montar_jogos(abas["Jogos"])
        self.montar_energia(abas["Energia"])
        self.teste = None
        self._teste_fim_em = 0
        self.ultima_cpu_t = self.ultima_gpu_t = None
        self.montar_testes(abas["Testes"])
        root.after(2000, self.verificar_teste_interrompido)
        root.after(1500, self.boas_vindas)

        esquerda = tk.Frame(root, bg=BG, width=540)
        esquerda.pack(side="left", fill="both", pady=(0, 0))
        root = esquerda  # o resto do layout antigo vai na coluna esquerda

        grid = self.grade_cards = tk.Frame(root, bg=BG)
        grid.pack(fill="x", padx=12, pady=(12, 6))
        self.c_cpu_t = Card(grid, "CPU  •  temperatura")
        self.c_gpu_t = Card(grid, "GPU  •  temperatura")
        self.c_cpu_u = Card(grid, "CPU  •  uso")
        self.c_gpu_u = Card(grid, "GPU  •  uso")
        self.c_ram = Card(grid, "Memoria RAM")
        self.c_disco = Card(grid, "Disco do sistema")
        for i, c in enumerate([self.c_cpu_t, self.c_gpu_t, self.c_cpu_u, self.c_gpu_u, self.c_ram, self.c_disco]):
            c.grid(row=i // 2, column=i % 2, sticky="nsew", padx=4, pady=4)
        grid.columnconfigure(0, weight=1)
        grid.columnconfigure(1, weight=1)

        tk.Label(root, text=t("Temperatura - últimos 5 min"), bg=BG, fg=MUTED,
                 font=("Segoe UI", 9)).pack(anchor="w", padx=16)
        self.canvas = tk.Canvas(root, bg=CARD, height=130, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True, padx=16, pady=(2, 8))
        root = self.root

        self.status = tk.Label(barra, text=t("Iniciando..."), bg=BG, fg=MUTED, font=("Segoe UI", 9))
        self.status.pack(side="left")
        self.btn_lhm = tk.Button(barra, text=t("Abrir como admin"), command=self.on_lhm,
                                 bg=CARD, fg=FG, relief="flat", activebackground=BTN,
                                 activeforeground=FG, padx=10)
        self.btn_topo = tk.Button(barra, text=t("Fixar no topo"), command=self.toggle_topo,
                                  bg=CARD, fg=FG, relief="flat", activebackground=BTN,
                                  activeforeground=FG, padx=10)
        self.btn_topo.pack(side="right")
        tk.Button(barra, text=t("Configurações..."), command=self.config_exibicao,
                  bg=CARD, fg=FG, relief="flat", activebackground=BTN,
                  activeforeground=FG, padx=10).pack(side="right", padx=6)
        if apoio.opcoes():
            tk.Button(barra, text="♥ " + t("Apoiar"), command=self.dialogo_apoiar,
                      bg=CARD, fg=WARN, relief="flat", activebackground=BTN, activeforeground=WARN,
                      font=("Segoe UI Semibold", 9), padx=10).pack(side="right")
        if self.cfg["sempre_no_topo"]:
            self.btn_topo.config(text=t("Desafixar"))

        # Bandeja: ao minimizar, a janela some e os icones com numeros aparecem
        self.bandeja = Bandeja(ao_abrir=lambda: self.q.put(("cmd", "abrir")),
                               ao_sair=lambda: self.q.put(("cmd", "sair")),
                               ao_apoiar=lambda: self.q.put(("cmd", "apoiar")))
        self.barra_tarefas = BarraTarefas(root, ao_abrir=self.restaurar, ao_menu=self.menu_widget)
        self.barra_tarefas.ao_sem_espaco = lambda sem: self.sincronizar_bandeja()
        self.overlay = Overlay(root)
        self.overlay_oculto = False  # alternado pelo atalho Ctrl+Shift+F10
        self.overlay_expandido = False  # modo recolhido: mouse em cima expande
        self.overlay_editando = False   # modo arrastar (Ctrl+Shift+F9)
        self.rtss = rtss.RTSS()         # overlay dentro do jogo, se o RivaTuner estiver aberto
        self._rtss_visto, self._rtss_aberto = 0, False
        self._avisados_tela_cheia = set()
        self._fora_desde = 0
        self._ultimo_overlay = None
        self.root.after(150, self.loop_hover)
        # floco de neve: derrete conforme as temperaturas (0 frio, 1 perto do limite, 2 passou)
        self.nivel_calor, self.mais_quente = 0, None
        self.quadro_floco = 0
        self._fotos_floco = {}
        self.root.after(200, self.loop_floco)
        self.overlay.configurar(self.cfg["overlay_posicao"], self.cfg["overlay_tamanho"],
                                self.cfg["overlay_opacidade"], self.cfg.get("overlay_livre"))
        threading.Thread(target=escutar_atalho, args=(self.q,), daemon=True).start()
        root.bind("<Unmap>", self.on_unmap)
        root.protocol("WM_DELETE_WINDOW", self.ao_fechar_janela)
        self.aplicar_exibicao()
        self.root.after(500, self.loop_barra)

        psutil.cpu_percent(interval=None)  # primeira leitura descartada
        threading.Thread(target=self.worker, daemon=True).start()
        self.root.after(3 * 60 * 1000, self.loop_atualizacao)  # 3 min depois de abrir
        self.root.after(200, self.poll)

    # --- coleta em segundo plano
    def worker(self):
        hw = SensoresHW()
        jogo_rodando, proxima_busca = None, 0
        while True:
            try:
                cpu_temp, sensores = hw.ler()
            except Exception as e:  # nunca derrubar a coleta por causa de um sensor
                cpu_temp, sensores = (None, t("Erro no sensor: {e}", e=e)[:80]), []
            if time.time() >= proxima_busca:  # procurar jogos abertos a cada ~10 s
                proxima_busca = time.time() + 10
                lista = {j.lower() for j in self.lista_jogos()}
                detectar = self.cfg.get("detectar_jogos", True)
                proc = next((p for p in psutil.process_iter(["name", "exe"])
                             if (p.info["name"] or "").lower() in lista
                             or (detectar and idjogos.em_pasta_de_jogo(p.info.get("exe")))), None)
                jogo_rodando = proc.info["name"].lower() if proc else None
                if proc and proc.info.get("exe"):
                    # onde o jogo esta instalado (HD ou SSD?) - usado nas sugestoes de upgrade
                    self.caminhos_jogos[jogo_rodando] = proc.info["exe"]
            # GPU pelos sensores (leve); nvidia-smi so como reserva (sem admin)
            gpu = gpu_de_sensores(sensores) or read_gpu()
            dados = {"sys": read_system(), "gpu": gpu, "cpu_temp": cpu_temp,
                     "sensores": sensores, "jogo": jogo_rodando}
            self.q.put(dados)
            time.sleep(self.cfg["intervalo_s"])

    def poll(self):
        try:
            while True:
                item = self.q.get_nowait()
                if isinstance(item, tuple) and str(item[0]).startswith("atualizacao"):
                    self.tratar_atualizacao(item)
                elif isinstance(item, tuple) and item[0] == "pecas":
                    self.mostrar_pecas(item[1])
                elif isinstance(item, tuple) and item[0] == "tabela":
                    save_config(self.cfg)  # guarda a data da verificacao
                    if item[1]:
                        self.carregar_tabela()
                        self.upg_quando = 0
                        self.status.config(text=t("Tabela de desempenho atualizada ({v})", v=item[1]))
                elif isinstance(item, tuple):
                    if item[1] == "abrir":
                        self.restaurar()
                    elif item[1] == "apoiar":
                        self.restaurar()
                        self.dialogo_apoiar()
                    elif item[1] == "sair":
                        self.sair()
                        return
                    elif item[1] == "arrastar":
                        self.iniciar_arrasto()
                    elif item[1] == "overlay":
                        if self.cfg["overlay"] == "desligado":
                            self.cfg["overlay"], self.overlay_oculto = "sempre", False
                        else:
                            self.overlay_oculto = not self.overlay_oculto
                else:
                    self.atualizar(item)
        except queue.Empty:
            pass
        self.root.after(250, self.poll)

    # --- barra de tarefas / bandeja
    def aplicar_exibicao(self):
        if self.cfg["exibicao"] == "barra" and self.cfg["metricas"]:
            self.barra_tarefas.margem = self.cfg["barra_margem_direita"]
            self.barra_tarefas.mostrar()
        else:
            self.barra_tarefas.esconder()
        self.sincronizar_bandeja()

    def sincronizar_bandeja(self):
        """Icones perto do relogio: no modo "bandeja" com a janela minimizada, ou no modo "barra"
        quando a faixa nao cabe na barra de tarefas (voltam a sumir quando ela cabe de novo)."""
        met = self.cfg["metricas"]
        if self.cfg["exibicao"] == "bandeja":
            precisa = self.root.state() == "withdrawn"
        else:
            precisa = self.barra_tarefas.visivel and self.barra_tarefas.sem_espaco
        if met and precisa:
            self.bandeja.mostrar(met)
        else:
            self.bandeja.esconder()

    def loop_barra(self):
        if self.evento_mostrar and ctypes.windll.kernel32.WaitForSingleObject(self.evento_mostrar, 0) == 0:
            self.restaurar()  # outra copia do programa pediu para mostrar a janela
        self.barra_tarefas.manter_no_lugar()
        modo = self.cfg["overlay"]
        detectar = self.cfg.get("detectar_jogos", True)
        jogo = _jogo_em_primeiro_plano(self.lista_jogos(), detectar) if modo != "desligado" else None
        if detectar:  # tela cheia por 1 min (e nao e navegador/player): passa a ser jogo
            fg = _u32.GetForegroundWindow()
            cheia = fg and _tela_cheia_em_primeiro_plano()
            aprendido = self.aprendiz_jogos.observar(_processo_da_janela(fg) if cheia else None, time.time())
            if aprendido:
                self.lembrar_jogo(aprendido)
        mostrar = (not self.overlay_oculto and self.cfg["overlay_itens"] and
                   (modo == "sempre" or (modo == "jogos" and jogo)))
        if self.overlay_editando:
            mostrar = True  # arrastando: fica visivel mesmo fora do jogo
        # Com o RTSS aberto, o texto vai para dentro do jogo (funciona em tela cheia exclusiva)
        # O overlay do ColdMonitor e o padrao. So em tela cheia exclusiva (onde a janela dele nao
        # aparece por cima do jogo) o texto vai para o RivaTuner, se ele estiver aberto.
        no_rtss = False
        exclusiva = bool(mostrar and jogo and not self.overlay_editando and rtss.tela_cheia_exclusiva())
        if exclusiva and self.cfg.get("overlay_rtss", True):
            agora = time.time()
            if agora - self._rtss_visto > 3:  # confere se o RTSS esta aberto a cada 3 s
                self._rtss_visto, self._rtss_aberto = agora, self.rtss.disponivel()
            if self._rtss_aberto and self._ultimo_overlay:
                # no RTSS nao da para passar o mouse em cima: mostra sempre o texto completo
                partes = self.texto_overlay(*self._ultimo_overlay, pode_recolher=False)
                no_rtss = self.rtss.escrever(rtss.com_cores(partes))  # mesmas cores do overlay
        if not no_rtss:
            self.rtss.limpar()
            if exclusiva:
                self.avisar_tela_cheia(jogo)
        self.overlay.alvo = jogo
        self.overlay.mostrar(bool(mostrar) and not no_rtss)
        if mostrar and not no_rtss:
            self.overlay.posicionar(jogo)
        self.root.after(500, self.loop_barra)

    def avisar_tela_cheia(self, hwnd):
        """Em tela cheia exclusiva a janela do overlay nao aparece por cima do jogo: avisa uma vez
        por jogo (por execucao do programa) e explica as duas saidas."""
        nome = _processo_da_janela(hwnd) or "?"
        if nome in self._avisados_tela_cheia:
            return
        self._avisados_tela_cheia.add(nome)
        notificar(t("Overlay escondido pela tela cheia"),
                  t("{jogo} está em tela cheia exclusiva. Para ver o overlay: use \"janela sem bordas\" "
                    "nas opções de vídeo do jogo, ou abra o RivaTuner (RTSS) para o ColdMonitor "
                    "mostrar o overlay dentro do jogo.", jogo=nome.replace(".exe", "")))

    # --- floco de neve que derrete
    def calcular_calor(self, cpu_t, g):
        """0 = tudo frio, 1 = algo perto do limite, 2 = algo passou. Guarda o mais quente."""
        a = self.diag.janela[-1] if self.diag.janela else {}
        itens = [("CPU", cpu_t, self.cfg["limite_cpu"]), ("GPU", g["temp"] if g else None, self.cfg["limite_gpu"]),
                 (t("Placa-mãe"), a.get("placa_temp"), 80)]
        for d in a.get("ssds", []):
            itens.append((t("Disco"), d["temp"], d.get("alerta") or 70))
        nivel, pior, folga_pior = 0, None, None
        for nome, temp, lim in itens:
            if temp is None:
                continue
            n_item = 2 if temp >= lim else 1 if temp >= lim - 10 else 0
            folga = lim - temp
            if n_item > nivel or (n_item == nivel and n_item and folga < folga_pior):
                nivel, pior, folga_pior = n_item, (nome, temp), folga
        self.nivel_calor, self.mais_quente = nivel, pior

    def _foto_floco(self, px, nivel, quadro, ponto=False):
        chave = (px, nivel, quadro if nivel else 0, ponto)
        if chave not in self._fotos_floco:
            img = floco.imagem(px, nivel, chave[2])
            if ponto:  # bolinha verde no canto: tem versao nova
                img = img.copy()
                r = max(3, px // 6)
                ImageDraw.Draw(img).ellipse([px - 2 * r - 1, 0, px - 1, 2 * r], fill=(70, 210, 120, 255),
                                            outline=(20, 24, 30, 255))
            self._fotos_floco[chave] = ImageTk.PhotoImage(img)
        return self._fotos_floco[chave]

    def loop_floco(self):
        try:
            self.quadro_floco = (self.quadro_floco + 1) % floco.QUADROS
            nivel = self.nivel_calor
            self.barra_tarefas.set_icone(self._foto_floco(24, nivel, self.quadro_floco,
                                                          ponto=bool(self.nova_versao)))
            px = max(16, int(self.cfg.get("overlay_tamanho", 11) * 1.75))
            self.overlay.set_icone(self._foto_floco(px, nivel, self.quadro_floco))
        except tk.TclError:
            pass
        self.root.after(220, self.loop_floco)

    # --- arrastar o overlay
    def iniciar_arrasto(self):
        if self.overlay_editando:
            return
        self.overlay_editando = True
        self.overlay_oculto = False
        if self._ultimo_overlay:
            self.overlay.atualizar(self.texto_overlay(*self._ultimo_overlay))
        self.overlay.editar(self.salvar_posicao_livre, "  " + t("Arraste e solte para posicionar") + "  ")

    def salvar_posicao_livre(self, livre):
        self.cfg["overlay_posicao"] = "livre"
        self.cfg["overlay_livre"] = [round(livre[0], 4), round(livre[1], 4)]
        save_config(self.cfg)
        self.overlay_editando = False
        if self._ultimo_overlay:
            self.overlay.atualizar(self.texto_overlay(*self._ultimo_overlay))

    def loop_hover(self):
        """Modo recolhido: o overlay deixa os cliques passarem, entao nao recebe eventos de
        mouse. Por isso a posicao do cursor e conferida aqui (a cada 150 ms)."""
        try:
            if self.cfg.get("overlay_recolher") and self.overlay.visivel:
                pt = ctypes.wintypes.POINT()
                _u32.GetCursorPos(ctypes.byref(pt))
                r = _rect(int(self.overlay.win.wm_frame(), 16))
                m = 16  # folga em volta, para nao precisar mirar em cima do texto
                dentro = r.left - m <= pt.x <= r.right + m and r.top - m <= pt.y <= r.bottom + m
                agora = time.time()
                if dentro:
                    self._fora_desde = 0
                elif not self._fora_desde:
                    self._fora_desde = agora
                expandir = dentro or (self.overlay_expandido and agora - self._fora_desde < 0.8)
                if expandir != self.overlay_expandido:
                    self.overlay_expandido = expandir
                    if self._ultimo_overlay:
                        self.overlay.atualizar(self.texto_overlay(*self._ultimo_overlay))
            elif self.overlay_expandido:
                self.overlay_expandido = False
        except (tk.TclError, ValueError):
            pass
        self.root.after(150, self.loop_hover)

    def texto_overlay(self, s, g, cpu_t, pode_recolher=True):
        """Partes (texto, cor) do overlay, sempre nas cores do tema escuro (fica sobre o jogo)."""
        return [(txt, no_escuro(cor)) for txt, cor in self._texto_overlay(s, g, cpu_t, pode_recolher)]

    def _texto_overlay(self, s, g, cpu_t, pode_recolher=True):
        """Conforme o estilo:
        completo: 'FPS 180  │  CPU 71°C 12%  │  GPU 65°C 95% 170W'
        compacto: '180 FPS · 71° · 65°'     fps: '180 FPS'
        recolhido (sem o mouse em cima): '❄ 180'."""
        self._ultimo_overlay = (s, g, cpu_t)
        fps_txt = f"{self.fps_atual['fps']:.0f}" if self.fps_atual else None
        cinza, gelo, sep = "#9fb4c8", "#bfe9ff", "#2c3e56"
        if (pode_recolher and self.cfg.get("overlay_recolher") and not self.overlay_expandido
                and not self.overlay_editando):
            p = [(fps_txt, FG)] if fps_txt else []
            if self.nivel_calor >= 2 and self.mais_quente:  # recolhido, mas avisa o que passou
                nome, temp = self.mais_quente
                p += [("  " if p else "", sep), (f"{nome} {temp:.0f}°", HOT)]
            return p or [("", FG)]
        compacto = self.cfg.get("overlay_estilo") == "compacto"
        grupos = self.grupos_overlay(s, g, cpu_t, compacto)
        if not grupos:
            return [("--", cinza)]
        partes = []
        for i, grupo in enumerate(grupos):
            if i:
                partes.append(("  ·  " if compacto else "   │   ", sep))
            partes.extend(grupo)
        return partes

    def grupos_overlay(self, s, g, cpu_t, compacto=False):
        """Um grupo por componente com os itens escolhidos em overlay_itens.
        Ex. (completo): [[('FPS ', cinza), ('180', gelo)], [('CPU ', cinza), ('71°C', branco), (' 12%', branco)]]"""
        itens = set(self.cfg.get("overlay_itens", []))
        ex = self.extras
        cinza, gelo = "#9fb4c8", "#bfe9ff"
        grau = "°" if compacto else "°C"

        def cor_t(temp, lim):
            return FG if temp is None or temp < lim - 10 else (HOT if temp >= lim else WARN)

        def temp_txt(temp):
            return f"{temp:.0f}{grau}" if temp is not None else "--"

        def grupo(rotulo, valores):
            valores = [v for v in valores if v]
            if not valores:
                return None
            p = [(rotulo, cinza)] if rotulo else []
            for k, (txt, cor) in enumerate(valores):
                p.append(((" " if k else "") + txt, cor))
            return p

        def val(chave, txt, cor=FG):
            return (txt, cor) if chave in itens else None

        fps = self.fps_atual or {}
        jogo = []
        if fps.get("fps") is not None and "fps" in itens:
            jogo.append(grupo("" if compacto else "FPS ", [(f"{fps['fps']:.0f}", gelo)]
                              + ([("FPS", cinza)] if compacto else [])))
        if fps.get("fps_1low") is not None and "fps_low" in itens:
            jogo.append(grupo("LOW ", [(f"{fps['fps_1low']:.0f}", gelo)]))  # 1% low
        if not fps and "fps" in itens and itens <= {"fps", "fps_low", "hora"}:
            jogo.append(grupo("FPS ", [("--", gelo)]))  # so FPS escolhido e sem jogo medido
        if fps.get("fps") and "frametime" in itens:
            jogo.append(grupo("" if compacto else "FT ", [(f"{n(1000 / fps['fps'], 1)}ms", FG)]))
        if fps and "gargalo" in itens:  # quem segura os frames nos ultimos segundos
            limita = max(("gpu", "cpu", "trava"), key=lambda k: fps.get(k) or 0)
            txt = {"gpu": "GPU", "cpu": "CPU", "trava": t("limite de FPS")}[limita]
            jogo.append(grupo(t("Gargalo") + " ", [(txt, WARN if limita == "cpu" else FG)]))
        if "app_cpu" in itens or "app_ram" in itens:
            jogo.append(grupo("App ", [
                val("app_cpu", f"{ex['app_cpu']:.0f}%") if ex.get("app_cpu") is not None else None,
                val("app_ram", f"{n(ex['app_ram'], 1)}GB") if ex.get("app_ram") is not None else None]))
        fixa = self.info_fixa
        nucleo = ex.get("cpu_nucleo")
        disco_io = ex.get("disco_io")
        gt = g["temp"] if g else None
        gpu = g or {}
        vram = None
        if gpu.get("vram_total"):
            vram = (f"{n(gpu.get('vram_usada', 0) / 1024, 1)}/{gpu['vram_total'] / 1024:.0f}GB"
                    if not compacto else f"{n(gpu.get('vram_usada', 0) / 1024, 1)}G")
        rede = ex.get("rede")
        grupos = jogo + [
            grupo("CPU ", [
                val("cpu_nome", fixa["cpu_nome"], cinza) if fixa.get("cpu_nome") else None,
                val("cpu_temp", temp_txt(cpu_t), cor_t(cpu_t, self.cfg["limite_cpu"])),
                val("cpu_uso", f"{s['cpu_uso']:.0f}%"),
                val("cpu_nucleo", f"{'' if compacto else t('núcleo') + ' '}{nucleo:.0f}%",
                    WARN if nucleo >= 95 else FG) if nucleo is not None else None,
                val("cpu_w", f"{ex['cpu_w']:.0f}W") if ex.get("cpu_w") is not None else None,
                val("cpu_clock", f"{n(ex['cpu_clock'] / 1000, 1)}GHz") if ex.get("cpu_clock") else None]),
            grupo("GPU ", [
                val("gpu_nome", nome_curto(gpu["nome"]) if gpu.get("nome") else fixa.get("gpu_nome", ""),
                    cinza) if gpu.get("nome") or fixa.get("gpu_nome") else None,
                val("gpu_driver", f"{'' if compacto else 'driver '}{fixa['gpu_driver']}", cinza)
                if fixa.get("gpu_driver") else None,
                val("gpu_temp", temp_txt(gt), cor_t(gt, self.cfg["limite_gpu"])),
                val("gpu_hotspot", f"{'' if compacto else 'hot '}{temp_txt(ex['gpu_hotspot'])}",
                    cor_t(ex["gpu_hotspot"], self.cfg["limite_gpu"] + 15))
                if ex.get("gpu_hotspot") is not None else None,
                val("gpu_uso", f"{gpu['uso']:.0f}%") if gpu.get("uso") is not None else None,
                val("gpu_clock", f"{ex['gpu_clock']:.0f}MHz") if ex.get("gpu_clock") else None,
                val("gpu_w", f"{gpu['watts']:.0f}W") if gpu.get("watts") is not None else None,
                val("vram", ("" if compacto else "VRAM ") + vram) if vram else None,
                val("gpu_fan", f"{'' if compacto else 'fan '}{gpu['fan']:.0f}%")
                if gpu.get("fan") is not None else None]),
            grupo("RAM ", [
                val("ram", f"{s['ram_pct']:.0f}%", HOT if s["ram_pct"] > 90 else FG),
                val("ram_gb", f"{n(s['ram_usada'], 1)}GB")]),
            grupo("SSD " if compacto else t("Disco") + " ", [
                val("disco_temp", temp_txt(ex.get("disco_temp")),
                    cor_t(ex.get("disco_temp"), ex.get("disco_lim") or 70))
                if ex.get("disco_temp") is not None else None,
                val("disco_io", (f"{disco_io[0]:.0f}/{disco_io[1]:.0f}M" if compacto else
                                 t("L {l} E {e} MB/s", l=f"{disco_io[0]:.0f}", e=f"{disco_io[1]:.0f}")))
                if disco_io else None]),
            grupo("", [val("rede", f"↓{n(rede[0], 1)} ↑{n(rede[1], 1)}" + ("" if compacto else " Mbps"))
                       if rede else None]),
            grupo("", [val("hora", f"{datetime.now():%H:%M}", cinza)]),
        ]
        return [gr for gr in grupos if gr]

    def ler_extras(self, sensores):
        """Valores do overlay que nao estao em s/g: consumo e clock da CPU, disco, internet."""
        ex = {"cpu_w": None, "cpu_clock": None, "disco_temp": None, "disco_lim": None, "rede": None,
              "gpu_clock": None, "gpu_hotspot": None, "cpu_nucleo": None, "disco_io": None,
              "app_cpu": None, "app_ram": None}
        clocks, discos, gpu_hw = [], {}, None
        for x in sensores or []:
            tipo, hw, nome = x["tipo"], x["hw_tipo"], x["nome"].lower()
            if hw.startswith("Gpu"):
                gpu_hw = gpu_hw or x["hw"]
                if x["hw"] == gpu_hw:  # so a primeira GPU, como em gpu_de_sensores
                    if tipo == "Clock" and nome == "gpu core":
                        ex["gpu_clock"] = x["valor"]
                    elif tipo == "Temperature" and "hot spot" in nome:
                        ex["gpu_hotspot"] = x["valor"]
                continue
            if not hw.startswith("Cpu"):
                if hw == "Storage" and tipo == "Temperature":
                    d = discos.setdefault(x["hw"], [None, None])
                    if "warning" in nome:
                        d[1] = x["valor"]
                    elif "critical" not in nome and (d[0] is None or "composite" in nome):
                        d[0] = x["valor"]
                continue
            if tipo == "Power" and "package" in nome:
                ex["cpu_w"] = x["valor"]
            elif tipo == "Clock" and nome.startswith("core #") and x["valor"]:
                clocks.append(x["valor"])
        if clocks:
            ex["cpu_clock"] = max(clocks)
        quentes = [d for d in discos.values() if d[0] is not None]
        if quentes:
            ex["disco_temp"], ex["disco_lim"] = max(quentes, key=lambda d: d[0])
        try:
            io, agora = psutil.net_io_counters(), time.time()
            if self._rede_ant:
                (r0, e0), t0 = self._rede_ant
                dt = max(0.5, agora - t0)
                ex["rede"] = ((io.bytes_recv - r0) * 8 / 1e6 / dt, (io.bytes_sent - e0) * 8 / 1e6 / dt)
            self._rede_ant = ((io.bytes_recv, io.bytes_sent), agora)
        except (OSError, AttributeError):
            pass
        # Diagnostico: nucleo mais usado (um nucleo a 100% com o total baixo = jogo limitado
        # por uma thread), disco (travadas ao carregar) e o proprio app em primeiro plano
        try:
            ex["cpu_nucleo"] = max(psutil.cpu_percent(interval=None, percpu=True) or [0])
        except (OSError, ValueError):
            pass
        try:
            io, agora = psutil.disk_io_counters(), time.time()
            if self._disco_ant and io:
                (l0, e0), t0 = self._disco_ant
                dt = max(0.5, agora - t0)
                ex["disco_io"] = ((io.read_bytes - l0) / 2**20 / dt, (io.write_bytes - e0) / 2**20 / dt)
            if io:
                self._disco_ant = ((io.read_bytes, io.write_bytes), agora)
        except (OSError, AttributeError):
            pass
        alvo = getattr(self.overlay, "alvo", None) or _u32.GetForegroundWindow()
        try:
            pid = ctypes.wintypes.DWORD()
            _u32.GetWindowThreadProcessId(ctypes.c_void_p(alvo), ctypes.byref(pid))
            if pid.value and pid.value != os.getpid():
                if not self._app_proc or self._app_proc.pid != pid.value:
                    self._app_proc = psutil.Process(pid.value)
                    self._app_proc.cpu_percent(None)  # primeira leitura e sempre 0
                else:
                    ex["app_cpu"] = self._app_proc.cpu_percent(None) / max(1, psutil.cpu_count())
                ex["app_ram"] = self._app_proc.memory_info().rss / 2**30
        except (psutil.Error, OSError, ValueError):
            self._app_proc = None
        return ex

    def menu_widget(self, x, y):
        m = tk.Menu(self.root, tearoff=0)
        m.add_command(label=t("Abrir monitor"), command=self.restaurar)
        m.add_command(label=t("Configurações..."), command=lambda: (self.restaurar(), self.config_exibicao()))
        if apoio.opcoes():
            m.add_command(label=t("Apoiar o ColdMonitor ♥"), command=lambda: (self.restaurar(), self.dialogo_apoiar()))
        m.add_separator()
        m.add_command(label=t("Sair"), command=self.sair)
        m.tk_popup(x, y)

    def on_unmap(self, event):
        if event.widget is not self.root or self.root.state() != "iconic":
            return
        if not self.cfg["metricas"]:
            return  # minimiza normal
        self.root.withdraw()  # tira o botao da barra; o widget/icones reabrem a janela
        self.sincronizar_bandeja()

    def restaurar(self):
        self.root.deiconify()
        self.sincronizar_bandeja()
        self.root.lift()
        self.root.focus_force()

    def ao_fechar_janela(self):
        """X da janela: pergunta (ou usa a escolha lembrada) entre minimizar e fechar de vez."""
        escolha = self.cfg.get("ao_fechar", "perguntar")
        if escolha == "minimizar":
            self.root.iconify()   # on_unmap leva para a barra de tarefas ou para perto do relogio
        elif escolha == "sair":
            self.sair()
        else:
            self.dialogo_fechar()

    def dialogo_fechar(self):
        if getattr(self, "_win_fechar", None) and self._win_fechar.winfo_exists():
            self._win_fechar.lift()
            return
        win = self._win_fechar = tk.Toplevel(self.root, bg=BG, padx=20, pady=16)
        barra_titulo_escura(win)
        win.title(t("Fechar o {app}", app=NOME_APP))
        win.resizable(False, False)
        win.transient(self.root)
        if self.cfg.get("sempre_no_topo"):
            win.attributes("-topmost", True)
        tk.Label(win, text=t("Deixar o {app} rodando em segundo plano?", app=NOME_APP), bg=BG, fg=FG,
                 font=("Segoe UI Semibold", 12), anchor="w").pack(fill="x")
        if self.cfg["metricas"] and self.cfg["exibicao"] == "bandeja":
            onde = t("Para abrir de novo, clique no ícone perto do relógio.")
        elif self.cfg["metricas"]:
            onde = t("Os números continuam na barra de tarefas: clique neles para abrir de novo, ou use o botão "
                     "direito > Sair para fechar de vez.")
        else:
            onde = t("A janela fica minimizada na barra de tarefas.")
        tk.Label(win, text=t("Em segundo plano, o ColdMonitor continua de olho nas temperaturas e avisa se algo "
                             "esquentar. Fechado de vez, o monitoramento para até você abrir o app de novo.") + "\n\n" +
                 onde, bg=BG, fg=TEXTO2, font=("Segoe UI", 9), justify="left", anchor="w",
                 wraplength=440).pack(fill="x", pady=(6, 0))
        if self.teste and self.teste.rodando:
            tk.Label(win, text=t("Um teste de estabilidade está rodando. Em segundo plano ele continua; fechando de "
                                 "vez, ele é interrompido."), bg=BG, fg=WARN, font=("Segoe UI", 9),
                     justify="left", anchor="w", wraplength=440).pack(fill="x", pady=(8, 0))
        lembrar = tk.BooleanVar(value=False)
        tk.Checkbutton(win, text=t("Lembrar minha escolha (dá para mudar em Configurações)"), variable=lembrar,
                       bg=BG, fg=FG, selectcolor=CARD, activebackground=BG, activeforeground=FG,
                       font=("Segoe UI", 9)).pack(anchor="w", pady=(12, 0))

        def escolher(opcao):
            if lembrar.get():
                self.cfg["ao_fechar"] = opcao
                save_config(self.cfg)
            win.destroy()
            if opcao == "minimizar":
                self.root.iconify()
            else:
                self.sair()

        botoes = tk.Frame(win, bg=BG)
        botoes.pack(fill="x", pady=(14, 0))
        tk.Button(botoes, text=t("Deixar em segundo plano"), command=lambda: escolher("minimizar"), bg=PRIMARIO,
                  fg=PRIMARIO_FG, relief="flat", activebackground=PRIMARIO_ATIVO, activeforeground=PRIMARIO_FG,
                  font=("Segoe UI Semibold", 9), padx=14).pack(side="right")
        tk.Button(botoes, text=t("Fechar de vez"), command=lambda: escolher("sair"), bg=BTN, fg=FG, relief="flat",
                  activebackground=BTN_ATIVO, activeforeground=FG, font=("Segoe UI", 9),
                  padx=14).pack(side="right", padx=(0, 6))
        tk.Button(botoes, text=t("Cancelar"), command=win.destroy, bg=BG, fg=MUTED, relief="flat", bd=0,
                  activebackground=BG, activeforeground=FG, font=("Segoe UI", 9)).pack(side="left")
        win.bind("<Escape>", lambda e: win.destroy())
        win.update_idletasks()   # centraliza sobre a janela principal
        x = self.root.winfo_rootx() + (self.root.winfo_width() - win.winfo_reqwidth()) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - win.winfo_reqheight()) // 3
        win.geometry(f"+{max(0, x)}+{max(0, y)}")
        win.grab_set()
        win.focus_force()

    def sair(self):
        if self.teste:
            self.teste.limpar()  # nao deixa processos do teste rodando sozinhos
        self.bandeja.esconder()
        self.medidor.parar()
        try:
            self.sessoes.encerrar()  # grava a sessao de jogo em andamento
            self.energia.gravar()
        except Exception:
            pass
        self.tela.fechar()
        self.rtss.limpar()
        self.root.destroy()

    # --- analises: diagnostico, energia, sessoes, tendencia
    def analisar(self, s, g, cpu_t, d):
        a = montar_amostra(time.time(), s, g, cpu_t, d["sensores"], d["jogo"], self.fps_atual)
        # teste de estabilidade (e 1 min depois, esfriando): a carga e artificial, fica fora do historico
        # e do diagnostico (senao viraria "RAM quase cheia" ou "CPU sempre a 100%")
        em_teste = self.teste is not None or time.time() - self._teste_fim_em < 60
        if not em_teste:
            self.hist.registrar(a)
        if d["jogo"]:
            categoria = "jogos"
        elif not self.tela.ligada or self.tela.segundos_sem_uso() >= 300:
            categoria = "parado"  # tela apagada ou 5 min sem teclado/mouse
        else:
            categoria = "uso"
        kwh = self.energia.tick(a, categoria, self.tela.ligada)
        fim = self.sessoes.tick(a, d["jogo"], kwh)
        if fim:
            notificar(t("{jogo} encerrado", jogo=fim["jogo"].replace(".exe", "")), texto_sessao(fim))
            self.atualizar_jogos()
        if not em_teste:
            self.diag.adicionar(a)

        agora = time.time()
        if agora - self.ultimo_diag < 10:
            return
        if len(self.diag.janela) >= 6:  # ate juntar leituras, reavalia a cada amostra
            self.ultimo_diag = agora
        if agora - self.tend_quando > 600:  # tendencia: a cada 10 min (consulta o historico)
            self.tend_quando = agora
            try:
                self.tend_cache = self.tend.avaliar()
            except Exception as e:
                self.tend_cache = ([], t("Erro ao analisar o histórico: {e}", e=e))
            try:
                self.verificar_convite_apoio(em_jogo=bool(d["jogo"]))
            except Exception:
                pass  # o convite nunca pode atrapalhar o monitoramento
        achados = self.diag.avaliar(eh_admin()) + self.tend_cache[0]
        ok = [x for x in achados if x.nivel == "ok" and x.chave == "ok"]
        if ok and any(x.nivel in ("critico", "atencao") for x in achados):
            achados.remove(ok[0])
        self.notificar_achados(achados)
        if self.root.state() != "withdrawn":
            self.mostrar_saude(achados, self.tend_cache[1])
            self.atualizar_energia()
            self.atualizar_jogos(so_andamento=True)

    def notificar_achados(self, achados):
        """Avisa (no maximo 1x por hora cada) os problemas que nao tem alerta proprio."""
        agora = time.time()
        for x in achados:
            if x.nivel != "critico" and not x.chave.startswith("tendencia"):
                continue
            if x.chave in ("cpu_quente",):  # ja coberto pelo alerta de temperatura
                continue
            if agora - self.notificados.get(x.chave, 0) > 3600:
                self.notificados[x.chave] = agora
                notificar(x.titulo, x.acao or x.texto)

    def montar_saude(self, pai):
        # Linha de status: floco inteiro = tudo frio; floco "derretendo" (com gota) = algo a ver
        topo = tk.Frame(pai, bg=BG)
        topo.pack(fill="x", pady=(2, 12))
        self.saude_floco = tk.Canvas(topo, width=44, height=48, bg=BG, highlightthickness=0)
        self.saude_floco.pack(side="left", padx=(6, 12))
        textos = tk.Frame(topo, bg=BG)
        textos.pack(side="left", fill="x", expand=True)
        self.saude_titulo = tk.Label(textos, text=t("Analisando..."), bg=BG, fg=FG,
                                     font=("Segoe UI Semibold", 16), anchor="w")
        self.saude_titulo.pack(fill="x")
        self.saude_sub = tk.Label(textos, text="", bg=BG, fg=MUTED, font=("Segoe UI", 10),
                                  anchor="w", justify="left", wraplength=560)
        self.saude_sub.pack(fill="x")
        self.saude_estado = None
        desenhar_floco(self.saude_floco, MUTED)
        self.saude_lista = tk.Frame(pai, bg=BG)
        self.saude_lista.pack(fill="both", expand=True)
        rodape = tk.Frame(pai, bg=CARD, padx=12, pady=10)
        rodape.pack(fill="x", side="bottom", pady=(8, 0))
        tk.Label(rodape, text=t("Manutenção e tendência"), bg=CARD, fg=FG,
                 font=("Segoe UI Semibold", 10)).pack(anchor="w")
        self.tend_status = tk.Label(rodape, text="", bg=CARD, fg=MUTED, font=("Segoe UI", 9),
                                    justify="left", wraplength=440)
        self.tend_status.pack(anchor="w", pady=(2, 6))
        linha = tk.Frame(rodape, bg=CARD)
        linha.pack(fill="x")
        self.manut_info = tk.Label(linha, text="", bg=CARD, fg=MUTED, font=("Segoe UI", 9))
        self.manut_info.pack(side="left")
        estilo_btn = dict(bg=BTN, fg=FG, relief="flat", activebackground=BTN_ATIVO,
                          activeforeground=FG, padx=10)
        tk.Button(linha, text=t("Fiz manutenção"), command=self.dialogo_manutencao,
                  **estilo_btn).pack(side="right")
        tk.Button(linha, text=t("Antes e depois"), command=self.janela_antes_depois,
                  **estilo_btn).pack(side="right", padx=6)
        tk.Button(linha, text=t("Diagnóstico completo"), command=self.janela_laudo,
                  **estilo_btn).pack(side="right")
        self.atualizar_manut_info()

    def atualizar_manut_info(self):
        m = self.hist.manutencoes()
        self.manut_info.config(text=t("Última manutenção: {data}", data=idiomas.data(m[-1][0]))
                               if m else t("Nenhuma manutenção registrada"))

    ITENS_MANUTENCAO = ("Limpeza de poeira", "Pasta térmica da CPU", "Pasta térmica da GPU",
                        "Cooler novo", "Ventoinha nova", "Reorganizei os cabos / fluxo de ar")

    def dialogo_apoiar(self):
        """Janela de apoio: o app e gratis; Pix (QR + copia e cola), PayPal e Buy Me a Coffee."""
        if getattr(self, "_win_apoio", None) and self._win_apoio.winfo_exists():
            self._win_apoio.lift()
            return
        import webbrowser
        win = self._win_apoio = tk.Toplevel(self.root, bg=BG, padx=20, pady=16)
        barra_titulo_escura(win)
        win.title(t("Apoiar o ColdMonitor"))
        win.resizable(False, False)
        win.transient(self.root)
        tk.Label(win, text="♥ " + t("O ColdMonitor é grátis e vai continuar grátis."), bg=BG, fg=FG,
                 font=("Segoe UI Semibold", 12)).pack(anchor="w")
        tk.Label(win, text=t("Se ele te ajudou, um café ajuda a manter o projeto vivo: novas versões, "
                             "mais sensores e o certificado que tira o aviso do Windows na instalação."),
                 bg=BG, fg=MUTED, font=("Segoe UI", 10), wraplength=440, justify="left").pack(anchor="w", pady=(4, 10))
        self._montar_meta_apoio(win)
        aviso = tk.Label(win, text="", bg=BG, fg=OK, font=("Segoe UI", 9))
        botao = dict(bg=CARD, fg=FG, relief="flat", activebackground=BTN, activeforeground=FG,
                     font=("Segoe UI Semibold", 10), padx=14, pady=6, cursor="hand2")

        opcoes = apoio.opcoes()
        # fora do Brasil, PayPal e Buy Me a Coffee primeiro; no Brasil, o Pix primeiro
        if idiomas.atual() != "pt":
            opcoes.sort(key=lambda o: o[0] == "pix")
        for tipo, dado in opcoes:
            card = tk.Frame(win, bg=CARD, padx=14, pady=12)
            card.pack(fill="x", pady=(0, 8))
            if tipo == "pix":
                tk.Label(card, text=t("Pix (Brasil)"), bg=CARD, fg=FG,
                         font=("Segoe UI Semibold", 11)).grid(row=0, column=1, sticky="w")
                qr = tk.Label(card, bg="white", bd=0)
                qr.grid(row=0, column=0, rowspan=4, padx=(0, 14))
                dica = tk.Label(card, text="", bg=CARD, fg=MUTED, font=("Segoe UI", 9), wraplength=250,
                                justify="left")
                dica.grid(row=1, column=1, sticky="w", pady=(2, 6))
                # valores sugeridos: cada um gera um QR ja com o valor; "Outro valor" deixa livre
                chips = tk.Frame(card, bg=CARD)
                chips.grid(row=2, column=1, sticky="w", pady=(0, 8))
                escolhido = {"valor": apoio.VALOR_PADRAO, "codigo": ""}
                btns = {}
                chip = dict(relief="flat", font=("Segoe UI Semibold", 9), padx=8, pady=2, cursor="hand2")

                def escolher(valor):
                    escolhido["valor"] = valor
                    escolhido["codigo"] = apoio.pix_copia_e_cola(valor=valor)
                    self._qr_apoio = ImageTk.PhotoImage(apoio.qr_imagem(escolhido["codigo"], 150))
                    qr.config(image=self._qr_apoio)
                    for v, b in btns.items():
                        ativo = v == valor
                        b.config(bg=PRIMARIO if ativo else BTN, fg=PRIMARIO_FG if ativo else FG,
                                 activebackground=PRIMARIO_ATIVO if ativo else BTN_ATIVO)
                    dica.config(text=t("Aponte a câmera do app do banco, ou copie o código e cole em "
                                       "\"Pix copia e cola\". Você escolhe o valor.") if valor is None else
                                t("Aponte a câmera do app do banco, ou copie o código e cole em "
                                  "\"Pix copia e cola\". Valor: {v}.", v=f"R$ {valor},00"))
                    aviso.config(text="")

                for v in list(apoio.VALORES_PIX) + [None]:
                    btns[v] = tk.Button(chips, text=f"R$ {v}" if v else t("Outro valor"),
                                        command=lambda v=v: escolher(v), **chip)
                    btns[v].pack(side="left", padx=(0, 4))

                def copiar():
                    self.root.clipboard_clear()
                    self.root.clipboard_append(escolhido["codigo"])
                    aviso.config(text=t("Código Pix copiado. Cole no app do seu banco."))

                tk.Button(card, text=t("Copiar código Pix"), command=copiar,
                          **dict(botao, bg=PRIMARIO, fg=PRIMARIO_FG, activebackground=PRIMARIO_ATIVO,
                                 activeforeground=PRIMARIO_FG)).grid(row=3, column=1, sticky="w")
                escolher(apoio.VALOR_PADRAO if apoio.VALOR_PADRAO in apoio.VALORES_PIX else None)
            else:
                nome = {"paypal": "PayPal", "bmc": "Buy Me a Coffee"}[tipo]
                sub = {"paypal": t("Cartão ou saldo PayPal, de qualquer país."),
                       "bmc": t("Um café pelo cartão, de qualquer país.")}[tipo]
                info = tk.Frame(card, bg=CARD)
                info.pack(side="left", fill="x", expand=True)
                tk.Label(info, text=nome, bg=CARD, fg=FG, font=("Segoe UI Semibold", 11)).pack(anchor="w")
                tk.Label(info, text=sub, bg=CARD, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w")
                abrir = (lambda u=dado: webbrowser.open(u))
                if tipo == "paypal":
                    # a pessoa escolhe a moeda; o link so troca o currency_code
                    linha = tk.Frame(info, bg=CARD)
                    linha.pack(anchor="w", pady=(6, 0))
                    tk.Label(linha, text=t("Moeda:"), bg=CARD, fg=MUTED,
                             font=("Segoe UI", 9)).pack(side="left", padx=(0, 6))
                    moeda_pp = {"m": self.cfg.get("apoio_moeda_paypal") or
                                apoio.moeda_paypal_padrao(idiomas.atual(), idiomas.simbolo_moeda())}
                    btns_pp = {}

                    def escolher_moeda(m):
                        moeda_pp["m"] = m
                        for c, b in btns_pp.items():
                            ativo = c == m
                            b.config(bg=PRIMARIO if ativo else BTN, fg=PRIMARIO_FG if ativo else FG,
                                     activebackground=PRIMARIO_ATIVO if ativo else BTN_ATIVO)

                    for c in apoio.PAYPAL_MOEDAS:
                        btns_pp[c] = tk.Button(linha, text=c, command=lambda c=c: escolher_moeda(c),
                                               relief="flat", font=("Segoe UI Semibold", 9), padx=8, pady=2,
                                               cursor="hand2")
                        btns_pp[c].pack(side="left", padx=(0, 4))
                    escolher_moeda(moeda_pp["m"] if moeda_pp["m"] in apoio.PAYPAL_MOEDAS else "USD")

                    def abrir():
                        if self.cfg.get("apoio_moeda_paypal") != moeda_pp["m"]:
                            self.cfg["apoio_moeda_paypal"] = moeda_pp["m"]
                            save_config(self.cfg)
                        webbrowser.open(apoio.paypal_url(moeda_pp["m"]))
                tk.Button(card, text=t("Abrir"), command=abrir,
                          **dict(botao, bg=BTN, activebackground=BTN_ATIVO)).pack(side="right")
        aviso.pack(anchor="w", pady=(2, 0))
        tk.Label(win, text=t("Obrigado! Indicar o ColdMonitor para um amigo também ajuda muito."),
                 bg=BG, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w", pady=(6, 0))

    def _montar_meta_apoio(self, win):
        """Barra da meta (apoio.json no GitHub). Mostra a copia guardada e atualiza em segundo plano."""
        caixa = tk.Frame(win, bg=BG)
        caixa.pack(fill="x", pady=(0, 12))
        rotulo = tk.Label(caixa, text="", bg=BG, fg=FG, font=("Segoe UI", 9), wraplength=440, justify="left")
        barra = tk.Canvas(caixa, height=8, bg=CARD, highlightthickness=0, bd=0)

        def desenhar():
            if not caixa.winfo_exists():
                return
            r = apoio.texto_meta(self.cfg.get("apoio_meta"), idiomas.atual())
            if not r:
                return
            texto, pct = r
            rotulo.config(text=t("Meta: {meta} — {p}%", meta=texto, p=pct))
            rotulo.pack(anchor="w")
            barra.pack(fill="x", pady=(4, 0))
            barra.update_idletasks()
            largura = max(barra.winfo_width(), 440)
            barra.delete("all")
            barra.create_rectangle(0, 0, largura * pct / 100, 8, fill=WARN, width=0)

        desenhar()
        if time.time() - self.cfg.get("apoio_meta_em", 0) < apoio.META_INTERVALO:
            return
        res = {}

        def baixar():
            try:
                res["meta"] = apoio.baixar_meta()
            except Exception:
                res["erro"] = True  # sem internet ou arquivo ausente: fica a copia guardada (ou nada)

        th = threading.Thread(target=baixar, daemon=True)
        th.start()

        def conferir():
            if th.is_alive():
                win.after(200, conferir)
                return
            self.cfg["apoio_meta_em"] = time.time()
            if "meta" in res:
                self.cfg["apoio_meta"] = res["meta"]
            save_config(self.cfg)
            desenhar()
        win.after(200, conferir)

    # --- convite para apoiar (faixa no topo, no maximo 1x a cada 60 dias)
    def _dias_de_uso(self):
        if not self.cfg.get("primeiro_uso"):
            try:
                primeiro = self.hist.db.execute("SELECT MIN(ts) FROM amostras").fetchone()[0]
            except Exception:
                primeiro = None
            self.cfg["primeiro_uso"] = primeiro or time.time()
            save_config(self.cfg)
        return (time.time() - self.cfg["primeiro_uso"]) / 86400

    def _melhora_manutencao(self):
        """(ts, componente, graus) da ultima manutencao que esfriou o PC, ou None."""
        manut = self.hist.manutencoes()
        if not manut:
            return None
        ts, agora = manut[-1][0], time.time()
        if agora - ts < 86400:
            return None
        melhor = None
        for nome, ct, cw in (("CPU", "cpu_temp", "cpu_w"), ("GPU", "gpu_temp", "gpu_w")):
            try:
                dif, _ = self.tend.comparar(ct, cw, (ts - self.tend.DIAS_JANELA * 86400, ts), (ts, agora))
            except Exception:
                continue
            if dif is not None and dif < 0 and (not melhor or -dif > melhor[2]):
                melhor = (ts, nome, round(-dif))
        return melhor

    def verificar_convite_apoio(self, em_jogo):
        if self.root.state() == "withdrawn" or self.faixa.winfo_ismapped():
            return  # so com a janela aberta e sem o aviso de versao nova na frente
        motivo = apoio.convite(self.cfg, time.time(), self._dias_de_uso(), self._melhora_manutencao(), em_jogo)
        if not motivo:
            return
        if motivo[0] == "manut":
            texto = t("❄ Sua manutenção deixou a {comp} {d} °C mais fria. Se o ColdMonitor ajudou, "
                      "que tal um café?", comp=motivo[1], d=motivo[2])
            self.cfg["apoio_manut_ts"] = self.hist.manutencoes()[-1][0]
        else:
            texto = t("❄ Você usa o ColdMonitor há {d} dias. Se ele tem sido útil, que tal um café?",
                      d=motivo[1])
            self.cfg["apoio_marco_uso"] = True
        self.cfg["apoio_pedido_em"] = time.time()
        save_config(self.cfg)
        self.mostrar_convite_apoio(texto)

    def mostrar_convite_apoio(self, texto):
        if getattr(self, "faixa_apoio", None) is None:
            self.faixa_apoio = tk.Frame(self.root, bg=FAIXA, padx=16, pady=8)
            self.faixa_apoio_txt = tk.Label(self.faixa_apoio, text="", bg=FAIXA, fg=FG,
                                            font=("Segoe UI Semibold", 10))
            self.faixa_apoio_txt.pack(side="left")
            botao = dict(bg=FAIXA_BTN, fg=FG, relief="flat", activebackground=FAIXA_BTN_ATIVO,
                         activeforeground=FG, padx=10, font=("Segoe UI", 9))

            def fechar(nunca=False):
                if nunca:
                    self.cfg["apoio_nunca"] = True
                    save_config(self.cfg)
                self.faixa_apoio.pack_forget()

            tk.Button(self.faixa_apoio, text=t("Não mostrar mais"), command=lambda: fechar(True),
                      **botao).pack(side="right", padx=(6, 0))
            tk.Button(self.faixa_apoio, text=t("Agora não"), command=fechar, **botao).pack(side="right", padx=(6, 0))
            tk.Button(self.faixa_apoio, text="♥ " + t("Apoiar"), command=lambda: (fechar(), self.dialogo_apoiar()),
                      **dict(botao, bg=PRIMARIO, fg=PRIMARIO_FG, activebackground=PRIMARIO_ATIVO,
                             activeforeground=PRIMARIO_FG, font=("Segoe UI Semibold", 9))).pack(side="right")
        self.faixa_apoio_txt.config(text=texto)
        self.faixa_apoio.pack(side="top", fill="x", before=self._direita)

    def dialogo_manutencao(self):
        """Pergunta o que foi feito, para o comparativo antes x depois."""
        win = tk.Toplevel(self.root, bg=BG, padx=16, pady=12)
        barra_titulo_escura(win)
        win.title(t("Registrar manutenção"))
        win.resizable(False, False)
        win.transient(self.root)
        estilo = dict(bg=BG, fg=FG, selectcolor=CARD, activebackground=BG, activeforeground=FG,
                      font=("Segoe UI", 10))
        tk.Label(win, text=t("O que você fez hoje?"), bg=BG, fg=FG,
                 font=("Segoe UI Semibold", 10)).pack(anchor="w", pady=(0, 4))
        marcados = {}
        for item in self.ITENS_MANUTENCAO:
            v = tk.BooleanVar(value=item == "Limpeza de poeira")
            marcados[item] = v
            tk.Checkbutton(win, text=t(item), variable=v, **estilo).pack(anchor="w")
        tk.Label(win, text=t("Observação (opcional):"), bg=BG, fg=MUTED,
                 font=("Segoe UI", 9)).pack(anchor="w", pady=(8, 0))
        nota = tk.StringVar()
        tk.Entry(win, textvariable=nota, width=44, bg=CARD, fg=FG, insertbackground=FG,
                 relief="flat", font=("Segoe UI", 10)).pack(anchor="w", pady=(2, 10))

        def salvar():
            feitos = [k for k, v in marcados.items() if v.get()]
            texto = "; ".join(feitos + ([nota.get().strip()] if nota.get().strip() else []))
            self.hist.marcar_manutencao(texto)
            self.atualizar_manut_info()
            self.tend_quando = 0  # recalcula a tendencia na proxima analise
            self.status.config(text=t("Manutenção registrada: vou comparar o antes e o depois."))
            win.destroy()

        tk.Button(win, text=t("Salvar"), command=salvar, bg=CARD, fg=FG, relief="flat",
                  activebackground=BTN, activeforeground=FG, padx=14).pack(anchor="e")

    def janela_antes_depois(self):
        """Item 5: comparacao detalhada, por faixa de carga, de cada manutencao registrada."""
        from tkinter import ttk
        manuts = self.hist.manutencoes()
        win = tk.Toplevel(self.root, bg=BG, padx=16, pady=12)
        barra_titulo_escura(win)
        win.title(t("Antes e depois da manutenção"))
        win.transient(self.root)
        win.geometry("620x460")
        if not manuts:
            tk.Label(win, text=t("Nenhuma manutenção registrada ainda.\n\nDepois de limpar o PC ou "
                                 "trocar a pasta térmica, clique em \"Fiz manutenção\". Eu comparo "
                                 "as temperaturas com a mesma carga antes e depois."),
                     bg=BG, fg=FG, font=("Segoe UI", 10), justify="left", wraplength=560).pack(anchor="w")
            return
        topo = tk.Frame(win, bg=BG)
        topo.pack(fill="x")
        tk.Label(topo, text=t("Manutenção:"), bg=BG, fg=FG, font=("Segoe UI", 10)).pack(side="left")
        opcoes = [f"{idiomas.data(ts)} – {self._traduzir_nota(nota) or t('sem detalhes')}"[:70]
                  for ts, nota in reversed(manuts)]
        escolha = tk.StringVar(value=opcoes[0])
        menu = tk.OptionMenu(topo, escolha, *opcoes)
        menu.config(bg=CARD, fg=FG, activebackground=BTN, activeforeground=FG, relief="flat",
                    highlightthickness=0, font=("Segoe UI", 10))
        menu["menu"].config(bg=CARD, fg=FG)
        menu.pack(side="left", padx=6, fill="x", expand=True)
        resumo = tk.Label(win, text="", bg=BG, fg=FG, font=("Segoe UI Semibold", 11),
                          justify="left", anchor="w", wraplength=580)
        resumo.pack(fill="x", pady=(10, 6))
        cols = ("antes", "depois", "dif", "n")
        tree = ttk.Treeview(win, style="Det.Treeview", columns=cols, height=10)
        tree.heading("#0", text=t("Carga"), anchor="w")
        tree.column("#0", width=200)
        for c, titulo in zip(cols, (t("Antes"), t("Depois"), t("Diferença"), t("Leituras"))):
            tree.heading(c, text=titulo, anchor="e")
            tree.column(c, width=90, anchor="e", stretch=False)
        tree.tag_configure("melhor", foreground=OK)
        tree.tag_configure("pior", foreground=HOT)
        tree.tag_configure("grupo", foreground=DESTAQUE, font=("Segoe UI Semibold", 9))
        tree.pack(fill="both", expand=True)
        tk.Label(win, text=t("Compara a mediana de temperatura em cada faixa de consumo (W): "
                             "7 dias antes x depois da manutenção. Assim, jogar mais pesado num "
                             "dos períodos não distorce o resultado."),
                 bg=BG, fg=MUTED, font=("Segoe UI", 9), wraplength=580, justify="left").pack(
            anchor="w", pady=(6, 0))

        def mostrar(*_):
            ts = list(reversed(manuts))[opcoes.index(escolha.get())][0]
            tree.delete(*tree.get_children())
            dados = self.tend.antes_depois(ts)
            partes = []
            for comp, linhas, media in dados:
                no = tree.insert("", "end", text=comp, open=True, tags=("grupo",))
                for faixa, antes, depois, n_amostras in linhas:
                    dif = depois - antes
                    tree.insert(no, "end", text=t("{a}–{b} W", a=faixa, b=faixa + 10),
                                values=(f"{n(antes, 1)} °C", f"{n(depois, 1)} °C",
                                        f"{'+' if dif > 0 else ''}{n(dif, 1)} °C", n_amostras),
                                tags=("melhor" if dif <= -1 else "pior" if dif >= 1 else (),))
                if media is not None:
                    partes.append(t("{comp}: {dif} °C", comp=comp,
                                    dif=("+" if media > 0 else "") + n(media, 1)))
            if partes:
                resumo.config(text=t("Resultado com a mesma carga:") + "  " + "   •   ".join(partes))
            else:
                resumo.config(text=t("Ainda não há leituras suficientes antes e depois desta "
                                     "manutenção (é preciso uso com carga parecida nos dois períodos)."))

        escolha.trace_add("write", mostrar)
        mostrar()

    def _traduzir_nota(self, nota):
        return "; ".join(t(p) for p in (nota or "").split("; ") if p)

    def mostrar_saude(self, achados, status_tend):
        self.tend_status.config(text=status_tend)
        chave = [(x.nivel, x.titulo, x.texto, x.acao) for x in achados]
        if chave == self.achados_mostrados:
            return
        self.achados_mostrados = chave
        self.mostrar_status_saude(achados)
        achados = [x for x in achados if x.chave != "ok"]  # a linha de status ja diz "tudo frio"
        for w in self.saude_lista.winfo_children():
            w.destroy()
        self._cards_achados(self.saude_lista, achados, limite=6)

    def _cards_achados(self, pai, achados, limite=None, largura=430):
        """Cartoes de achados (barra colorida + titulo + texto + acao), como na aba Saude."""
        cores = {"critico": HOT, "atencao": WARN, "info": INFO, "ok": OK}
        rotulos = {"critico": t("PROBLEMA"), "atencao": t("ATENÇÃO"), "info": t("INFORMAÇÃO"),
                   "ok": "OK"}
        for x in achados[:limite]:
            card = tk.Frame(pai, bg=CARD)
            card.pack(fill="x", pady=(0, 6))
            tk.Frame(card, bg=cores[x.nivel], width=4).pack(side="left", fill="y")
            corpo = tk.Frame(card, bg=CARD, padx=12, pady=8)
            corpo.pack(side="left", fill="both", expand=True)
            topo = tk.Frame(corpo, bg=CARD)
            topo.pack(fill="x")
            tk.Label(topo, text=x.titulo, bg=CARD, fg=FG,
                     font=("Segoe UI Semibold", 10)).pack(side="left")
            tk.Label(topo, text=rotulos[x.nivel], bg=CARD, fg=cores[x.nivel],
                     font=("Segoe UI Semibold", 8)).pack(side="right")
            tk.Label(corpo, text=x.texto, bg=CARD, fg=TEXTO2, font=("Segoe UI", 9),
                     justify="left", wraplength=largura).pack(anchor="w", pady=(2, 0))
            if x.acao:
                tk.Label(corpo, text="→ " + x.acao, bg=CARD, fg=MUTED, font=("Segoe UI", 9),
                         justify="left", wraplength=largura).pack(anchor="w", pady=(3, 0))

    def janela_laudo(self):
        """Diagnostico completo: ultimos 14 dias de historico -> causa provavel + prompt para IA."""
        from tkinter import ttk
        if getattr(self, "_win_laudo", None) and self._win_laudo.winfo_exists():
            self._win_laudo.destroy()  # reabre com dados novos
        win = self._win_laudo = tk.Toplevel(self.root, bg=BG, padx=16, pady=12)
        barra_titulo_escura(win)
        win.title(t("Diagnóstico completo"))
        win.transient(self.root)
        win.geometry("660x600")
        m = laudo.medir(self.hist, self.cfg)
        ao_vivo = self.diag.janela[-1].get("placa_temp") if self.diag.janela else None
        manuais = self.cfg.get("pecas_manuais") or {}
        achados = laudo.concluir(m, manuais, ao_vivo)
        tk.Label(win, text=t("Últimos {d} dias: {h} h de jogo, {n} leituras", d=m["dias"],
                             h=n(m["horas_jogo"], 1), n=f"{m['amostras']:,}".replace(",", ".")),
                 bg=BG, fg=MUTED, font=("Segoe UI", 10), anchor="w").pack(fill="x", pady=(0, 8))
        # bloco do prompt (embaixo, fixo)
        bloco = tk.Frame(win, bg=CARD, padx=12, pady=10)
        bloco.pack(fill="x", side="bottom", pady=(8, 0))
        tk.Label(bloco, text=t("Quer uma segunda opinião?"), bg=CARD, fg=FG,
                 font=("Segoe UI Semibold", 10)).pack(anchor="w")
        aviso = tk.Label(bloco, text=t("Copia um texto pronto, em inglês, com as peças e as medidas para "
                                       "você colar numa IA."), bg=CARD, fg=TEXTO2, font=("Segoe UI", 9),
                         justify="left", wraplength=600)
        aviso.pack(anchor="w", pady=(2, 6))
        linha = tk.Frame(bloco, bg=CARD)
        linha.pack(fill="x")

        def copiar():
            texto = laudo.prompt_ia(m, achados, self.pecas_dados, manuais, idiomas.atual())
            self.root.clipboard_clear()
            self.root.clipboard_append(texto)
            aviso.config(text=t("Copiado! Cole no ChatGPT, Claude ou outra IA."), fg=OK)

        tk.Button(linha, text=t("Copiar prompt para IA"), command=copiar, bg=BTN, fg=FG, relief="flat",
                  activebackground=BTN_ATIVO, activeforeground=FG, padx=10).pack(side="left")
        tk.Label(bloco, text=t("O texto leva peças, temperaturas e nomes dos jogos. Não leva seu nome, "
                               "pastas nem e-mail."), bg=CARD, fg=MUTED, font=("Segoe UI", 8),
                 justify="left", wraplength=600).pack(anchor="w", pady=(6, 0))
        # achados (area rolavel)
        caixa = tk.Frame(win, bg=BG)
        caixa.pack(fill="both", expand=True)
        canvas = tk.Canvas(caixa, bg=BG, highlightthickness=0)
        sb = ttk.Scrollbar(caixa, orient="vertical", command=canvas.yview)
        corpo = tk.Frame(canvas, bg=BG)
        janela = canvas.create_window((0, 0), window=corpo, anchor="nw")
        corpo.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(janela, width=e.width))
        canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        rolar = lambda e: canvas.yview_scroll(int(-e.delta / 120), "units")
        canvas.bind("<Enter>", lambda e: canvas.bind_all("<MouseWheel>", rolar))
        canvas.bind("<Leave>", lambda e: canvas.unbind_all("<MouseWheel>"))
        self._cards_achados(corpo, achados, largura=560)

    def mostrar_status_saude(self, achados):
        problemas = [x for x in achados if x.nivel in ("critico", "atencao")]
        if any(x.nivel == "critico" for x in problemas):
            estado, cor, titulo = "critico", HOT, t("Precisa de atenção")
        elif problemas:
            estado, cor, titulo = "atencao", WARN, t("Vale dar uma olhada")
        else:
            estado, cor, titulo = "ok", OK, t("Tudo frio")
        if not problemas:
            sub = t("Temperaturas, memória e disco em níveis normais. Nada a fazer.")
        elif len(problemas) == 1:
            sub = problemas[0].titulo
        else:
            sub = t("{titulo} e mais {n} ponto(s) abaixo", titulo=problemas[0].titulo,
                    n=len(problemas) - 1)
        self.saude_titulo.config(text=titulo, fg=cor if estado != "ok" else FG)
        self.saude_sub.config(text=sub)
        if estado != self.saude_estado:
            self.saude_estado = estado
            desenhar_floco(self.saude_floco, cor, derretendo=estado != "ok")

    # --- aba "Meu PC": inventario das pecas
    def montar_meu_pc(self, pai):
        from tkinter import ttk
        estilo_btn = dict(bg=BTN, fg=FG, relief="flat", activebackground=BTN_ATIVO,
                          activeforeground=FG, padx=10)
        topo = tk.Frame(pai, bg=BG)
        topo.pack(fill="x")
        tk.Label(topo, text=t("Peças do seu PC"), bg=BG, fg=FG,
                 font=("Segoe UI Semibold", 11)).pack(side="left")
        tk.Button(topo, text=t("Atualizar"), command=self.coletar_pecas, **estilo_btn).pack(side="right")
        tk.Button(topo, text=t("Copiar resumo"), command=self.copiar_resumo,
                  **estilo_btn).pack(side="right", padx=6)
        self.pecas_dicas = tk.Frame(pai, bg=BG)
        self.pecas_dicas.pack(fill="x", pady=(6, 0))

        # tabela (montada antes dos campos manuais, mas empacotada depois para ficar no meio)
        manuais = tk.Frame(pai, bg=CARD, padx=12, pady=8)
        manuais.pack(fill="x", side="bottom", pady=(6, 0))
        caixa = tk.Frame(pai, bg=CARD)
        caixa.pack(fill="both", expand=True, pady=(6, 0))
        self.tree_pecas = ttk.Treeview(caixa, style="Det.Treeview", columns=("det",), show="tree")
        self.tree_pecas.column("#0", width=170, stretch=False)
        self.tree_pecas.column("det", width=360)
        self.tree_pecas.tag_configure("grupo", foreground=DESTAQUE, font=("Segoe UI Semibold", 9))
        sb = ttk.Scrollbar(caixa, orient="vertical", command=self.tree_pecas.yview)
        self.tree_pecas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.tree_pecas.pack(side="left", fill="both", expand=True)
        self.tree_pecas.insert("", "end", text=t("Lendo as peças do PC..."))

        tk.Label(manuais, text=t("Peças que o Windows não identifica (opcional):"), bg=CARD, fg=MUTED,
                 font=("Segoe UI", 9)).grid(row=0, column=0, columnspan=4, sticky="w")
        self.manuais_vars = {}
        valores = self.cfg.get("pecas_manuais") or {}
        for col, (chave, rotulo) in enumerate((("fonte", "Fonte"), ("cooler", "Cooler"),
                                               ("gabinete", "Gabinete"))):
            tk.Label(manuais, text=t(rotulo), bg=CARD, fg=FG, font=("Segoe UI", 9)).grid(
                row=1, column=col, sticky="w", padx=(0, 8))
            v = tk.StringVar(value=valores.get(chave, ""))
            tk.Entry(manuais, textvariable=v, width=16, bg=BTN, fg=FG, insertbackground=FG,
                     relief="flat", font=("Segoe UI", 10)).grid(row=2, column=col, sticky="w", padx=(0, 8))
            self.manuais_vars[chave] = v
        tk.Button(manuais, text=t("Salvar"), command=self.salvar_manuais,
                  **estilo_btn).grid(row=2, column=3, sticky="e")
        self.coletar_pecas()

    # --- tabela de desempenho (fase 1: fora do codigo, atualizavel)
    def carregar_tabela(self):
        try:
            d, origem = tabela.carregar(BENCH_EMBUTIDA, BENCH_BAIXADA)
            upgrades.usar_tabela(d, origem)
        except RuntimeError:
            pass  # fica com a tabela padrao do codigo

    def verificar_tabela(self):
        """Thread: uma vez por semana busca benchmarks.json novo no endereco configurado."""
        url = (self.cfg.get("url_tabela") or "").strip()
        if not url or not tabela.precisa_verificar(self.cfg.get("benchmarks_verificado_em")):
            return
        try:
            nova = tabela.atualizar(url, BENCH_BAIXADA, upgrades.VERSAO_TABELA)
            self.cfg["benchmarks_verificado_em"] = time.time()
            self.q.put(("tabela", nova))  # nova = None: ja estava na versao mais recente
        except Exception:
            pass  # sem internet / arquivo invalido: tenta de novo na proxima abertura

    # --- versao nova do ColdMonitor
    def loop_atualizacao(self):
        """Confere uma vez por dia (o laco roda de hora em hora so para ver se ja deu um dia)."""
        if (self.cfg.get("verificar_atualizacao", True) and not self.atualizando
                and atualizacao.precisa_verificar(self.cfg.get("atualizacao_verificada_em"))):
            threading.Thread(target=self.procurar_atualizacao, daemon=True).start()
        self.root.after(3600 * 1000, self.loop_atualizacao)

    def procurar_atualizacao(self, manual=False):
        """Thread. manual=True: a pessoa clicou em "Procurar atualização agora"."""
        try:
            info = atualizacao.verificar(VERSAO)
            self.cfg["atualizacao_verificada_em"] = time.time()
            self.q.put(("atualizacao", info, manual))
        except Exception as e:
            if manual:
                self.q.put(("atualizacao_erro", str(e)[:120], True))

    def tratar_atualizacao(self, item):
        tipo = item[0]
        if tipo == "atualizacao":
            _, info, manual = item
            save_config(self.cfg)  # guarda a data da verificacao
            if not info:
                if manual:
                    self._msg_atualizacao(t("Você já está na versão mais recente ({v}).", v=VERSAO))
                return
            if info["versao"] == self.cfg.get("atualizacao_pulada") and not manual:
                return
            self.nova_versao = info
            self.mostrar_faixa()
            if self._avisado != info["versao"]:
                self._avisado = info["versao"]
                notificar(t("{app} {v} disponível", app=NOME_APP, v=info["versao"]),
                          t("Abra o {app} e clique em Atualizar agora.", app=NOME_APP))
        elif tipo == "atualizacao_prog":
            self.faixa_txt.config(text=t("Baixando o {app} {v}... {p}%", app=NOME_APP,
                                         v=self.nova_versao["versao"], p=f"{item[1] * 100:.0f}"))
        elif tipo == "atualizacao_erro":
            self.atualizando = False
            for b in self.faixa_btns:
                b.config(state="normal")
            if self.nova_versao:
                self.mostrar_faixa()
            self._msg_atualizacao(t("Não foi possível atualizar: {e}", e=item[1]), erro=True)
        elif tipo == "atualizacao_pronta":
            self.faixa_txt.config(text=t("Instalando... o {app} vai fechar e abrir de novo.", app=NOME_APP))
            self.root.update_idletasks()
            try:
                atualizacao.instalar(item[1], idiomas._atual)
            except OSError as e:
                self.q.put(("atualizacao_erro", str(e)[:120], True))
                return
            self.root.after(800, self.sair)

    def _msg_atualizacao(self, texto, erro=False):
        from tkinter import messagebox
        (messagebox.showwarning if erro else messagebox.showinfo)(NOME_APP, texto, parent=self.root)

    def mostrar_faixa(self):
        info = self.nova_versao
        self.faixa_txt.config(text=t("❄ Versão nova disponível: {app} {v} (você tem a {atual})",
                                     app=NOME_APP, v=info["versao"], atual=VERSAO))
        if not self.faixa.winfo_ismapped():
            self.faixa.pack(side="top", fill="x", before=self._direita)

    def esconder_faixa(self):
        self.faixa.pack_forget()

    def pular_versao(self):
        if self.nova_versao:
            self.cfg["atualizacao_pulada"] = self.nova_versao["versao"]
            save_config(self.cfg)
        self.nova_versao = None
        self.esconder_faixa()

    def mostrar_novidades(self):
        info = self.nova_versao
        if not info:
            return
        win = tk.Toplevel(self.root, bg=BG, padx=16, pady=12)
        barra_titulo_escura(win)
        win.title(t("Novidades do {app} {v}", app=NOME_APP, v=info["versao"]))
        win.transient(self.root)
        caixa = tk.Text(win, width=78, height=24, bg=CARD, fg=FG, relief="flat", wrap="word",
                        font=("Segoe UI", 10), padx=10, pady=8)
        # notas em Markdown do GitHub, sem os simbolos de formatacao
        notas = re.sub(r"\*\*|`", "", info["notas"]) or (
            t("Veja o que mudou nesta versão na página do GitHub:\n{url}", url=info["pagina"])
            if info.get("pagina") else t("(sem notas)"))
        caixa.insert("1.0", notas)
        caixa.config(state="disabled")
        caixa.pack(fill="both", expand=True)
        linha = tk.Frame(win, bg=BG)
        linha.pack(fill="x", pady=(8, 0))
        tk.Button(linha, text=t("Atualizar agora"), command=lambda: (win.destroy(), self.atualizar_agora()),
                  bg=PRIMARIO, fg=PRIMARIO_FG, relief="flat", activebackground=PRIMARIO_ATIVO, activeforeground=PRIMARIO_FG,
                  padx=12).pack(side="right")
        tk.Button(linha, text=t("Fechar"), command=win.destroy, bg=CARD, fg=FG, relief="flat",
                  activebackground=BTN, activeforeground=FG, padx=12).pack(side="right", padx=6)

    def atualizar_agora(self):
        if self.atualizando or not self.nova_versao:
            return
        self.atualizando = True
        for b in self.faixa_btns:
            b.config(state="disabled")
        info = self.nova_versao
        self.q.put(("atualizacao_prog", 0.0))

        def baixar():
            try:
                caminho = atualizacao.baixar(info, VERSAO,
                                             progresso=lambda f: self.q.put(("atualizacao_prog", f)))
                self.q.put(("atualizacao_pronta", caminho))
            except Exception as e:
                self.q.put(("atualizacao_erro", str(e)[:120], True))

        threading.Thread(target=baixar, daemon=True).start()

    # --- aba "Upgrades": gargalo pelo historico + sugestoes
    def montar_upgrades(self, pai):
        estilo_btn = dict(bg=BTN, fg=FG, relief="flat", activebackground=BTN_ATIVO,
                          activeforeground=FG, padx=10)
        topo = tk.Frame(pai, bg=BG)
        topo.pack(fill="x")
        tk.Label(topo, text=t("Próximos upgrades"), bg=BG, fg=FG,
                 font=("Segoe UI Semibold", 11)).pack(side="left")
        tk.Button(topo, text=t("Recalcular"), command=self.atualizar_upgrades,
                  **estilo_btn).pack(side="right")
        self.upg_base = tk.Label(pai, text="", bg=BG, fg=MUTED, font=("Segoe UI", 9), anchor="w")
        self.upg_base.pack(fill="x")
        # area rolavel (canvas + frame interno)
        caixa = tk.Frame(pai, bg=BG)
        caixa.pack(fill="both", expand=True, pady=(6, 0))
        canvas = tk.Canvas(caixa, bg=BG, highlightthickness=0)
        from tkinter import ttk
        sb = ttk.Scrollbar(caixa, orient="vertical", command=canvas.yview)
        self.upg_corpo = tk.Frame(canvas, bg=BG)
        janela = canvas.create_window((0, 0), window=self.upg_corpo, anchor="nw")
        self.upg_corpo.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(janela, width=e.width))
        canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        rolar = lambda e: canvas.yview_scroll(int(-e.delta / 120), "units")
        canvas.bind("<Enter>", lambda e: canvas.bind_all("<MouseWheel>", rolar))
        canvas.bind("<Leave>", lambda e: canvas.unbind_all("<MouseWheel>"))
        tk.Label(pai, text=t("Índices de desempenho aproximados (média de jogos em 1080p). Servem para "
                             "comparar, não prometem FPS exato. Preços: o botão abre uma busca na internet."),
                 bg=BG, fg=APAGADO, font=("Segoe UI", 9), wraplength=560, justify="left").pack(
            anchor="w", pady=(4, 0))
        self.upg_quando = 0

    def _ao_trocar_aba(self, _e=None):
        if self.abas.select() == str(self.aba_upgrades) and time.time() - self.upg_quando > 60:
            self.atualizar_upgrades()

    def atualizar_upgrades(self):
        import webbrowser
        from urllib.parse import quote
        self.upg_quando = time.time()
        if self.caminhos_jogos != (self.cfg.get("jogos_caminhos") or {}):
            self.cfg["jogos_caminhos"] = dict(self.caminhos_jogos)
            save_config(self.cfg)
        ultima = self.diag.janela[-1] if self.diag.janela else None
        try:
            recs, gs, avisos = upgrades.recomendar(self.hist, self.pecas_dados, self.cfg, ultima,
                                                   self.caminhos_jogos)
        except Exception as e:
            recs, gs, avisos = [], [], [t("Erro ao analisar o histórico: {e}", e=e)]
        horas = sum(g["horas"] for g in gs)
        origem = t("atualizada pela internet") if upgrades.ORIGEM_TABELA == "atualizada" else t("embutida")
        self.upg_base.config(text=t("Baseado em {h} h de jogo nos últimos 30 dias  •  tabela de "
                                    "desempenho {v}", h=n(horas, 1), v=upgrades.VERSAO_TABELA)
                             + f" ({origem})")
        corpo = self.upg_corpo
        for w in corpo.winfo_children():
            w.destroy()
        estilo_btn = dict(bg=BTN, fg=FG, relief="flat", activebackground=BTN_ATIVO,
                          activeforeground=FG, padx=8, font=("Segoe UI", 9))
        if not recs:
            card = tk.Frame(corpo, bg=CARD, padx=12, pady=8)
            card.pack(fill="x", pady=(0, 6))
            tk.Label(card, text=t("Nenhum upgrade necessário agora"), bg=CARD, fg=OK,
                     font=("Segoe UI Semibold", 10)).pack(anchor="w")
            tk.Label(card, text=t("Pelo que vi até aqui, nenhuma peça está segurando o seu PC."),
                     bg=CARD, fg=TEXTO2, font=("Segoe UI", 9)).pack(anchor="w")
        for i, r in enumerate(recs, 1):
            card = tk.Frame(corpo, bg=CARD)
            card.pack(fill="x", pady=(0, 6))
            tk.Label(card, text=str(i), bg=BTN, fg=DESTAQUE, width=3,
                     font=("Segoe UI Semibold", 14)).pack(side="left", fill="y")
            c = tk.Frame(card, bg=CARD, padx=12, pady=8)
            c.pack(side="left", fill="both", expand=True)
            tk.Label(c, text=r.titulo, bg=CARD, fg=FG, font=("Segoe UI Semibold", 10)).pack(anchor="w")
            tk.Label(c, text=r.motivo, bg=CARD, fg=TEXTO2, font=("Segoe UI", 9), justify="left",
                     wraplength=470).pack(anchor="w", pady=(2, 4))
            for o in r.opcoes:
                linha = tk.Frame(c, bg=CARD)
                linha.pack(fill="x", pady=1)
                tk.Label(linha, text="•  " + o.nome, bg=CARD, fg=FG, font=("Segoe UI", 9)).pack(side="left")
                extra = []
                if o.ganho is not None:
                    extra.append(t("+{p}% de desempenho", p=f"{o.ganho * 100:.0f}"))
                if o.nota:
                    extra.append(o.nota)
                if extra:
                    tk.Label(linha, text="  " + "  •  ".join(extra), bg=CARD, fg=MUTED,
                             font=("Segoe UI", 9)).pack(side="left")
                if o.busca:
                    url = "https://www.google.com/search?tbm=shop&q=" + quote(o.busca)
                    tk.Button(linha, text=t("Ver preços"), command=lambda u=url: webbrowser.open(u),
                              **estilo_btn).pack(side="right")
        for a in avisos:
            card = tk.Frame(corpo, bg=CARD)
            card.pack(fill="x", pady=(0, 6))
            tk.Frame(card, bg=INFO, width=4).pack(side="left", fill="y")
            tk.Label(card, text=a, bg=CARD, fg=TEXTO2, font=("Segoe UI", 9), justify="left",
                     wraplength=490, padx=10, pady=6).pack(side="left", anchor="w")
        if gs:
            tk.Label(corpo, text=t("Quem limita cada jogo (últimos 30 dias)"), bg=BG, fg=FG,
                     font=("Segoe UI Semibold", 10)).pack(anchor="w", pady=(6, 2))
            tabela = tk.Frame(corpo, bg=CARD, padx=10, pady=6)
            tabela.pack(fill="x")
            cab = (t("Jogo"), t("Horas"), t("FPS médio"), t("GPU no limite"), t("CPU no limite"),
                   t("Folga"), t("RAM máx."))
            for col, txt in enumerate(cab):
                tk.Label(tabela, text=txt, bg=CARD, fg=MUTED, font=("Segoe UI", 9)).grid(
                    row=0, column=col, sticky="w", padx=(0, 12))
            for lin, g in enumerate(gs[:8], 1):
                nome = t("Uso pesado (fora da lista)") if g["jogo"] == "*" else g["jogo"].replace(".exe", "")
                vals = (nome, n(g["horas"], 1), f"{g['fps']:.0f}" if g["fps"] else "--",
                        f"{g['gpu'] * 100:.0f}%", f"{g['cpu'] * 100:.0f}%",
                        f"{g['trava'] * 100:.0f}%" if g["medido"] else "--", f"{g['ram_max']:.0f}%")
                for col, txt in enumerate(vals):
                    tk.Label(tabela, text=txt, bg=CARD, fg=FG, font=("Segoe UI", 9)).grid(
                        row=lin, column=col, sticky="w", padx=(0, 14))

    def coletar_pecas(self):
        """Inventario numa thread (leva alguns segundos); resultado volta pela fila."""
        threading.Thread(target=lambda: self.q.put(("pecas", pecas.coletar())), daemon=True).start()

    def mostrar_pecas(self, d):
        self.pecas_dados = d
        self.upg_quando = 0  # recalcula os upgrades com as pecas conhecidas
        tv = self.tree_pecas
        tv.delete(*tv.get_children())
        for w in self.pecas_dicas.winfo_children():
            w.destroy()
        if "erro" in d:
            tv.insert("", "end", text=t("Não foi possível ler as peças: {e}", e=d["erro"])[:120])
            return
        for grupo, itens in pecas.linhas(d, self.vram_mb):
            no = tv.insert("", "end", text=grupo, open=True, tags=("grupo",))
            for item, detalhe in itens:
                tv.insert(no, "end", text=item, values=(detalhe,))
        cores = {"critico": HOT, "atencao": WARN, "info": INFO, "ok": OK}
        for nivel, titulo, texto in pecas.dicas(d)[:3]:
            card = tk.Frame(self.pecas_dicas, bg=CARD)
            card.pack(fill="x", pady=(0, 4))
            tk.Frame(card, bg=cores[nivel], width=4).pack(side="left", fill="y")
            corpo = tk.Frame(card, bg=CARD, padx=10, pady=5)
            corpo.pack(side="left", fill="both", expand=True)
            tk.Label(corpo, text=titulo, bg=CARD, fg=FG, font=("Segoe UI Semibold", 9)).pack(anchor="w")
            tk.Label(corpo, text=texto, bg=CARD, fg=TEXTO2, font=("Segoe UI", 9), justify="left",
                     wraplength=440).pack(anchor="w")

    def salvar_manuais(self):
        self.cfg["pecas_manuais"] = {k: v.get().strip() for k, v in self.manuais_vars.items()}
        save_config(self.cfg)
        self.status.config(text=t("Peças salvas"))

    def copiar_resumo(self):
        if not self.pecas_dados or "erro" in self.pecas_dados:
            self.status.config(text=t("Aguarde: ainda lendo as peças do PC"))
            return
        manuais = {k: v.get().strip() for k, v in self.manuais_vars.items()}
        texto = pecas.resumo(self.pecas_dados, manuais, self.vram_mb)
        self.root.clipboard_clear()
        self.root.clipboard_append(texto)
        self.status.config(text=t("Resumo copiado: cole com Ctrl+V no Discord, fórum ou anúncio"))

    def montar_jogos(self, pai):
        from tkinter import ttk
        self.jogo_atual = tk.Label(pai, text="", bg=BG, fg=FG, font=("Segoe UI Semibold", 10),
                                   anchor="w", justify="left")
        self.jogo_atual.pack(fill="x")
        tk.Label(pai, text=t("Cada vez que um jogo da lista (Configurações...) fecha, a sessão "
                             "aparece aqui."),
                 bg=BG, fg=MUTED, font=("Segoe UI", 9), anchor="w").pack(fill="x", pady=(0, 6))
        cols = ("data", "dur", "fps", "cpu", "gpu", "custo")
        self.tree_jogos = ttk.Treeview(pai, style="Det.Treeview", columns=cols)
        self.tree_jogos.heading("#0", text=t("Jogo"), anchor="w")
        self.tree_jogos.column("#0", width=110)
        for c, titulo, w in (("data", "Início", 95), ("dur", "Duração", 60), ("fps", "FPS médio", 70),
                             ("cpu", "CPU máx.", 65), ("gpu", "GPU máx.", 65), ("custo", "Custo", 65)):
            self.tree_jogos.heading(c, text=t(titulo), anchor="e")
            self.tree_jogos.column(c, width=w, anchor="e", stretch=False)
        self.tree_jogos.pack(fill="both", expand=True)
        self.atualizar_jogos()

    def atualizar_jogos(self, so_andamento=False):
        s = self.sessoes.atual
        if s:
            mins = int((time.time() - s["inicio"]) // 60)
            custo = s["kwh"] * self.cfg["tarifa_kwh"]
            texto = "🎮  " + t("Jogando {jogo} há {min} min  •  {custo} até agora",
                               jogo=s["jogo"].replace(".exe", ""), min=mins, custo=moeda(custo))
            if self.fps_atual:
                texto += f"  •  {self.fps_atual['fps']:.0f} FPS"
            self.jogo_atual.config(text=texto, fg=OK)
        else:
            self.jogo_atual.config(text=t("Nenhum jogo da lista aberto agora"), fg=MUTED)
        if so_andamento:
            return
        tv = self.tree_jogos
        tv.delete(*tv.get_children())
        fmt = lambda v: f"{v:.0f} °C" if v is not None else "--"
        for jogo, ini, fim, cmax, gmax, gmed, custo, fps_med in self.sessoes.ultimas():
            h, m = divmod(int(fim - ini) // 60, 60)
            tv.insert("", "end", text=jogo.replace(".exe", ""),
                      values=(idiomas.data_hora(ini), f"{h}h{m:02d}",
                              f"{fps_med:.0f}" if fps_med else "--",
                              fmt(cmax), fmt(gmax), moeda(custo)))

    # ------------------------------------------------------------ teste de estabilidade (CPU)
    def montar_testes(self, pai):
        from tkinter import ttk
        seletor = tk.Frame(pai, bg=BG)
        seletor.pack(fill="x", pady=(0, 8))
        self.t_tipo = tk.StringVar(value=self.cfg.get("teste_tipo", "cpu"))
        self.t_tipos = []
        for valor, nome in (("cpu", "Processador"), ("ram", "Memória RAM"), ("gpu", "Placa de vídeo"),
                            ("jogo", "Jogo (tudo junto)")):
            rb = tk.Radiobutton(seletor, text=t(nome), variable=self.t_tipo, value=valor, indicatoron=0,
                                command=self.trocar_tipo_teste, relief="flat", bd=0, padx=14, pady=4,
                                selectcolor=PRIMARIO, activeforeground=FG, disabledforeground=MUTED,
                                font=("Segoe UI Semibold", 9))
            rb.pack(side="left", padx=(0, 6))
            self.t_tipos.append((rb, valor))
        self.t_titulo = tk.Label(pai, text="", bg=BG, fg=FG, font=("Segoe UI Semibold", 11), anchor="w")
        self.t_titulo.pack(fill="x")
        self.t_desc = tk.Label(pai, text="", bg=BG, fg=MUTED, font=("Segoe UI", 9), wraplength=600,
                               justify="left", anchor="w")
        self.t_desc.pack(fill="x", pady=(2, 6))

        # aviso fixo: o teste leva a peca ao limite de proposito, e isso tem riscos
        faixa = tk.Frame(pai, bg=CARD, padx=10, pady=6)
        faixa.pack(fill="x", pady=(0, 8))
        tk.Label(faixa, text="⚠", bg=CARD, fg=WARN, font=("Segoe UI", 12)).pack(side="left", padx=(0, 8))
        tk.Button(faixa, text=t("Ver os riscos"), command=lambda: self.janela_riscos(self.t_tipo.get()),
                  bg=BTN, fg=FG, relief="flat", activebackground=BTN_ATIVO, activeforeground=FG, padx=10,
                  font=("Segoe UI", 9)).pack(side="right", padx=(8, 0))
        tk.Label(faixa, text=t("O teste leva as peças ao limite de propósito. O PC pode travar, reiniciar, dar tela "
                               "azul, esquentar muito ou desligar sozinho. Salve e feche tudo antes de começar."),
                 bg=CARD, fg=WARN, font=("Segoe UI", 9), justify="left", anchor="w",
                 wraplength=470).pack(side="left", fill="x", expand=True)

        linha = tk.Frame(pai, bg=BG)
        linha.pack(fill="x")
        tk.Label(linha, text=t("Duração:"), bg=BG, fg=FG, font=("Segoe UI", 9)).pack(side="left")
        self.t_duracao = tk.IntVar(value=self.cfg.get("teste_duracao", 10))
        self.t_radios = []

        def pintar_duracao():
            self._pintar_botoes(self.t_radios, self.t_duracao.get())

        for mins, nome in ((10, "Rápido"), (30, "Padrão"), (60, "Longo")):
            rb = tk.Radiobutton(linha, text=t("{nome} ({min} min)", nome=t(nome), min=mins),
                                variable=self.t_duracao, value=mins, indicatoron=0, command=pintar_duracao,
                                relief="flat", bd=0, padx=10, pady=3, selectcolor=PRIMARIO,
                                activeforeground=FG, disabledforeground=MUTED, font=("Segoe UI", 9))
            rb.pack(side="left", padx=(8, 0))
            self.t_radios.append((rb, mins))
        pintar_duracao()
        self.t_btn = tk.Button(linha, text=t("Iniciar teste"), command=self.alternar_teste,
                               bg=PRIMARIO, fg=PRIMARIO_FG, relief="flat", activebackground=PRIMARIO_ATIVO,
                               activeforeground=PRIMARIO_FG, font=("Segoe UI Semibold", 9), padx=14)
        self.t_btn.pack(side="right")

        estilo = ttk.Style(pai)
        estilo.configure("Teste.Horizontal.TProgressbar", troughcolor=CARD, background=OK, bordercolor=CARD,
                         lightcolor=OK, darkcolor=OK, thickness=6)
        self.t_barra = ttk.Progressbar(pai, style="Teste.Horizontal.TProgressbar", maximum=1000)
        self.t_barra.pack(fill="x", pady=(10, 2))
        self.t_status = tk.Label(pai, text="", bg=BG, fg=MUTED, font=("Segoe UI", 9), anchor="w",
                                 justify="left", wraplength=600)
        self.t_status.pack(fill="x")

        grade = tk.Frame(pai, bg=BG)
        grade.pack(fill="x", pady=(6, 0))
        self.t_cards = {}
        for i, (chave, titulo) in enumerate((("tempo", "Tempo"), ("temp", "Temperatura"),
                                             ("clock", "Frequência"), ("erros", "Erros de cálculo"))):
            c = Card(grade, titulo)
            c.grid(row=0, column=i, sticky="nsew", padx=3, pady=3)
            grade.columnconfigure(i, weight=1, uniform="cards_teste")   # 4 colunas iguais
            self.t_cards[chave] = c

        legenda = tk.Frame(pai, bg=BG)
        legenda.pack(fill="x", pady=(6, 0))
        self.t_legenda_clock = []
        for cor, nome in ((CPU_COLOR, "Temperatura da CPU"), (GPU_COLOR, "Temperatura da GPU"), (INFO, "Frequência"),
                          (HOT, "Limite de segurança")):
            q = tk.Label(legenda, text="■", bg=BG, fg=cor, font=("Segoe UI", 10))
            q.pack(side="left", padx=(0, 3))
            lb = tk.Label(legenda, text=t(nome), bg=BG, fg=TEXTO2, font=("Segoe UI", 9))
            lb.pack(side="left", padx=(0, 12))
            if nome == "Frequência":            # pelo nome: no tema escuro GPU_COLOR == INFO
                self.t_legenda_clock = [(q, "■"), (lb, t(nome))]
            elif nome == "Temperatura da GPU":
                self.t_legenda_gpu = [(q, "■"), (lb, t(nome))]
            elif nome == "Temperatura da CPU":
                self.t_legenda_temp = lb
        self.t_graf = tk.Canvas(pai, bg=CARD, height=120, highlightthickness=0)
        self.t_graf.pack(fill="x", pady=(2, 0))
        self.t_graf.bind("<Configure>", lambda e: self.desenhar_teste())

        self.t_res = tk.Frame(pai, bg=CARD, padx=14, pady=10)
        self.t_res.pack(fill="x", pady=(8, 0))
        self.t_res_titulo = tk.Label(self.t_res, text="", bg=CARD, fg=FG, font=("Segoe UI Semibold", 10),
                                     anchor="w")
        self.t_res_titulo.pack(fill="x")
        self.t_res_txt = tk.Label(self.t_res, text="", bg=CARD, fg=TEXTO2, font=("Segoe UI", 9),
                                  anchor="w", justify="left", wraplength=580)
        self.t_res_txt.pack(fill="x")
        self.t_res_log = tk.Frame(self.t_res, bg=CARD)
        self.t_res_log_txt = tk.Label(self.t_res_log, text="", bg=CARD, fg=WARN, font=("Segoe UI", 9), anchor="w",
                                      justify="left", wraplength=580)
        self.t_res_log_txt.pack(fill="x", pady=(6, 4))
        botoes = tk.Frame(self.t_res_log, bg=CARD)
        botoes.pack(anchor="w")
        estilo_b = dict(bg=BTN, fg=FG, relief="flat", activebackground=BTN_ATIVO, activeforeground=FG, padx=10,
                        font=("Segoe UI", 9))
        tk.Button(botoes, text=t("Abrir o log"), command=self.abrir_log_teste, **estilo_b).pack(side="left")
        tk.Button(botoes, text=t("Pasta dos logs"), command=self.abrir_pasta_logs,
                  **estilo_b).pack(side="left", padx=(6, 0))
        self.t_log_atual = None
        self.trocar_tipo_teste()

    @staticmethod
    def _pintar_botoes(botoes, atual):
        for b, valor in botoes:
            ativo = valor == atual
            b.config(bg=PRIMARIO if ativo else BTN, fg=PRIMARIO_FG if ativo else FG,
                     activebackground=PRIMARIO_ATIVO if ativo else BTN_ATIVO)

    def trocar_tipo_teste(self):
        tipo = self.t_tipo.get()
        self._pintar_botoes(self.t_tipos, tipo)
        if tipo == "ram":
            self.t_titulo.config(text=t("Teste de estabilidade da memória RAM"))
            self.t_desc.config(text=t("Enche a memória livre com padrões conhecidos, espera e lê tudo de volta, "
                                      "conferindo cada bit. Mostra se a RAM aguenta XMP/EXPO, timings ou um pente "
                                      "novo sem corromper dados. Feche jogos e programas antes: só dá para testar "
                                      "a memória que está livre."))
            self.t_cards["clock"].titulo.config(text=t("Memória conferida"))
            self.t_cards["erros"].titulo.config(text=t("Erros na memória"))
        elif tipo == "gpu":
            self.t_titulo.config(text=t("Teste de estabilidade da placa de vídeo"))
            self.t_desc.config(text=t("Desenha uma imagem pesada sem parar, com a placa de vídeo em carga máxima, e "
                                      "confere cada quadro pixel por pixel. Mostra se a GPU aguenta overclock, "
                                      "undervolt ou o calor sem errar nem travar. Feche jogos antes. Para sozinho se "
                                      "a GPU passar de {lim} °C.", lim=estresse.LIMITE_GPU))
            self.t_cards["clock"].titulo.config(text=t("Consumo da GPU"))
            self.t_cards["erros"].titulo.config(text=t("Erros na imagem"))
        elif tipo == "jogo":
            self.t_titulo.config(text=t("Teste de jogo: processador, placa de vídeo e RAM juntos"))
            self.t_desc.config(text=t("Simula um jogo: a placa de vídeo desenha quadros, a CPU calcula e a RAM é "
                                      "conferida ao mesmo tempo, alternando menu, carregamento, jogo e picos de "
                                      "carga. Testa o que os testes separados não pegam: a fonte no consumo máximo e "
                                      "o calor dentro do gabinete. Feche jogos antes. Para sozinho se a CPU passar "
                                      "de {lc} °C ou a GPU de {lg} °C.", lc=estresse.LIMITE_SEGURANCA,
                                      lg=estresse.LIMITE_GPU))
            self.t_cards["clock"].titulo.config(text=t("Consumo CPU + GPU"))
            self.t_cards["erros"].titulo.config(text=t("Erros"))
        else:
            self.t_titulo.config(text=t("Teste de estabilidade do processador"))
            self.t_desc.config(text=t("Coloca todos os núcleos da CPU em carga máxima e confere cada conta. Mostra se "
                                      "o PC aguenta overclock, undervolt ou um cooler novo sem errar nem esquentar "
                                      "demais. Feche jogos e programas pesados antes. Para sozinho se a CPU passar "
                                      "de {lim} °C.", lim=estresse.LIMITE_SEGURANCA))
            self.t_cards["clock"].titulo.config(text=t("Frequência"))
            self.t_cards["erros"].titulo.config(text=t("Erros de cálculo"))
        self.t_cards["temp"].titulo.config(text=t("Temperatura CPU / GPU") if tipo == "jogo" else t("Temperatura"))
        for w, texto in self.t_legenda_clock:
            w.config(text="" if tipo != "cpu" else texto)
        for w, texto in self.t_legenda_gpu:
            w.config(text=texto if tipo == "jogo" else "")
        self.t_legenda_temp.config(text=t("Temperatura da GPU") if tipo == "gpu" else t("Temperatura da CPU"))
        self._serie_final = None
        self._status_ocioso()
        self.mostrar_ultimo_teste()
        self.atualizar_tela_teste()

    def _status_ocioso(self):
        if self.t_tipo.get() != "ram":
            self.t_status.config(text="", fg=MUTED)
            return
        vm = psutil.virtual_memory()
        plano = estresse.plano_ram()
        if plano:
            self.t_status.config(text=t("Dá para testar cerca de {livre} GB dos {total} GB agora (o resto está em uso "
                                        "pelo Windows e programas). Feche programas para testar mais.",
                                        livre=n(plano[0] * plano[1] / 1024, 1), total=n(vm.total / 2**30, 0)),
                                 fg=MUTED)
        else:
            self.t_status.config(text=t("Pouca memória livre agora para testar. Feche programas e tente de novo."),
                                 fg=WARN)

    def mostrar_ultimo_teste(self):
        u = self.cfg.get(CHAVE_TESTE[self.t_tipo.get()])
        if not u:
            self.t_res_titulo.config(text=t("Nenhum teste feito ainda"), fg=FG)
            self.t_res_txt.config(text=t("Comece pelo Rápido. Se passar e você quiser ter certeza (depois de mexer "
                                         "em overclock, por exemplo), rode o Longo."))
            return
        titulo, texto, cor = self.textos_veredito(u["chave"], u)
        self.t_res_titulo.config(text=t("Último teste ({data}): {titulo}", data=idiomas.data_hora(u["em"]),
                                        titulo=titulo), fg=cor)
        self.t_res_txt.config(text=texto)
        self.mostrar_log_teste(u)

    def mostrar_log_teste(self, u):
        """Botoes do log no card do resultado; em resultado com problema, o aviso fica em destaque."""
        log = u.get("log") if u else None
        self.t_log_atual = log if log and os.path.exists(log) else None
        if not self.t_log_atual:
            self.t_res_log.pack_forget()
            return
        if u["chave"] in CHAVES_ERRO:
            self.t_res_log_txt.config(text=t("O log com os detalhes do erro foi salvo em {arq}. Se precisar de "
                                             "ajuda, mande este arquivo para o suporte.", arq=self.t_log_atual),
                                      fg=WARN)
        else:
            self.t_res_log_txt.config(text=t("Log do teste: {arq}", arq=self.t_log_atual), fg=MUTED)
        self.t_res_log.pack(fill="x")

    def abrir_log_teste(self):
        if self.t_log_atual and os.path.exists(self.t_log_atual):
            os.startfile(self.t_log_atual)

    def abrir_pasta_logs(self):
        PASTA_LOGS_TESTE.mkdir(parents=True, exist_ok=True)
        os.startfile(str(PASTA_LOGS_TESTE))

    def _falha_no_app(self, contexto, tipo, teste=None):
        """Erro no codigo do proprio ColdMonitor durante um teste: para tudo, salva o log e mostra."""
        import traceback
        tb = traceback.format_exc()
        log = None
        try:
            if teste:
                teste.parar("erro_interno")
            log = estresse.log_excecao(PASTA_LOGS_TESTE, tipo, contexto, tb,
                                       teste.inicio if teste else None, teste.segundos if teste else 0)
        except Exception:
            pass
        if teste:
            try:
                teste.limpar()
            except Exception:
                pass
        self.cfg[CHAVE_TESTE[tipo]] = {"em": time.time(), "tipo": tipo, "chave": "erro_teste", "min": 0,
                                       "erro_msg": tb.strip().splitlines()[-1][:200], "log": log}
        save_config(self.cfg)
        self.teste = None
        self._teste_fim_em = time.time()
        self._reabrir_controles()
        self.mostrar_ultimo_teste()

    def _reabrir_controles(self):
        self.t_btn.config(text=t("Iniciar teste"), bg=PRIMARIO, fg=PRIMARIO_FG, activebackground=PRIMARIO_ATIVO,
                          activeforeground=PRIMARIO_FG)
        for rb, _ in self.t_radios + self.t_tipos:
            rb.config(state="normal")
        self._status_ocioso()

    def verificar_teste_interrompido(self):
        """Ao abrir: um teste que ficou pela metade (PC desligou/reiniciou ou o app caiu)."""
        try:
            m = estresse.verificar_interrompido(CONFIG_FILE.parent)
            if not m or m.get("tipo") not in CHAVE_TESTE:
                return
            log = estresse.log_interrompido(PASTA_LOGS_TESTE, m)
        except Exception:
            return
        ult = m.get("ultima_leitura") or []
        self.cfg[CHAVE_TESTE[m["tipo"]]] = {
            "em": m.get("inicio") or time.time(), "tipo": m["tipo"],
            "chave": "desligou" if m.get("reiniciou") else "app_fechou",
            "min": round(((m.get("agora") or 0) - (m.get("inicio") or 0)) / 60, 1),
            "temp_max": m.get("temp_max"), "temp_gpu_max": m.get("temp_gpu_max"), "watts_max": m.get("watts_max"),
            "fase": m.get("fase"), "log": log}
        save_config(self.cfg)
        self.t_tipo.set(m["tipo"])
        self.trocar_tipo_teste()
        self.abas.select(len(self.abas.tabs()) - 1)   # abre na aba Testes, com o resultado e o log
        if m.get("reiniciou"):
            notificar(t("O PC desligou durante o teste"), t("Veja o resultado e o log na aba Testes do ColdMonitor."))

    def alternar_teste(self):
        if self.teste and self.teste.rodando:
            self.teste.parar("usuario")
            return
        if self.teste:  # o anterior ainda conferindo o registro do Windows
            return
        aviso = None
        mins, tipo = self.t_duracao.get(), self.t_tipo.get()
        if tipo in ("gpu", "jogo") and self.ultima_gpu_t is None:
            aviso = t("A temperatura da placa de vídeo não está sendo lida agora, e o teste só roda com ela (é o "
                      "que faz ele parar se esquentar demais).")
        elif tipo == "gpu":
            pass
        elif self.ultima_cpu_t is None:
            aviso = t("A temperatura da CPU não está sendo lida agora, e o teste só roda com ela (é o que faz ele "
                      "parar se esquentar demais).")
            if not eh_admin():
                aviso += " " + t("Abra o ColdMonitor como administrador.")
        elif estresse.na_bateria():
            aviso = t("Ligue o notebook na tomada: na bateria o processador trabalha limitado e o teste não diz "
                      "nada.")
        if aviso:
            self.t_status.config(text=aviso, fg=WARN)
            return
        if tipo in self.cfg.get("teste_riscos_aceitos", []):
            self._iniciar_teste(mins, tipo)
        else:
            self.janela_riscos(tipo, lambda: self._iniciar_teste(mins, tipo))

    def janela_riscos(self, tipo, ao_confirmar=None):
        """O que pode dar errado num teste de estresse. Com ao_confirmar, e a confirmacao antes de iniciar."""
        if getattr(self, "_win_riscos", None) and self._win_riscos.winfo_exists():
            self._win_riscos.destroy()
        win = self._win_riscos = tk.Toplevel(self.root, bg=BG, padx=20, pady=14)
        barra_titulo_escura(win)
        win.title(t("Riscos do teste de estabilidade"))
        win.resizable(False, False)
        win.transient(self.root)
        tk.Label(win, text=t("Antes de começar: o que pode acontecer"), bg=BG, fg=FG,
                 font=("Segoe UI Semibold", 12), anchor="w").pack(fill="x")
        tk.Label(win, text=t("O teste coloca a peça no limite de propósito, para achar o defeito antes que ele "
                             "apareça no meio de um jogo ou trabalho. Isso tem riscos reais:"),
                 bg=BG, fg=TEXTO2, font=("Segoe UI", 9), justify="left", anchor="w",
                 wraplength=540).pack(fill="x", pady=(2, 8))
        especificos = []
        if tipo in ("gpu", "jogo"):
            especificos.append((t("A tela pode piscar, ficar preta ou o driver de vídeo reiniciar"),
                          t("Se a placa de vídeo errar, o Windows reinicia o driver: a tela some por alguns "
                            "segundos e volta. Jogos e vídeos abertos podem fechar.")))
        if tipo == "jogo":
            especificos.append((t("É o teste mais pesado para a fonte"),
                          t("Processador e placa de vídeo no máximo ao mesmo tempo: é a situação em que uma fonte "
                            "fraca mais desliga o PC.")))
        if tipo == "ram":
            especificos.append((t("Programas abertos podem ficar lentos ou fechar"),
                          t("O teste ocupa quase toda a memória livre. O Windows pode ficar lento por alguns "
                            "segundos ou fechar um programa por falta de memória.")))
        itens = [
            (t("O PC pode travar, reiniciar sozinho ou dar tela azul"),
             t("É justamente o que o teste procura: uma peça instável (overclock, undervolt, XMP/EXPO ou com "
               "defeito) falha com a carga. Tudo o que não estiver salvo se perde, e um arquivo que estava sendo "
               "gravado na hora pode corromper.")),
            (t("As peças vão esquentar muito"),
             t("A CPU pode passar de 90 °C, o gabinete esquenta e o notebook fica quente ao toque. O ColdMonitor "
               "para o teste sozinho se a CPU passar de {lc} °C ou a GPU de {lg} °C, mas isso não substitui um "
               "cooler adequado.", lc=estresse.LIMITE_SEGURANCA, lg=estresse.LIMITE_GPU)),
            (t("O PC pode desligar de repente"),
             t("Uma fonte fraca, velha ou de baixa qualidade pode não aguentar o consumo máximo e desligar o PC. "
               "Em fontes ruins, isso pode chegar a danificar a própria fonte ou outras peças.")),
        ]
        itens += especificos + [
            (t("Uma peça que já está com defeito pode parar de vez"),
             t("O teste não estraga uma peça boa, mas uma peça que já está falhando (fonte, memória, placa de "
               "vídeo, SSD) pode apresentar o defeito de forma definitiva durante a carga.")),
            (t("Barulho, lentidão e mais consumo de energia"),
             t("As ventoinhas giram no máximo e o PC fica lento para outras tarefas enquanto o teste roda.")),
        ]
        lista = tk.Frame(win, bg=CARD, padx=12, pady=8)
        lista.pack(fill="x")
        for titulo, texto in itens:
            tk.Label(lista, text="⚠  " + titulo, bg=CARD, fg=WARN, font=("Segoe UI Semibold", 9),
                     anchor="w").pack(fill="x", pady=(4, 0))
            tk.Label(lista, text=texto, bg=CARD, fg=TEXTO2, font=("Segoe UI", 9), justify="left", anchor="w",
                     wraplength=510).pack(fill="x", padx=(22, 0))
        tk.Label(win, text=t("Antes de começar"), bg=BG, fg=FG, font=("Segoe UI Semibold", 10),
                 anchor="w").pack(fill="x", pady=(10, 2))
        tk.Label(win, text=t("• Salve e feche tudo o que estiver aberto.\n"
                             "• Notebook: na tomada e sobre uma superfície dura (nunca na cama ou no colo).\n"
                             "• Fique por perto, principalmente nos primeiros minutos.\n"
                             "• Cheiro de queimado, estalo, barulho estranho ou tela com defeito: clique em "
                             "Parar teste na hora ou desligue o PC."),
                 bg=BG, fg=TEXTO2, font=("Segoe UI", 9), justify="left", anchor="w",
                 wraplength=540).pack(fill="x")
        tk.Label(win, text=t("Você roda o teste por sua conta e risco. O ColdMonitor é gratuito e vem sem garantia."),
                 bg=BG, fg=MUTED, font=("Segoe UI", 9), justify="left", anchor="w",
                 wraplength=540).pack(fill="x", pady=(8, 0))
        if ao_confirmar:
            tk.Label(win, text=t("Para liberar o botão Iniciar, marque que leu e entendeu os riscos. Depois disso este "
                                 "aviso não aparece mais para este teste, nem depois de atualizar; ele continua em Ver "
                                 "os riscos."), bg=BG, fg=MUTED, font=("Segoe UI", 9), justify="left", anchor="w",
                     wraplength=540).pack(fill="x", pady=(4, 0))
        rodape = tk.Frame(win, bg=BG)
        rodape.pack(fill="x", pady=(12, 0))
        estilo_b = dict(relief="flat", padx=14, font=("Segoe UI", 9))
        if not ao_confirmar:
            tk.Button(rodape, text=t("Fechar"), command=win.destroy, bg=BTN, fg=FG, activebackground=BTN_ATIVO,
                      activeforeground=FG, **estilo_b).pack(side="right")
            return
        # o teste so comeca depois de marcar que entendeu; o aceite fica salvo e o aviso nao volta para este tipo
        entendi = tk.BooleanVar(value=False)
        tk.Checkbutton(rodape, text=t("Li e entendi os riscos"), variable=entendi,
                       command=lambda: pintar(), bg=BG, fg=FG, selectcolor=CARD, activebackground=BG,
                       activeforeground=FG, font=("Segoe UI Semibold", 9)).pack(side="left")

        def confirmar():
            if not entendi.get():
                return
            aceitos = set(self.cfg.get("teste_riscos_aceitos", []))
            aceitos.add(tipo)
            self.cfg["teste_riscos_aceitos"] = sorted(aceitos)
            save_config(self.cfg)
            win.destroy()
            ao_confirmar()

        iniciar = tk.Button(rodape, text=t("Iniciar o teste"), command=confirmar, relief="flat", padx=14,
                            font=("Segoe UI Semibold", 9))
        iniciar.pack(side="right")

        def pintar():
            if entendi.get():
                iniciar.config(state="normal", bg=PRIMARIO, fg=PRIMARIO_FG, activebackground=PRIMARIO_ATIVO,
                               activeforeground=PRIMARIO_FG, cursor="hand2")
            else:
                iniciar.config(state="disabled", bg=BTN, disabledforeground=MUTED, cursor="")

        pintar()
        tk.Button(rodape, text=t("Cancelar"), command=win.destroy, bg=BTN, fg=FG, activebackground=BTN_ATIVO,
                  activeforeground=FG, **estilo_b).pack(side="right", padx=(0, 6))
        win.grab_set()

    def _iniciar_teste(self, mins, tipo):
        if self.teste:
            return
        teste = estresse.TesteCPU(mins * 60, tipo=tipo, pasta_registro=CONFIG_FILE.parent,
                                  limite=estresse.LIMITE_GPU if tipo == "gpu" else estresse.LIMITE_SEGURANCA)
        try:
            teste.iniciar()
        except ValueError:  # RAM: pouca memoria livre
            teste.limpar()
            self.t_status.config(text=t("Pouca memória livre agora para testar. Feche programas e tente de novo."),
                                 fg=WARN)
            return
        except Exception:
            self._falha_no_app("ao iniciar o teste", tipo, teste)
            return
        self.teste = teste
        self.cfg["teste_duracao"], self.cfg["teste_tipo"] = mins, tipo
        save_config(self.cfg)
        self.t_btn.config(text=t("Parar teste"), bg=BTN, fg=FG, activebackground=BTN_ATIVO, activeforeground=FG)
        for rb, _ in self.t_radios + self.t_tipos:
            rb.config(state="disabled")
        self.t_res_titulo.config(text=t("Teste em andamento"), fg=FG)
        self.t_res_txt.config(text=t("O ColdMonitor fica de olho na temperatura e para o teste na hora se algo sair "
                                     "do normal. Fique por perto, principalmente nos primeiros minutos."))
        self._tick_teste()

    def _tick_teste(self):
        teste = self.teste
        if not teste:
            return
        try:
            self._passo_teste(teste)
        except Exception:
            self._falha_no_app("durante o teste", teste.tipo, teste)

    def _passo_teste(self, teste):
        if teste.rodando:
            # sem leitura nova ha 5 s (sensor parou?): conta como "sem temperatura" para a trava de seguranca
            ultima = teste.serie[-1][0] if teste.serie else 0
            if time.time() - teste.inicio - ultima > 5:
                teste.amostra(None)
        self.atualizar_tela_teste()
        if teste.rodando or teste.whea is None:
            self.root.after(1000, self._tick_teste)
            return
        if teste.tipo == "gpu":
            chave, d = teste.veredito(self.cfg["limite_gpu"])
        else:
            chave, d = teste.veredito(self.cfg["limite_cpu"], self.cfg["limite_gpu"])
        try:
            log = teste.salvar_log(PASTA_LOGS_TESTE, chave, d)
        except Exception:
            log = None
        self.cfg[CHAVE_TESTE[teste.tipo]] = {
            "em": time.time(), "tipo": teste.tipo, "chave": chave, "min": round(d["decorrido"] / 60, 1),
            "total_min": round(d["total"] / 60), "temp_max": d["temp_max"], "erros": d["erros"],
            "nucleos_erro": d["nucleos_erro"], "whea": list(d["whea"] or (0, 0)), "queda": d["queda"],
            "falha": teste.motivo == "falha", "gb": round(d["gb"], 1), "mb_total": d["mb_total"],
            "quadros": d["iteracoes"], "pixels": d["pixels"], "gpu_nome": d["gpu_nome"], "erro_msg": d["erro_msg"],
            "gpu_api": d["gpu_api"], "log": log, "excecao": d["excecao"],
            "temp_gpu_max": d["temp_gpu_max"], "watts_max": d["watts_max"], "erros_por_peca": d["erros_por_peca"],
            "peca_quente": d["peca_quente"], "fps_med": d["fps_med"], "fps_1low": d["fps_1low"],
            "queda_fps": d["queda_fps"],
        }
        if teste.tipo == "jogo":
            self.cfg[CHAVE_TESTE["jogo"]]["quadros"] = d["quadros"]
        save_config(self.cfg)
        teste.limpar()
        self.teste = None
        self._teste_fim_em = time.time()
        self._reabrir_controles()
        self.mostrar_ultimo_teste()
        self._serie_final = teste.serie  # o grafico continua mostrando o teste que acabou
        self.desenhar_teste()

    def atualizar_tela_teste(self):
        teste = self.teste
        if not teste:
            for c in self.t_cards.values():
                c.set("--", "")
            self.t_barra["value"] = 0
            return
        e = teste.estado()
        mm = lambda s: f"{int(s) // 60}:{int(s) % 60:02d}"
        self.t_barra["value"] = min(1000, e["decorrido"] / e["total"] * 1000)
        self.t_cards["tempo"].set(mm(e["decorrido"]), t("de {total}", total=mm(e["total"])))
        jogo = teste.tipo == "jogo"
        if jogo:
            if e["temp"] is not None and e["temp_gpu"] is not None:
                pior = max(e["temp"] - self.cfg["limite_cpu"], e["temp_gpu"] - self.cfg["limite_gpu"])
                self.t_cards["temp"].set(f"{e['temp']:.0f}° / {e['temp_gpu']:.0f}°",
                                         t("máx. {a}° / {b}°", a=f"{e['temp_max']:.0f}", b=f"{e['temp_gpu_max']:.0f}"),
                                         self.cor_temp(pior, 0))
        elif e["temp"] is not None:
            self.t_cards["temp"].set(f"{e['temp']:.0f} °C", t("máx. {v} °C", v=f"{e['temp_max']:.0f}"),
                                     self.cor_temp(e["temp"], self.cfg["limite_gpu" if teste.tipo == "gpu"
                                                                       else "limite_cpu"]))
        ult = teste.serie[-1] if teste.serie else None
        ram, gpu = teste.tipo == "ram", teste.tipo == "gpu"
        nome_gpu = (e["gpu_nome"] or "").split("/")[0]
        if nome_gpu and e["gpu_api"]:
            nome_gpu += f" ({e['gpu_api']})"   # DirectX 11, ou OpenGL quando o DirectX nao deu
        fases = {"menu": t("menu"), "carregando": t("carregando"), "jogando": t("jogando"), "pico": t("pico de carga")}
        if jogo:
            if e["watts"]:
                self.t_cards["clock"].set(f"{e['watts']:.0f} W", t("máx. {w} W", w=f"{e['watts_max']:.0f}"))
            p = e["erros_por_peca"]
            rodando = (t("{fps} quadros/s", fps=n(e["fps_med"], 0)) if e["fps_med"] else
                       t("CPU {c} • RAM {r} • GPU {g}", c=p["cpu"], r=p["ram"], g=p["gpu"]))
        elif gpu:
            if ult and ult[3]:
                self.t_cards["clock"].set(f"{ult[3]:.0f} W", t("uso {p}%", p=f"{ult[4]:.0f}") if ult[4] else "")
            rodando = t("{q} quadros conferidos", q=f"{e['iteracoes']:,}".replace(",", "."))
        elif ram:
            self.t_cards["clock"].set(f"{n(e['gb'], 0)} GB", t("{gb} GB em teste", gb=n(e["mb_total"] / 1024, 1)))
            rodando = t("{a} de {b} processos rodando", a=e["trabalhando"], b=e["nucleos"])
        else:
            if ult and ult[2]:
                self.t_cards["clock"].set(f"{n(ult[2] / 1000, 2)} GHz", f"{ult[3]:.0f} W" if ult[3] else "")
            rodando = t("{a} de {b} núcleos rodando", a=e["trabalhando"], b=e["nucleos"])
        self.t_cards["erros"].set(str(e["erros"]), rodando, HOT if e["erros"] else OK)
        if teste.rodando:
            if jogo:
                p = e["erros_por_peca"]
                texto = t("Fase: {fase}  •  erros: CPU {c}, RAM {r}, GPU {g}", fase=fases.get(e["fase"], ""),
                          c=p["cpu"], r=p["ram"], g=p["gpu"])
                if nome_gpu:
                    texto += "  •  " + nome_gpu
            elif gpu:
                texto = (t("Testando {gpu}...", gpu=nome_gpu) if nome_gpu else
                         t("Preparando a placa de vídeo..."))
            elif ram:
                texto = t("Testando {mb} GB da RAM... {gb} GB lidos e conferidos até agora",
                          mb=n(e["mb_total"] / 1024, 1), gb=n(e["gb"], 0))
            else:
                texto = t("Testando... {it} contas conferidas", it=f"{e['iteracoes']:,}".replace(",", "."))
            self.t_status.config(text=texto, fg=MUTED)
        elif teste.whea is None:
            self.t_status.config(text=t("Conferindo os erros de hardware no registro do Windows..."), fg=MUTED)
        self.desenhar_teste()

    def desenhar_teste(self):
        cv = self.t_graf
        cv.delete("all")
        serie = self.teste.serie if self.teste else getattr(self, "_serie_final", None)
        w, h = cv.winfo_width(), cv.winfo_height()
        if w < 50:
            return
        topo, base, esq, dir_ = 8, h - 16, 34, w - 8
        tmin, tmax = 30, 100
        y_t = lambda v: base - (min(max(v, tmin), tmax) - tmin) / (tmax - tmin) * (base - topo)
        for grau in (40, 60, 80, 100):
            y = y_t(grau)
            cv.create_line(esq, y, dir_, y, fill=BTN)
            cv.create_text(esq - 4, y, text=f"{grau}°", fill=MUTED, anchor="e", font=("Segoe UI", 8))
        tipo_g = self.teste.tipo if self.teste else self.t_tipo.get()
        limites = {"gpu": (estresse.LIMITE_GPU,), "jogo": (estresse.LIMITE_SEGURANCA, estresse.LIMITE_GPU)}
        for lim in limites.get(tipo_g, (estresse.LIMITE_SEGURANCA,)):
            cv.create_line(esq, y_t(lim), dir_, y_t(lim), fill=HOT, dash=(4, 3))
        total = self.teste.segundos if self.teste else (serie[-1][0] if serie else 0)
        if not serie or total <= 0:
            cv.create_text(w / 2, h / 2, text=t("O gráfico aparece quando o teste começar"), fill=MUTED,
                           font=("Segoe UI", 9))
            return
        x = lambda s: esq + min(s / total, 1) * (dir_ - esq)
        cv.create_text(dir_, h - 2, text=f"{int(total) // 60} min", fill=MUTED, anchor="se", font=("Segoe UI", 8))
        tipo = self.teste.tipo if self.teste else self.t_tipo.get()
        clocks = [s[2] for s in serie if s[2]] if tipo == "cpu" else []
        if len(clocks) > 1:
            cmax = max(clocks) * 1.05
            pts = [(x(s[0]), base - s[2] / cmax * (base - topo)) for s in serie if s[2]]
            cv.create_line(*[c for p in pts for c in p], fill=INFO, width=1.5)
            cv.create_text(pts[-1][0] - 4, pts[-1][1] - 2, text=f"{n(clocks[-1] / 1000, 2)} GHz", fill=INFO,
                           anchor="se", font=("Segoe UI", 8))
        pts_g = [(x(s[0]), y_t(s[5])) for s in serie if len(s) > 5 and s[5] is not None]
        if len(pts_g) > 1:
            cv.create_line(*[c for p in pts_g for c in p], fill=GPU_COLOR, width=2)
        pts = [(x(s[0]), y_t(s[1])) for s in serie if s[1] is not None]
        if len(pts) > 1:
            cv.create_line(*[c for p in pts for c in p], fill=CPU_COLOR, width=2)
            ultimo_t = [s[1] for s in serie if s[1] is not None][-1]
            cv.create_text(pts[-1][0] - 4, pts[-1][1] - 2, text=f"{ultimo_t:.0f} °C", fill=CPU_COLOR,
                           anchor="se", font=("Segoe UI Semibold", 8))

    def textos_veredito(self, chave, u):
        """(titulo, explicacao, cor) do resultado guardado em cfg['teste_ultimo']."""
        tmax = f"{u['temp_max']:.0f}" if u.get("temp_max") is not None else "--"
        queda = u.get("queda")
        if chave == "erro_teste":
            return (t("Erro no próprio teste"), t("O teste parou por um erro do ColdMonitor, não da sua peça ({msg}). "
                                                  "Tente de novo; se repetir, mande o log para o suporte.",
                                                  msg=u.get("excecao") or u.get("erro_msg") or "?"), WARN)
        if chave == "desligou":
            return (t("O PC desligou durante o teste"), t("O computador desligou ou reiniciou {min} min depois do "
                                                          "início, sem o teste terminar. O mais comum é a fonte não "
                                                          "aguentar o consumo (máximo registrado: {w} W) ou a peça "
                                                          "estar instável. Se você não desligou o PC, confira a fonte "
                                                          "e as temperaturas antes de jogar pesado.",
                                                          min=n(u.get("min") or 0, 0),
                                                          w=f"{u['watts_max']:.0f}" if u.get("watts_max") else "--"),
                    HOT)
        if chave == "app_fechou":
            return (t("O teste não terminou"), t("O ColdMonitor fechou de repente {min} min depois do início do teste "
                                                 "(o PC continuou ligado). Rode de novo; se repetir, mande o log para "
                                                 "o suporte.", min=n(u.get("min") or 0, 0)), WARN)
        if u.get("tipo") in ("ram", "gpu", "jogo"):
            funcs = {"ram": self.textos_veredito_ram, "gpu": self.textos_veredito_gpu,
                     "jogo": self.textos_veredito_jogo}
            r = funcs[u["tipo"]](chave, u, tmax)
            if r:
                return r
        if chave == "estavel":
            return (t("Estável"), t("{min} min com todos os núcleos em carga máxima e nenhum erro de cálculo. "
                                    "Temperatura máxima: {tmax} °C.", min=n(u["min"], 0), tmax=tmax), OK)
        if chave == "estavel_quente":
            partes = [t("Nenhum erro de cálculo em {min} min, mas o processador sofreu com o calor.",
                        min=n(u["min"], 0))]
            if u.get("temp_max") is not None and u["temp_max"] >= self.cfg["limite_cpu"]:
                partes.append(t("Chegou a {tmax} °C (seu limite de alerta é {lim} °C).", tmax=tmax,
                                lim=self.cfg["limite_cpu"]))
            if queda and queda >= 10:
                partes.append(t("A frequência caiu {q}% no fim do teste: a CPU se segurou para não esquentar "
                                "(thermal throttling).", q=f"{queda:.0f}"))
            partes.append(t("Vale limpar a poeira, trocar a pasta térmica ou melhorar o cooler."))
            return t("Estável, mas quente"), " ".join(partes), WARN
        if chave == "instavel":
            partes = []
            if u.get("erros"):
                nuc = ", ".join(str(i) for i in u.get("nucleos_erro") or [])
                partes.append(t("{erros} erro(s) de cálculo", erros=u["erros"]) +
                              (" " + t("nos núcleos {nuc}", nuc=nuc) if nuc else "") + ".")
            corr, graves = (u.get("whea") or (0, 0))
            if corr or graves:
                partes.append(t("O Windows registrou {n} erro(s) de hardware durante o teste (WHEA).",
                                n=corr + graves))
            if u.get("falha"):
                partes.append(t("Um dos processos do teste parou sozinho no meio da carga."))
            partes.append(t("Se você mexeu em overclock ou undervolt, volte um passo (menos clock ou mais tensão) "
                            "e teste de novo. Sem overclock, a causa pode ser calor, a fonte ou a própria CPU."))
            return t("Instável"), " ".join(partes), HOT
        if chave == "quente_demais":
            return (t("Parado por segurança"), t("A CPU chegou a {tmax} °C. O cooler não está dando conta da carga "
                                                 "máxima: confira se a ventoinha gira, limpe a poeira e troque a "
                                                 "pasta térmica.", tmax=tmax), HOT)
        if chave == "sem_sensor":
            return (t("Parado: sem temperatura"), t("A temperatura da CPU deixou de ser lida no meio do teste, e ele "
                                                    "não roda às cegas. Tente de novo com o ColdMonitor como "
                                                    "administrador."), WARN)
        if chave == "erro_inicio":
            return (t("O teste não começou"), t("Os processos de cálculo não abriram. Tente de novo; se repetir, "
                                                "o antivírus pode estar bloqueando o ColdMonitor."), WARN)
        return (t("Interrompido"), t("Você parou o teste depois de {min} min, sem erros até ali. Temperatura máxima: "
                                     "{tmax} °C.", min=n(u["min"], 0), tmax=tmax), MUTED)

    def textos_veredito_gpu(self, chave, u, tmax):
        """Textos proprios do teste de GPU; None = usa o texto comum (interrompido...)."""
        nome = (u.get("gpu_nome") or "").split("/")[0] or t("a placa de vídeo")
        if u.get("gpu_nome") and u.get("gpu_api"):
            nome += f" ({u['gpu_api']})"
        if chave == "estavel":
            return (t("Estável"), t("{min} min com {gpu} em carga máxima e {q} quadros conferidos pixel por pixel, "
                                    "sem nenhum erro. Temperatura máxima: {tmax} °C.", min=n(u["min"], 0), gpu=nome,
                                    q=f"{u.get('quadros') or 0:,}".replace(",", "."), tmax=tmax), OK)
        if chave == "estavel_quente":
            return (t("Estável, mas quente"), t("Nenhum erro na imagem em {min} min, mas a GPU chegou a {tmax} °C (seu "
                                                "limite de alerta é {lim} °C). Vale limpar a poeira das ventoinhas da "
                                                "placa e melhorar a ventilação do gabinete.", min=n(u["min"], 0),
                                                tmax=tmax, lim=self.cfg["limite_gpu"]), WARN)
        if chave == "instavel":
            partes = []
            if u.get("erros"):
                partes.append(t("{erros} quadro(s) com erro ({px} pixels diferentes do esperado).",
                                erros=u["erros"], px=u.get("pixels") or 0))
            corr, graves = (u.get("whea") or (0, 0))
            if corr or graves:
                partes.append(t("O Windows registrou {n} erro(s) de hardware durante o teste (WHEA).",
                                n=corr + graves))
            if u.get("falha"):
                partes.append(t("O desenho parou no meio da carga (o driver de vídeo pode ter reiniciado)."))
            partes.append(t("Se você fez overclock ou undervolt na placa (no MSI Afterburner, por exemplo), volte um "
                            "passo e teste de novo. Sem overclock, a causa pode ser calor, a fonte ou a memória de "
                            "vídeo."))
            return t("Instável"), " ".join(partes), HOT
        if chave == "quente_demais":
            return (t("Parado por segurança"), t("A GPU chegou a {tmax} °C. As ventoinhas da placa não estão dando "
                                                 "conta: confira se giram, limpe a poeira e melhore a ventilação do "
                                                 "gabinete.", tmax=tmax), HOT)
        if chave == "sem_sensor":
            return (t("Parado: sem temperatura"), t("A temperatura da placa de vídeo deixou de ser lida no meio do "
                                                    "teste, e ele não roda às cegas."), WARN)
        if chave == "erro_inicio":
            return (t("O teste não começou"), t("Não deu para usar a placa de vídeo nem pelo DirectX 11 nem pelo "
                                                "OpenGL ({msg}). Atualize o driver de vídeo e tente de novo.",
                                                msg=u.get("erro_msg") or "?"),
                    WARN)
        return None

    def textos_veredito_jogo(self, chave, u, tmax):
        """Textos do teste de jogo; None = usa o texto comum (interrompido, sem sensor...)."""
        tg = f"{u['temp_gpu_max']:.0f}" if u.get("temp_gpu_max") is not None else "--"
        w = f"{u['watts_max']:.0f}" if u.get("watts_max") else "--"
        fps = ""
        if u.get("fps_med"):
            fps = " " + t("Quadros por segundo do teste: {m} de média, {b} no 1% mais lento.", m=n(u["fps_med"], 0),
                          b=n(u.get("fps_1low") or 0, 0))
        if chave == "estavel":
            return (t("Estável"), t("{min} min simulando um jogo, sem nenhum erro na CPU, na RAM nem na placa de vídeo. "
                                    "Máximas: CPU {tc} °C, GPU {tg} °C, consumo {w} W (CPU + GPU).",
                                    min=n(u["min"], 0), tc=tmax, tg=tg, w=w) + fps, OK)
        if chave == "estavel_quente":
            partes = [t("Nenhum erro em {min} min, mas o PC sofreu com o calor: CPU até {tc} °C e GPU até {tg} °C "
                        "(seus limites de alerta: {lc} °C e {lg} °C).", min=n(u["min"], 0), tc=tmax, tg=tg,
                        lc=self.cfg["limite_cpu"], lg=self.cfg["limite_gpu"])]
            if (u.get("queda_fps") or 0) >= 15:
                partes.append(t("Os quadros por segundo caíram {q}% do começo para o fim: a placa perdeu desempenho "
                                "com o calor.", q=f"{u['queda_fps']:.0f}"))
            partes.append(t("Dentro do gabinete o calor de uma peça esquenta a outra: melhore a entrada e a saída de "
                            "ar, limpe os filtros e as ventoinhas."))
            return t("Estável, mas quente"), " ".join(partes) + fps, WARN
        if chave == "instavel":
            p = u.get("erros_por_peca") or {}
            nomes = {"cpu": t("processador"), "ram": t("memória RAM"), "gpu": t("placa de vídeo")}
            com_erro = [f"{nomes[k]} ({v})" for k, v in p.items() if v]
            partes = []
            if com_erro:
                partes.append(t("Erros com tudo rodando junto: {lista}.", lista=", ".join(com_erro)))
            corr, graves = (u.get("whea") or (0, 0))
            if corr or graves:
                partes.append(t("O Windows registrou {n} erro(s) de hardware durante o teste (WHEA).",
                                n=corr + graves))
            if u.get("falha"):
                partes.append(t("Um dos processos do teste parou sozinho no meio da carga."))
            partes.append(t("Se a peça passou no teste dela sozinha, o problema aparece com o PC inteiro em carga: "
                            "costuma ser a fonte, o calor dentro do gabinete ou um overclock que só aguenta folgado. "
                            "Rode o teste da peça com erro para confirmar."))
            return t("Instável"), " ".join(partes), HOT
        if chave == "quente_demais":
            if u.get("peca_quente") == "gpu":
                return (t("Parado por segurança"), t("A GPU chegou a {tg} °C com o PC inteiro em carga. Melhore a "
                                                     "ventilação do gabinete e limpe as ventoinhas da placa.", tg=tg),
                        HOT)
            return (t("Parado por segurança"), t("A CPU chegou a {tc} °C com o PC inteiro em carga. O ar quente da "
                                                 "placa de vídeo pode estar esquentando o processador: melhore a "
                                                 "saída de ar do gabinete.", tc=tmax), HOT)
        if chave == "sem_sensor":
            return (t("Parado: sem temperatura"), t("A temperatura da CPU ou da placa de vídeo deixou de ser lida no "
                                                    "meio do teste, e ele não roda às cegas."), WARN)
        if chave == "erro_inicio":
            return (t("O teste não começou"), t("Algum dos processos do teste não abriu ({msg}). Tente de novo; se "
                                                "repetir, mande o log para o suporte.", msg=u.get("erro_msg") or "?"),
                    WARN)
        if chave == "sem_memoria":
            return (t("Parado: a memória livre acabou"), t("Algum programa ocupou a memória durante o teste. Sem erros "
                                                         "até ali. Feche programas e rode de novo."), WARN)
        return None

    def textos_veredito_ram(self, chave, u, tmax):
        """Textos proprios do teste de RAM; None = usa o texto comum (interrompido, sem sensor...)."""
        testado = n((u.get("mb_total") or 0) / 1024, 1)
        if chave == "estavel":
            return (t("Estável"), t("{testado} GB da RAM gravados e conferidos várias vezes em {min} min ({gb} GB "
                                    "lidos ao todo), sem nenhum erro.", testado=testado, min=n(u["min"], 0),
                                    gb=n(u.get("gb") or 0, 0)), OK)
        if chave == "estavel_quente":
            return (t("Estável, mas quente"), t("Nenhum erro na memória em {min} min, mas a CPU chegou a {tmax} °C "
                                                "(seu limite de alerta é {lim} °C). Vale conferir a refrigeração.",
                                                min=n(u["min"], 0), tmax=tmax, lim=self.cfg["limite_cpu"]), WARN)
        if chave == "instavel":
            partes = []
            if u.get("erros"):
                partes.append(t("{erros} erro(s) na memória: dados gravados voltaram diferentes.", erros=u["erros"]))
            corr, graves = (u.get("whea") or (0, 0))
            if corr or graves:
                partes.append(t("O Windows registrou {n} erro(s) de hardware durante o teste (WHEA).",
                                n=corr + graves))
            if u.get("falha"):
                partes.append(t("Um dos processos do teste parou sozinho no meio da carga."))
            partes.append(t("Se você ativou XMP/EXPO ou mexeu em timings ou tensão da RAM, volte ao padrão (ou um "
                            "passo) e teste de novo. Se continuar, teste um pente por vez para achar o defeituoso."))
            return t("Instável"), " ".join(partes), HOT
        if chave == "sem_memoria":
            return (t("Parado: a memória livre acabou"), t("Algum programa ocupou a memória durante o teste, e ele parou "
                                                         "antes de o Windows começar a usar o disco. Sem erros até "
                                                         "ali. Feche programas e rode de novo."), WARN)
        return None

    def montar_energia(self, pai):
        grade = tk.Frame(pai, bg=BG)
        grade.pack(fill="x")
        self.e_cards = {}
        for i, (chave, titulo) in enumerate((("agora", "Agora (na tomada)"), ("hoje", "Hoje"),  # t() no Card
                                             ("mes", "Este mês"), ("proj", "Projeção do mês"))):
            c = Card(grade, titulo)
            c.grid(row=i // 2, column=i % 2, sticky="nsew", padx=3, pady=3)
            self.e_cards[chave] = c
        grade.columnconfigure(0, weight=1)
        grade.columnconfigure(1, weight=1)

        # Separacao do mes: jogos / uso normal / parado (com quadradinhos nas cores do grafico)
        self.e_sep = tk.Frame(pai, bg=BG)
        self.e_sep.pack(fill="x", pady=(8, 0))
        self.e_sep_titulo = tk.Label(self.e_sep, text="", bg=BG, fg=FG, font=("Segoe UI Semibold", 9))
        self.e_sep_titulo.pack(side="left")
        self.e_sep_itens = {}
        for cat, nome in (("jogos", "Jogos"), ("uso", "Uso normal"), ("parado", "Parado")):
            tk.Label(self.e_sep, text="■", bg=BG, fg=CORES_ENERGIA[cat], font=("Segoe UI", 10)).pack(
                side="left", padx=(12, 3))
            lb = tk.Label(self.e_sep, text=t(nome), bg=BG, fg=TEXTO2, font=("Segoe UI", 9))
            lb.pack(side="left")
            self.e_sep_itens[cat] = (nome, lb)
        self.e_agora = tk.Label(pai, text="", bg=BG, fg=MUTED, font=("Segoe UI", 9), anchor="w")
        self.e_agora.pack(fill="x")

        tk.Label(pai, text=t("Últimos 30 dias"), bg=BG, fg=MUTED, font=("Segoe UI", 9)).pack(
            anchor="w", pady=(6, 0))
        self.e_grafico = tk.Canvas(pai, bg=CARD, height=120, highlightthickness=0)
        self.e_grafico.pack(fill="x", pady=(2, 0))
        self.e_grafico.bind("<Configure>", lambda e: self.desenhar_energia())
        self._e_dias = []

        self.e_jogos = tk.Label(pai, text="", bg=BG, fg=TEXTO2, font=("Segoe UI", 9),
                                justify="left", anchor="w")
        self.e_jogos.pack(fill="x", pady=(6, 4))

        conf = tk.Frame(pai, bg=CARD, padx=12, pady=10)
        conf.pack(fill="x", side="bottom")
        tk.Label(conf, text=t("Ajuste a estimativa"), bg=CARD, fg=FG,
                 font=("Segoe UI Semibold", 10)).grid(row=0, column=0, columnspan=5, sticky="w")
        self.e_vars = {}
        campos = (("tarifa_kwh", t("Tarifa por kWh"), 8), ("moeda", t("Moeda"), 5),
                  ("consumo_resto_w", t("Resto do PC (W)"), 8),
                  ("eficiencia_fonte", t("Eficiência da fonte"), 8),
                  ("monitor_w", t("Monitor(es) (W)"), 8))
        for col, (chave, rot, larg) in enumerate(campos):
            tk.Label(conf, text=rot, bg=CARD, fg=MUTED, font=("Segoe UI", 9)).grid(
                row=1, column=col, sticky="w", padx=(0, 10))
            valor = idiomas.simbolo_moeda() if chave == "moeda" else n(self.cfg[chave], None)
            v = tk.StringVar(value=valor)
            tk.Entry(conf, textvariable=v, width=larg, bg=BTN, fg=FG, insertbackground=FG,
                     relief="flat", font=("Segoe UI", 10)).grid(row=2, column=col, sticky="w",
                                                                padx=(0, 10))
            self.e_vars[chave] = v
        tk.Button(conf, text=t("Salvar"), command=self.salvar_energia, bg=BTN, fg=FG,
                  relief="flat", activebackground=BTN_ATIVO, activeforeground=FG,
                  padx=12).grid(row=2, column=5, sticky="e")
        tk.Label(conf, text=t("Estimativa do PC inteiro (não só jogos): consumo medido da CPU e da GPU + "
                              "resto do PC, mais o monitor enquanto a tela está ligada. A tarifa com "
                              "impostos está na sua conta de luz (valor total ÷ kWh). Monitor: veja a "
                              "etiqueta atrás dele (24\" comum ≈ 20–30 W); 0 para não contar."),
                 bg=CARD, fg=MUTED, font=("Segoe UI", 9), wraplength=520, justify="left").grid(
            row=3, column=0, columnspan=6, sticky="w", pady=(6, 0))

    def salvar_energia(self):
        try:
            for chave, v in self.e_vars.items():
                if chave == "moeda":
                    self.cfg["moeda"] = v.get().strip()[:4]
                else:
                    self.cfg[chave] = float(v.get().replace(",", "."))
        except ValueError:
            self.status.config(text=t("Valor inválido nos ajustes de energia"))
            return
        save_config(self.cfg)
        idiomas.definir_moeda(self.cfg["moeda"])
        self.atualizar_energia()
        self.status.config(text=t("Ajustes de energia salvos"))

    def atualizar_energia(self):
        r = self.energia.resumo()
        if r["watts"] is not None:
            self.e_cards["agora"].set(f"{r['watts']:.0f} W",
                                      t("{valor} por hora", valor=moeda(r["reais_hora"])))
        self.e_cards["hoje"].set(moeda(r["hoje_r"]), f"{n(r['hoje_kwh'], 2)} kWh")
        self.e_cards["mes"].set(moeda(r["mes_r"]), f"{n(r['mes_kwh'], 1)} kWh")
        self.e_cards["proj"].set(moeda(r["projecao_r"]), t("se continuar no mesmo ritmo"))
        sep = r["separacao"]
        self.e_sep_titulo.config(text=t("Este mês, PC inteiro:"))
        for cat, (nome, lb) in self.e_sep_itens.items():
            pct = sep[cat] / r["mes_r"] * 100 if r["mes_r"] else 0
            lb.config(text=f"{t(nome)} {moeda(sep[cat])} ({pct:.0f}%)")
        agora = {"jogos": t("jogando"), "uso": t("usando o PC"), "parado": t("parado")}[r["categoria"]]
        mon = (t("inclui monitor {w} W", w=f"{r['watts_monitor']:.0f}") if r["watts_monitor"]
               else t("monitor apagado ou não contado"))
        self.e_agora.config(text=t("Agora: {estado}  •  {monitor}", estado=agora, monitor=mon))
        self._e_dias = self.energia.por_dia(30)
        self.desenhar_energia()
        if r["por_jogo"]:
            linhas = [t("Gasto com jogos este mês:")]
            for jogo, custo, seg in r["por_jogo"][:3]:
                h, m = divmod(int(seg) // 60, 60)
                linhas.append("   " + t("{jogo}: {custo}  ({tempo} jogadas)", jogo=jogo.replace(".exe", ""),
                                          custo=moeda(custo), tempo=f"{h}h{m:02d}"))
            self.e_jogos.config(text="\n".join(linhas))
        else:
            self.e_jogos.config(text=t("O gasto por jogo aparece depois da primeira sessão completa."))

    def desenhar_energia(self):
        """Barras empilhadas por dia: parado (baixo), uso normal, jogos (cima)."""
        c = self.e_grafico
        c.delete("all")
        dias = self._e_dias
        w, h = c.winfo_width(), c.winfo_height()
        if w < 50 or not dias:
            return
        topo = max((d[1] for d in dias), default=0)
        if topo <= 0:
            c.create_text(w / 2, h / 2, text=t("Sem dados ainda"), fill=MUTED, font=("Segoe UI", 9))
            return
        esq, dir_, cima, baixo = 44, 8, 10, 18
        escala = (h - cima - baixo) / topo
        for frac in (0.5, 1.0):  # linhas de referencia
            y = h - baixo - topo * frac * escala
            c.create_line(esq, y, w - dir_, y, fill=BTN)
            c.create_text(esq - 4, y, text=moeda(topo * frac), anchor="e", fill=MUTED, font=("Segoe UI", 7))
        passo = (w - esq - dir_) / len(dias)
        larg = max(2, passo * 0.7)
        for i, (dia, total, jogos, parado) in enumerate(dias):
            x = esq + i * passo + (passo - larg) / 2
            uso = max(0.0, total - jogos - parado)
            y = h - baixo
            for valor, cat in ((parado, "parado"), (uso, "uso"), (jogos, "jogos")):
                if valor > 0:
                    alto = valor * escala
                    c.create_rectangle(x, y - alto, x + larg, y, fill=CORES_ENERGIA[cat], width=0)
                    y -= alto
            if i % 7 == len(dias) % 7 - 1 or i == len(dias) - 1:  # rotulo a cada semana + hoje
                rotulo = f"{dia:%m/%d}" if idiomas._atual == "en" else f"{dia:%d/%m}"
                c.create_text(x + larg / 2, h - 8, text=rotulo, fill=MUTED, font=("Segoe UI", 7))

    def config_exibicao(self):
        if getattr(self, "_win_config", None) and self._win_config.winfo_exists():
            self._win_config.lift()
            return
        win = self._win_config = tk.Toplevel(self.root, bg=BG, padx=16, pady=12)
        barra_titulo_escura(win)
        win.title(t("Configurações"))
        win.resizable(False, False)
        win.transient(self.root)
        fonte = ("Segoe UI", 10)
        estilo = dict(bg=BG, fg=FG, selectcolor=CARD, activebackground=BG,
                      activeforeground=FG, font=fonte)
        # Salvar fica sempre visivel embaixo; em telas baixas so o conteudo rola.
        rodape = tk.Frame(win, bg=BG)
        rodape.pack(side="bottom", fill="x", pady=(8, 0))
        area = tk.Frame(win, bg=BG)
        area.pack(side="top", fill="both", expand=True)
        tela = tk.Canvas(area, bg=BG, highlightthickness=0, bd=0)
        from tkinter import ttk
        rolagem = ttk.Scrollbar(area, orient="vertical", command=tela.yview)  # estilo do app (Vertical.TScrollbar)
        tela.configure(yscrollcommand=rolagem.set)
        tela.pack(side="left", fill="both", expand=True)
        cols = tk.Frame(tela, bg=BG)
        tela.create_window(0, 0, window=cols, anchor="nw")
        esq = self._cfg_esq = tk.Frame(cols, bg=BG)
        esq.pack(side="left", anchor="n", padx=(0, 24))
        dir_ = self._cfg_dir = tk.Frame(cols, bg=BG)
        dir_.pack(side="left", anchor="n")
        li = tk.Frame(esq, bg=BG)
        li.pack(anchor="w", fill="x", pady=(0, 8))
        tk.Label(li, text=t("Idioma:"), bg=BG, fg=FG, font=fonte).pack(side="left")
        nomes_idioma = {"auto": t("Automático (Windows)"), **idiomas.IDIOMAS}
        idioma = tk.StringVar(value=nomes_idioma.get(self.cfg["idioma"], nomes_idioma["auto"]))
        mi = tk.OptionMenu(li, idioma, *nomes_idioma.values())
        mi.config(bg=CARD, fg=FG, activebackground=BTN, activeforeground=FG, relief="flat",
                  highlightthickness=0, font=fonte)
        mi["menu"].config(bg=CARD, fg=FG, font=fonte)
        mi.pack(side="left", padx=6)
        lt = tk.Frame(esq, bg=BG)
        lt.pack(anchor="w", fill="x", pady=(0, 8))
        tk.Label(lt, text=t("Tema:"), bg=BG, fg=FG, font=fonte).pack(side="left")
        nomes_tema = {"sistema": t("Automático (Windows)"), "escuro": t("Escuro (Gelo)"),
                      "claro": t("Claro (Geada)")}
        tema = tk.StringVar(value=nomes_tema.get(self.cfg.get("tema", "sistema"), nomes_tema["sistema"]))
        mt = tk.OptionMenu(lt, tema, *nomes_tema.values())
        mt.config(bg=CARD, fg=FG, activebackground=BTN, activeforeground=FG, relief="flat",
                  highlightthickness=0, font=fonte)
        mt["menu"].config(bg=CARD, fg=FG, font=fonte)
        mt.pack(side="left", padx=6)

        tk.Label(esq, text=t("Onde mostrar:"), bg=BG, fg=FG, font=fonte).pack(anchor="w")
        modo = tk.StringVar(value=self.cfg["exibicao"])
        tk.Radiobutton(esq, text=t("Na barra de tarefas (sempre visível)"), value="barra",
                       variable=modo, **estilo).pack(anchor="w")
        tk.Radiobutton(esq, text=t("Ícones perto do relógio (ao minimizar)"), value="bandeja",
                       variable=modo, **estilo).pack(anchor="w")
        tk.Label(esq, text=t("Métricas:"), bg=BG, fg=FG, font=fonte).pack(anchor="w", pady=(10, 0))
        vars_ = {}
        for chave, nome in METRICAS.items():
            v = tk.BooleanVar(value=chave in self.cfg["metricas"])
            vars_[chave] = v
            tk.Checkbutton(esq, text=t(nome), variable=v, **estilo).pack(anchor="w")
        tk.Label(esq, text=t("Nenhuma marcada = desliga e minimiza normal."),
                 bg=BG, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w", pady=(6, 0))

        tk.Label(dir_, text=t("Overlay por cima de jogos:"), bg=BG, fg=FG,
                 font=fonte).pack(anchor="w", pady=(0, 0))
        ov = tk.StringVar(value=self.cfg["overlay"])
        for valor, texto in (("jogos", "Só com um jogo na frente"),
                             ("sempre", "Sempre"), ("desligado", "Desligado")):
            tk.Radiobutton(dir_, text=t(texto), value=valor, variable=ov, **estilo).pack(anchor="w")

        detectar = tk.BooleanVar(value=self.cfg.get("detectar_jogos", True))
        tk.Checkbutton(dir_, text=t("Identificar jogos automaticamente (Steam, Epic, Xbox... ou tela cheia)"),
                       variable=detectar, **estilo).pack(anchor="w", pady=(4, 0))
        la = tk.Frame(dir_, bg=BG)
        la.pack(anchor="w", fill="x")
        auto_txt = tk.Label(la, bg=BG, fg=MUTED, font=("Segoe UI", 9), justify="left", wraplength=520)
        auto_txt.pack(side="left")

        def mostrar_auto():
            auto = self.cfg.get("jogos_auto", [])
            auto_txt.config(text=t("Identificados: {lista}", lista=", ".join(auto)) if auto
                            else t("Nenhum jogo identificado ainda. Abra um jogo e ele aparece aqui."))
            btn_esquecer.config(state="normal" if auto else "disabled")

        def esquecer():
            self.cfg["jogos_auto"] = []
            save_config(self.cfg)
            mostrar_auto()

        btn_esquecer = tk.Button(la, text=t("Esquecer"), command=esquecer, bg=CARD, fg=FG,
                                 relief="flat", activebackground=BTN, activeforeground=FG, padx=8)
        btn_esquecer.pack(side="left", padx=8)
        mostrar_auto()
        lj = tk.Frame(dir_, bg=BG)
        lj.pack(anchor="w", fill="x", pady=(4, 0))
        tk.Label(lj, text=t("Não identificados:"), bg=BG, fg=FG, font=fonte).pack(side="left")
        jogos = tk.StringVar(value=", ".join(self.cfg["jogos"]))
        tk.Entry(lj, textvariable=jogos, width=30, bg=CARD, fg=FG, insertbackground=FG,
                 relief="flat", font=fonte).pack(side="left", padx=6, fill="x", expand=True)

        def adicionar_menu():
            m = tk.Menu(dir_, tearoff=0, bg=CARD, fg=FG, font=fonte)
            atuais = {j.strip().lower() for j in jogos.get().split(",") if j.strip()}
            apps = [a for a in _apps_com_janela() if a not in atuais]
            if not apps:
                m.add_command(label=t("(nenhum outro app aberto)"), state="disabled")
            for app_nome in apps:
                m.add_command(label=app_nome, command=lambda n=app_nome: jogos.set(
                    ", ".join(sorted(atuais | {n}))))
            m.tk_popup(btn_add.winfo_rootx(), btn_add.winfo_rooty() + btn_add.winfo_height())

        btn_add = tk.Button(lj, text=t("+ Jogo aberto"), command=adicionar_menu, bg=CARD, fg=FG,
                            relief="flat", activebackground=BTN, activeforeground=FG, padx=8)
        btn_add.pack(side="left")
        linha = tk.Frame(dir_, bg=BG)
        linha.pack(anchor="w", pady=(4, 0))
        tk.Label(linha, text=t("Posição:"), bg=BG, fg=FG, font=fonte).pack(side="left")
        posicoes = {k: t(v) for k, v in POSICOES_OVERLAY.items()}
        nomes_pos = list(posicoes.values())
        pos = tk.StringVar(value=posicoes.get(self.cfg["overlay_posicao"], nomes_pos[0]))
        menu_pos = tk.OptionMenu(linha, pos, *nomes_pos)
        menu_pos.config(bg=CARD, fg=FG, activebackground=BTN, activeforeground=FG,
                        relief="flat", highlightthickness=0, font=fonte)
        menu_pos["menu"].config(bg=CARD, fg=FG, font=fonte)
        menu_pos.pack(side="left", padx=6)
        tk.Label(linha, text=t("Tamanho:"), bg=BG, fg=FG, font=fonte).pack(side="left", padx=(8, 0))
        tam = tk.IntVar(value=self.cfg["overlay_tamanho"])
        tk.Spinbox(linha, from_=8, to=24, width=3, textvariable=tam, bg=CARD, fg=FG,
                   buttonbackground=CARD, relief="flat", font=fonte).pack(side="left", padx=6)
        linha2 = tk.Frame(dir_, bg=BG)
        linha2.pack(anchor="w", pady=(4, 0))
        tk.Label(linha2, text=t("Estilo:"), bg=BG, fg=FG, font=fonte).pack(side="left")
        estilos = {"completo": t("Completo"), "compacto": t("Compacto")}
        estilo_var = tk.StringVar(value=estilos.get(self.cfg.get("overlay_estilo"), estilos["completo"]))
        me = tk.OptionMenu(linha2, estilo_var, *estilos.values())
        me.config(bg=CARD, fg=FG, activebackground=BTN, activeforeground=FG, relief="flat",
                  highlightthickness=0, font=fonte)
        me["menu"].config(bg=CARD, fg=FG, font=fonte)
        me.pack(side="left", padx=6)
        tk.Label(linha2, text=t("Opacidade:"), bg=BG, fg=FG, font=fonte).pack(side="left", padx=(8, 0))
        opac = tk.IntVar(value=int(round(self.cfg.get("overlay_opacidade", 0.85) * 100)))
        tk.Spinbox(linha2, from_=30, to=100, increment=5, width=4, textvariable=opac, bg=CARD, fg=FG,
                   buttonbackground=CARD, relief="flat", font=fonte).pack(side="left", padx=(6, 2))
        tk.Label(linha2, text="%", bg=BG, fg=FG, font=fonte).pack(side="left")
        tk.Label(dir_, text=t("O que mostrar no overlay:"), bg=BG, fg=FG,
                 font=fonte).pack(anchor="w", pady=(8, 0))
        grade = tk.Frame(dir_, bg=CARD, padx=8, pady=6)
        grade.pack(anchor="w", fill="x", pady=(2, 0))
        ov_vars = {}
        pequeno = dict(estilo, bg=CARD, activebackground=CARD, selectcolor=BG, font=("Segoe UI", 9))
        for col, (titulo, itens) in enumerate(OVERLAY_GRUPOS):
            tk.Label(grade, text=t(titulo), bg=CARD, fg=DESTAQUE,
                     font=("Segoe UI Semibold", 9)).grid(row=0, column=col, sticky="w", padx=(0, 12))
            for lin, (chave, nome) in enumerate(itens, start=1):
                v = tk.BooleanVar(value=chave in self.cfg["overlay_itens"])
                ov_vars[chave] = v
                tk.Checkbutton(grade, text=t(nome), variable=v, **pequeno).grid(
                    row=lin, column=col, sticky="w", padx=(0, 12))
        tk.Label(dir_, text=t("Nenhum marcado = overlay desligado."),
                 bg=BG, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w")
        recolher = tk.BooleanVar(value=self.cfg.get("overlay_recolher", False))
        tk.Checkbutton(dir_, text=t("Recolher num ícone pequeno e expandir ao passar o mouse"),
                       variable=recolher, **estilo).pack(anchor="w", pady=(4, 0))
        usar_rtss = tk.BooleanVar(value=self.cfg.get("overlay_rtss", True))
        tk.Checkbutton(dir_, text=t("Em tela cheia exclusiva, mostrar pelo RivaTuner (RTSS) se estiver aberto"),
                       variable=usar_rtss, **estilo).pack(anchor="w")

        def arrastar():
            win.destroy()
            self.iniciar_arrasto()

        tk.Button(dir_, text=t("Posicionar arrastando com o mouse"), command=arrastar, bg=CARD, fg=FG,
                  relief="flat", activebackground=BTN, activeforeground=FG, padx=8).pack(
            anchor="w", pady=(6, 0))
        tk.Label(dir_, text=t("Atalhos em qualquer lugar: Ctrl + Shift + F10 mostra/esconde  •  "
                             "Ctrl + Shift + F9 arrasta"),
                 bg=BG, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w", pady=(6, 4))
        medir = tk.BooleanVar(value=self.cfg.get("medir_fps", True))
        tk.Checkbutton(dir_, text=t("Medir FPS e gargalo dos jogos da lista (PresentMon)"),
                       variable=medir, **estilo).pack(anchor="w", pady=(0, 8))

        tk.Label(esq, text=t("Ao clicar no X da janela:"), bg=BG, fg=FG, font=fonte).pack(anchor="w", pady=(10, 0))
        ao_fechar = tk.StringVar(value=self.cfg.get("ao_fechar", "perguntar"))
        for valor, nome in (("perguntar", "Perguntar o que fazer"), ("minimizar", "Deixar em segundo plano"),
                            ("sair", "Fechar de vez")):
            tk.Radiobutton(esq, text=t(nome), value=valor, variable=ao_fechar, **estilo).pack(anchor="w")
        tk.Label(esq, text=t("Atualizações:"), bg=BG, fg=FG, font=fonte).pack(anchor="w", pady=(10, 0))
        avisar = tk.BooleanVar(value=self.cfg.get("verificar_atualizacao", True))
        tk.Checkbutton(esq, text=t("Avisar quando houver versão nova"), variable=avisar,
                       **estilo).pack(anchor="w")

        def procurar_agora():
            btn_procurar.config(state="disabled", text=t("Procurando..."))
            threading.Thread(target=self.procurar_atualizacao, kwargs={"manual": True}, daemon=True).start()
            win.after(4000, lambda: btn_procurar.winfo_exists() and btn_procurar.config(
                state="normal", text=t("Procurar atualização agora")))

        btn_procurar = tk.Button(esq, text=t("Procurar atualização agora"), command=procurar_agora,
                                 bg=CARD, fg=FG, relief="flat", activebackground=BTN,
                                 activeforeground=FG, padx=8)
        btn_procurar.pack(anchor="w", pady=(4, 0))
        tk.Label(esq, text=t("Versão instalada: {v}", v=VERSAO), bg=BG, fg=MUTED,
                 font=("Segoe UI", 9)).pack(anchor="w", pady=(2, 0))
        ajuda = tk.Frame(esq, bg=BG)
        ajuda.pack(anchor="w", pady=(6, 0))
        for texto, acao in ((t("Ver o tour"), self.iniciar_tour), (t("Novidades desta versão"), self.janela_novidades)):
            tk.Button(ajuda, text=texto, command=lambda a=acao: (win.destroy(), a()), bg=CARD, fg=FG, relief="flat",
                      activebackground=BTN, activeforeground=FG, padx=8).pack(side="left", padx=(0, 6))

        def salvar():
            self.cfg["metricas"] = [k for k, v in vars_.items() if v.get()]
            self.cfg["exibicao"] = modo.get()
            self.cfg["ao_fechar"] = ao_fechar.get()
            self.cfg["overlay"] = ov.get()
            self.cfg["jogos"] = [j.strip().lower() for j in jogos.get().split(",") if j.strip()]
            self.cfg["detectar_jogos"] = bool(detectar.get())
            self.cfg["overlay_posicao"] = next(k for k, nome in posicoes.items() if nome == pos.get())
            try:
                self.cfg["overlay_tamanho"] = max(8, min(24, int(tam.get())))
            except (tk.TclError, ValueError):
                pass
            self.cfg["medir_fps"] = bool(medir.get())
            self.cfg["verificar_atualizacao"] = bool(avisar.get())
            self.cfg["overlay_estilo"] = next(k for k, nome in estilos.items() if nome == estilo_var.get())
            self.cfg["overlay_recolher"] = bool(recolher.get())
            self.cfg["overlay_rtss"] = bool(usar_rtss.get())
            self.cfg["overlay_itens"] = [k for k in OVERLAY_ITENS if ov_vars[k].get()]
            try:
                self.cfg["overlay_opacidade"] = max(30, min(100, int(opac.get()))) / 100
            except (tk.TclError, ValueError):
                pass
            self.overlay_expandido = False
            novo_idioma = next(k for k, nome in nomes_idioma.items() if nome == idioma.get())
            mudou_idioma = novo_idioma != self.cfg["idioma"]
            self.cfg["idioma"] = novo_idioma
            novo_tema = next(k for k, nome in nomes_tema.items() if nome == tema.get())
            mudou_tema = novo_tema != self.cfg.get("tema", "sistema")
            self.cfg["tema"] = novo_tema
            save_config(self.cfg)
            if mudou_idioma or mudou_tema:  # cores e textos sao definidos ao abrir
                win.destroy()
                self.reiniciar()
                return
            self.overlay_oculto = False
            self.overlay.configurar(self.cfg["overlay_posicao"], self.cfg["overlay_tamanho"],
                                    self.cfg["overlay_opacidade"], self.cfg.get("overlay_livre"))
            self.barra_tarefas.linhas = None  # forca redesenho
            self.aplicar_exibicao()
            win.destroy()

        tk.Label(rodape, text=f"❄ {NOME_APP} by LuckCold  •  v{VERSAO}", bg=BG, fg=APAGADO,
                 font=("Segoe UI", 9)).pack(side="left", anchor="s")
        tk.Button(rodape, text=t("Salvar"), command=salvar, bg=PRIMARIO, fg=PRIMARIO_FG, relief="flat",
                  activebackground=PRIMARIO_ATIVO, activeforeground=PRIMARIO_FG, font=("Segoe UI Semibold", 10),
                  padx=18, pady=2).pack(side="right")
        self._ajustar_config_a_tela(win, tela, cols, rolagem, rodape)

    def _ajustar_config_a_tela(self, win, tela, cols, rolagem, rodape):
        """Cabe a janela de Configuracoes na area livre do monitor; se nao couber, o conteudo rola."""
        win.update_idletasks()
        esq, topo, dir_, base = _area_de_trabalho(self.root)
        larg, alt = cols.winfo_reqwidth(), cols.winfo_reqheight()
        moldura = 40 + 24          # barra de titulo + pady da janela
        livre = (base - topo) - moldura - rodape.winfo_reqheight() - 8 - 16
        if alt > livre:
            alt = max(200, livre)
            rolagem.pack(side="right", fill="y", padx=(8, 0))

            def rolar(e):
                tela.yview_scroll(int(-e.delta / 120) * 3, "units")
            win.bind("<MouseWheel>", rolar)   # vale para todos os filhos da janela
        tela.configure(width=larg, height=alt, scrollregion=(0, 0, larg, cols.winfo_reqheight()))
        win.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - win.winfo_reqwidth()) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - win.winfo_reqheight()) // 3
        x = min(max(esq, x), max(esq, dir_ - win.winfo_reqwidth() - 16))
        y = min(max(topo, y), max(topo, base - win.winfo_reqheight() - moldura))
        win.geometry(f"+{x}+{y}")
        # o Windows as vezes ignora a posicao dada antes de mostrar a janela: repete ao aparecer
        def ao_mostrar(e):
            if e.widget is win:
                win.unbind("<Map>")
                win.geometry(f"+{x}+{y}")
        win.bind("<Map>", ao_mostrar)

    def reiniciar(self):
        """Reabre o programa (para aplicar idioma ou tema). Ja estamos como admin: sem UAC."""
        global _mutex
        self.medidor.parar()
        try:
            self.sessoes.encerrar()
            self.energia.gravar()
        except Exception:
            pass
        if _mutex:
            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(_mutex))
            _mutex = None
        args = ([sys.executable] if CONGELADO else [sys.executable, str(Path(__file__).resolve())]) + ["--reaberto"]
        subprocess.Popen(args, cwd=str(BASE))
        self.bandeja.esconder()
        self.root.destroy()

    # --- boas-vindas: novidades depois de atualizar, tour na primeira vez
    def boas_vindas(self):
        if self.root.state() == "withdrawn":   # abriu escondido com o Windows: espera a janela aparecer
            self.root.after(2000, self.boas_vindas)
            return
        vista = self.cfg.get("versao_vista")
        if vista == VERSAO:
            return
        self.cfg["versao_vista"] = VERSAO
        save_config(self.cfg)
        if PRIMEIRA_VEZ:
            self.iniciar_tour()
            return
        itens = novidades.pendentes(vista, VERSAO)
        if itens:
            self.janela_novidades(itens)

    def abrir_aba(self, nome):
        self.abas.select(self.nomes_abas.index(nome))

    def janela_novidades(self, itens=None):
        itens = itens or novidades.pendentes(None, VERSAO) or novidades.NOVIDADES[:1]
        if getattr(self, "_win_novidades", None) and self._win_novidades.winfo_exists():
            self._win_novidades.destroy()
        win = self._win_novidades = tk.Toplevel(self.root, bg=BG, padx=20, pady=14)
        barra_titulo_escura(win)
        win.title(t("Novidades do {app}", app=NOME_APP))
        win.resizable(False, False)
        win.transient(self.root)
        tk.Label(win, text="❄  " + t("Novidades da versão {v}", v=itens[0][0]), bg=BG, fg=FG,
                 font=("Segoe UI Semibold", 13), anchor="w").pack(fill="x")
        tk.Label(win, text=t("O que mudou desde a última vez que você abriu o {app}.", app=NOME_APP), bg=BG,
                 fg=MUTED, font=("Segoe UI", 9), anchor="w").pack(fill="x", pady=(2, 10))
        lista = tk.Frame(win, bg=CARD, padx=14, pady=10)
        lista.pack(fill="x")
        for versao, entradas, _ in itens:
            if len(itens) > 1:
                tk.Label(lista, text=t("Versão {v}", v=versao), bg=CARD, fg=MUTED, font=("Segoe UI Semibold", 9),
                         anchor="w").pack(fill="x", pady=(6, 0))
            for titulo, texto in entradas:
                tk.Label(lista, text="•  " + t(titulo), bg=CARD, fg=OK, font=("Segoe UI Semibold", 10),
                         anchor="w").pack(fill="x", pady=(6, 0))
                tk.Label(lista, text=t(texto), bg=CARD, fg=TEXTO2, font=("Segoe UI", 9), justify="left",
                         anchor="w", wraplength=500).pack(fill="x", padx=(18, 0))
        rodape = tk.Frame(win, bg=BG)
        rodape.pack(fill="x", pady=(12, 0))
        acao = next((i[2] for i in itens if i[2]), None)   # botao da versao mais nova que tiver um
        if acao:
            texto, aba = acao
            ir = self.iniciar_tour if aba is None else (lambda: self.abrir_aba(aba))
            tk.Button(rodape, text=t(texto), command=lambda: (win.destroy(), ir()), bg=PRIMARIO,
                      fg=PRIMARIO_FG, relief="flat", activebackground=PRIMARIO_ATIVO, activeforeground=PRIMARIO_FG,
                      font=("Segoe UI Semibold", 9), padx=14).pack(side="right")
        tk.Button(rodape, text=t("Fechar"), command=win.destroy, bg=BTN, fg=FG, relief="flat",
                  activebackground=BTN_ATIVO, activeforeground=FG, font=("Segoe UI", 9),
                  padx=14).pack(side="right", padx=(0, 6))
        win.update_idletasks()   # centraliza sobre a janela principal
        x = self.root.winfo_rootx() + (self.root.winfo_width() - win.winfo_width()) // 2
        y = self.root.winfo_rooty() + max(0, (self.root.winfo_height() - win.winfo_height()) // 3)
        win.geometry(f"+{x}+{y}")
        win.lift()
        win.focus_force()

    def _passos_tour(self):
        """(alvo, aba, titulo, texto). Alvo None: bolha no meio da janela, sem destaque."""
        aba = lambda nome: (lambda: self.abrir_aba(nome))  # noqa: E731
        return [
            (None, aba("Saúde"), t("Bem-vindo ao {app}", app=NOME_APP),
             t("Um passeio rápido pelo que o app faz, em um minuto. Use os botões ou as setas do teclado; Esc "
               "pula o tour.")),
            (self.grade_cards, None, t("Seu PC agora"),
             t("Temperatura e uso do processador e da placa de vídeo, memória e disco, atualizados o tempo todo. "
               "Se a temperatura da CPU aparecer como \"--\", clique em Abrir como admin: o Windows só libera esse "
               "sensor para o administrador.")),
            (self.canvas, None, t("Os últimos 5 minutos"),
             t("O gráfico mostra a temperatura da CPU e da GPU. As linhas tracejadas são os limites de alerta: "
               "passou delas, o ColdMonitor avisa.")),
            (self.abas, aba("Saúde"), t("Saúde"),
             t("O diagnóstico em português: o que está bem, o que precisa de atenção e o que fazer. Depois de "
               "limpar o PC ou trocar a pasta térmica, registre a manutenção e veja quantos °C você ganhou.")),
            (self.abas, aba("Meu PC"), t("Meu PC"),
             t("Todas as peças do PC, a saúde dos discos e um resumo pronto para colar no Discord ou num "
               "anúncio.")),
            (self.abas, aba("Upgrades"), t("Upgrades"),
             t("Com base nas horas de jogo dos últimos 30 dias, o ColdMonitor descobre o que mais limita os seus "
               "jogos (placa de vídeo, processador, RAM ou disco) e sugere as próximas peças, com o ganho de "
               "desempenho estimado. Quanto mais você joga com o app aberto, melhor fica a sugestão.")),
            (self.abas, aba("Sensores"), t("Sensores"),
             t("Todos os sensores do PC, um por um, para quem quer ver os detalhes.")),
            (self.abas, aba("Jogos"), t("Jogos"),
             t("FPS real, 1% low e o que limita cada jogo (CPU, GPU ou limite de FPS). Os jogos são reconhecidos "
               "sozinhos, e o overlay aparece por cima do jogo: Ctrl + Shift + F10 mostra ou esconde.")),
            (self.abas, aba("Energia"), t("Energia"),
             t("Quanto o PC gasta em R$ por dia, por mês e por jogo, separado em jogos, uso normal e PC parado.")),
            (self.abas, aba("Testes"), t("Testes"),
             t("Testes de estabilidade do processador, da memória, da placa de vídeo ou de tudo junto, como num "
               "jogo. Leia o aviso de riscos antes de rodar o primeiro.")),
            (self.barra_inferior, None, t("Botões de baixo"),
             t("Abrir como admin libera a temperatura da CPU, Apoiar mostra como ajudar o projeto e Fixar no topo "
               "deixa a janela sempre à frente das outras. Em seguida, as Configurações.")),
            (lambda: self._cfg_esq, self._tour_abrir_config, t("Configurações: onde e o quê"),
             t("Idioma e tema do app. Onde mostrar: os números ficam sempre na barra de tarefas, ou viram ícones "
               "perto do relógio quando você minimiza. Métricas: quais números aparecem ali (temperatura e uso da "
               "CPU e da GPU, memória). Nenhuma marcada desliga e o app minimiza normal.")),
            (lambda: self._cfg_dir, self._tour_abrir_config, t("Configurações: overlay nos jogos"),
             t("O overlay mostra FPS, temperaturas e o que limita o jogo por cima da tela: só com um jogo na "
               "frente, sempre ou desligado. Escolha posição, tamanho, estilo e os itens; dá para recolher num "
               "ícone e arrastar (Ctrl + Shift + F9). Jogo que não foi reconhecido sozinho entra pelo + Jogo "
               "aberto. Clique em Salvar para aplicar.")),
            (None, aba("Saúde"), t("Pronto!"),
             t("Ao minimizar, o ColdMonitor continua de olho nas temperaturas pela barra de tarefas e avisa se "
               "algo esquentar. Para ver este tour de novo: Configurações > Ver o tour.")),
        ]

    def iniciar_tour(self):
        if getattr(self, "_tour", None):
            return
        self.restaurar()
        self.root.update_idletasks()
        chave = "#ff00fe"   # cor que vira buraco transparente no veu escuro
        veu = tk.Toplevel(self.root, bg="#000000")
        veu.overrideredirect(True)
        veu.transient(self.root)
        veu.attributes("-alpha", 0.62)
        veu.attributes("-topmost", True)   # acima da janela mesmo com "Fixar no topo"; some se outro app vier
        veu.attributes("-transparentcolor", chave)
        tela_veu = tk.Canvas(veu, bg="#000000", highlightthickness=0, bd=0)
        tela_veu.pack(fill="both", expand=True)
        bolha = tk.Toplevel(self.root, bg=PRIMARIO)
        bolha.overrideredirect(True)
        bolha.transient(self.root)
        bolha.attributes("-topmost", True)
        dentro = tk.Frame(bolha, bg=CARD, padx=16, pady=12)
        dentro.pack(padx=1, pady=1)
        contador = tk.Label(dentro, text="", bg=CARD, fg=MUTED, font=("Segoe UI", 8), anchor="w")
        contador.pack(fill="x")
        titulo = tk.Label(dentro, text="", bg=CARD, fg=FG, font=("Segoe UI Semibold", 12), anchor="w")
        titulo.pack(fill="x", pady=(2, 4))
        texto = tk.Label(dentro, text="", bg=CARD, fg=TEXTO2, font=("Segoe UI", 9), justify="left", anchor="w",
                         wraplength=320)
        texto.pack(fill="x")
        botoes = tk.Frame(dentro, bg=CARD)
        botoes.pack(fill="x", pady=(12, 0))
        tk.Button(botoes, text=t("Pular o tour"), command=lambda: self._tour_fim(), bg=CARD, fg=MUTED,
                  relief="flat", activebackground=CARD, activeforeground=FG, bd=0, cursor="hand2",
                  font=("Segoe UI", 9)).pack(side="left")
        prox = tk.Button(botoes, text="", command=lambda: self._tour_ir(1), bg=PRIMARIO, fg=PRIMARIO_FG,
                         relief="flat", activebackground=PRIMARIO_ATIVO, activeforeground=PRIMARIO_FG,
                         font=("Segoe UI Semibold", 9), padx=14)
        prox.pack(side="right")
        volta = tk.Button(botoes, text=t("Voltar"), command=lambda: self._tour_ir(-1), bg=BTN, fg=FG,
                          relief="flat", activebackground=BTN_ATIVO, activeforeground=FG, font=("Segoe UI", 9),
                          padx=12)
        volta.pack(side="right", padx=(0, 6))
        for tecla, acao in (("<Right>", lambda e: self._tour_ir(1)), ("<Return>", lambda e: self._tour_ir(1)),
                            ("<Left>", lambda e: self._tour_ir(-1)), ("<Escape>", lambda e: self._tour_fim())):
            bolha.bind(tecla, acao)
            veu.bind(tecla, acao)
        tela_veu.bind("<Button-1>", lambda e: bolha.focus_force())
        self._tour = {"i": 0, "passos": self._passos_tour(), "veu": veu, "tela": tela_veu, "bolha": bolha,
                      "chave": chave, "contador": contador, "titulo": titulo, "texto": texto, "prox": prox,
                      "volta": volta, "geo": None, "oculto": False, "base": None, "abriu_config": False}
        self._tour_ir(0)
        self.root.after(250, self._tour_seguir)

    def _tour_abrir_config(self):
        """Abre as Configuracoes centralizadas sobre a janela principal (o tour fecha depois)."""
        if self._win_config_aberta():
            self._win_config.attributes("-topmost", True)   # acima da principal, mesmo com "Fixar no topo"
            return
        self.config_exibicao()
        self._win_config.attributes("-topmost", True)
        self._win_config.update()   # a propria janela ja se centraliza dentro da tela
        self._tour["abriu_config"] = True

    def _win_config_aberta(self):
        return bool(getattr(self, "_win_config", None) and self._win_config.winfo_exists())

    def _tour_fechar_config(self, tour):
        if self._win_config_aberta():
            if tour.get("abriu_config"):
                self._win_config.destroy()
            else:   # quem abriu foi a pessoa: so volta ao normal
                self._win_config.attributes("-topmost", False)
        tour["abriu_config"] = False

    def _tour_ir(self, passo):
        tour = self._tour
        if not tour:
            return
        i = tour["i"] + passo
        if i >= len(tour["passos"]):
            self._tour_fim()
            return
        tour["i"] = i = max(0, i)
        alvo, abrir, titulo, texto = tour["passos"][i]
        if abrir != self._tour_abrir_config:
            self._tour_fechar_config(tour)
        if abrir:
            abrir()
        tour["contador"].config(text=t("{a} de {b}", a=i + 1, b=len(tour["passos"])))
        tour["titulo"].config(text=titulo)
        tour["texto"].config(text=texto)
        ultimo = i == len(tour["passos"]) - 1
        tour["prox"].config(text=t("Concluir") if ultimo else (t("Começar") if i == 0 else t("Próximo")))
        if i == 0:
            tour["volta"].pack_forget()
        else:
            tour["volta"].pack(side="right", padx=(0, 6))
        self.root.update_idletasks()
        self._tour_desenhar()

    def _tour_desenhar(self):
        tour = self._tour
        alvo = tour["passos"][tour["i"]][0]
        if callable(alvo):
            alvo = alvo()
        r = tour["base"] = alvo.winfo_toplevel() if alvo is not None else self.root  # veu sobre a janela do alvo
        rx, ry, rw, rh = r.winfo_rootx(), r.winfo_rooty(), r.winfo_width(), r.winfo_height()
        tour["geo"] = (rx, ry, rw, rh)
        veu, tela_veu, bolha = tour["veu"], tour["tela"], tour["bolha"]
        tela_veu.delete("all")
        bolha.update_idletasks()
        bw, bh = bolha.winfo_reqwidth(), bolha.winfo_reqheight()
        if alvo is None:
            bx, by = rx + (rw - bw) // 2, ry + (rh - bh) // 2
        else:
            m = 6
            ax, ay = alvo.winfo_rootx() - m, alvo.winfo_rooty() - m
            aw, ah = alvo.winfo_width() + 2 * m, alvo.winfo_height() + 2 * m
            tela_veu.create_rectangle(ax - rx, ay - ry, ax - rx + aw, ay - ry + ah, fill=tour["chave"],
                                      outline=tour["chave"])
            # bolha do lado que couber: direita, esquerda, embaixo, em cima; senao no meio do destaque
            gap = 14
            # na janela principal a bolha fica dentro dela; nas Configuracoes pode ir para o lado, na tela
            if r is self.root:
                lx, ly, lw, lh = rx, ry, rw, rh
            else:
                lx, ly, lw, lh = 0, 0, r.winfo_screenwidth(), r.winfo_screenheight()
            opcoes = [(ax + aw + gap, ay), (ax - gap - bw, ay), (ax, ay + ah + gap), (ax, ay - gap - bh)]
            bx, by = next(((x, y) for x, y in opcoes if x >= lx and x + bw <= lx + lw and y >= ly and
                           y + bh <= ly + lh), (ax + (aw - bw) // 2, ay + (ah - bh) // 2))
            bx = min(max(bx, lx + 8), lx + lw - bw - 8)
            by = min(max(by, ly + 8), ly + lh - bh - 8)
        for w, geo in ((veu, f"{rw}x{rh}+{rx}+{ry}"), (bolha, f"{bw}x{bh}+{bx}+{by}")):
            # no Windows, lift() numa janela sem borda que ainda nao apareceu a joga para 0,0: posiciona,
            # deixa aparecer e posiciona de novo antes de trazer para a frente
            w.geometry(geo)
            w.update_idletasks()
            w.geometry(geo)
            w.lift()
        bolha.focus_force()

    def _tour_seguir(self):
        """Acompanha a janela: move junto, some se ela for minimizada e acaba se ela for escondida."""
        tour = self._tour
        if not tour:
            return
        estado = self.root.state()
        if estado == "withdrawn":
            self._tour_fim()
            return
        if estado == "iconic" or not self._app_em_frente():
            if not tour["oculto"]:
                tour["veu"].withdraw()
                tour["bolha"].withdraw()
                tour["oculto"] = True
        else:
            if tour["oculto"]:
                tour["veu"].deiconify()
                tour["bolha"].deiconify()
                tour["oculto"] = False
                tour["geo"] = None
            r = tour.get("base") or self.root
            if not r.winfo_exists():
                self._tour_ir(0)   # fecharam as Configuracoes no meio do passo: abre de novo
            elif tour["geo"] != (r.winfo_rootx(), r.winfo_rooty(), r.winfo_width(), r.winfo_height()):
                self._tour_desenhar()
        self.root.after(250, self._tour_seguir)

    @staticmethod
    def _app_em_frente():
        """A janela em primeiro plano e deste processo (a principal, o tour ou um dialogo)?"""
        hwnd = _u32.GetForegroundWindow()
        if not hwnd:
            return True
        pid = ctypes.wintypes.DWORD()
        _u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value == os.getpid()

    def _tour_fim(self):
        tour, self._tour = self._tour, None
        if not tour:
            return
        self._tour_fechar_config(tour)
        for w in (tour["veu"], tour["bolha"]):
            try:
                w.destroy()
            except tk.TclError:
                pass
        self.cfg["tour_visto"] = True
        save_config(self.cfg)
        self.abrir_aba("Saúde")

    # --- painel de detalhes (todos os sensores)
    def montar_detalhes(self, pai):
        from tkinter import ttk
        estilo = ttk.Style(self.root)
        estilo.theme_use("clam")
        estilo.configure("Det.Treeview", background=CARD, fieldbackground=CARD, foreground=FG,
                         rowheight=24, borderwidth=0, font=("Segoe UI", 9),
                         bordercolor=CARD, lightcolor=CARD, darkcolor=CARD)
        estilo.configure("Det.Treeview.Heading", background=BTN, foreground=MUTED,
                         relief="flat", font=("Segoe UI", 9),
                         bordercolor=BTN, lightcolor=BTN, darkcolor=BTN)
        estilo.map("Det.Treeview.Heading", background=[("active", BTN_ATIVO)])
        estilo.map("Det.Treeview", background=[("selected", BTN_ATIVO)])
        estilo.configure("Vertical.TScrollbar", background=BTN, troughcolor=CARD,
                         bordercolor=CARD, arrowcolor=MUTED, lightcolor=BTN,
                         darkcolor=BTN, gripcount=0)
        estilo.map("Vertical.TScrollbar", background=[("active", BTN_ATIVO)])

        topo = tk.Frame(pai, bg=BG)
        topo.pack(fill="x")
        tk.Label(topo, text=t("Todos os sensores do PC"), bg=BG, fg=FG,
                 font=("Segoe UI Semibold", 11)).pack(side="left")
        self.det_info = tk.Label(topo, text="", bg=BG, fg=MUTED, font=("Segoe UI", 9))
        self.det_info.pack(side="right")

        caixa = tk.Frame(pai, bg=CARD)
        caixa.pack(fill="both", expand=True, pady=(6, 0))
        self.tree = ttk.Treeview(caixa, style="Det.Treeview", columns=("valor", "min", "max"))
        self.tree.heading("#0", text=t("Sensor"), anchor="w")
        for col, titulo in (("valor", "Atual"), ("min", "Mín."), ("max", "Máx.")):
            self.tree.heading(col, text=t(titulo), anchor="e")
            self.tree.column(col, width=95, minwidth=70, anchor="e", stretch=False)
        self.tree.column("#0", width=290, minwidth=160)
        self.tree.tag_configure("hw", foreground=DESTAQUE, font=("Segoe UI Semibold", 9))
        self.tree.tag_configure("grupo", foreground=MUTED)
        self.tree.tag_configure("morno", foreground=WARN)
        self.tree.tag_configure("quente", foreground=HOT)
        self.tree.tag_configure("parada", foreground=MUTED)
        self.tree.tag_configure("limite", foreground=APAGADO)
        sb = ttk.Scrollbar(caixa, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self._ordem_tipos = list(TIPOS_SENSOR)

    def _fmt(self, tipo, v):
        if v is None:
            return ""
        _, unidade, casas = TIPOS_SENSOR[tipo]
        return f"{n(v, casas)} {unidade}"

    def atualizar_detalhes(self, sensores, cpu_info):
        if not sensores:
            self.det_info.config(text=cpu_info or t("Sem dados de sensores"))
            return
        n_fans = sum(1 for s in sensores if s["tipo"] == "Fan")
        # Ventoinhas da GPU param de proposito com a placa fria (modo silencioso): nao contam
        n_paradas = sum(1 for s in sensores if s["tipo"] == "Fan" and s["valor"] < 1
                        and not s["hw_tipo"].startswith("Gpu"))
        self.det_info.config(text=t("{s} sensores  •  {f} ventoinhas", s=len(sensores), f=n_fans)
                                  + (" " + t("({p} parada(s))", p=n_paradas) if n_paradas else ""))
        # Limites de fabrica informados pelo proprio hardware (ex.: "Warning/Critical
        # Temperature" de SSDs NVMe): hw -> (alerta, critico)
        limites, ids_limite = {}, set()
        for s in sensores:
            n = s["nome"].lower()
            if s["tipo"] == "Temperature" and ("warning" in n or "critical" in n):
                ids_limite.add(s["id"])
                alerta, critico = limites.get(s["hw"], (None, None))
                if "warning" in n:
                    alerta = s["valor"]
                else:
                    critico = s["valor"]
                limites[s["hw"]] = (alerta, critico)
        tv = self.tree
        for s in sensores:
            hw_id = "hw:" + s["hw"]
            if not tv.exists(hw_id):
                tv.insert("", "end", iid=hw_id, text=s["hw"], open=True, tags=("hw",))
            grp_id = f"{hw_id}|{s['tipo']}"
            if not tv.exists(grp_id):
                ordem = self._ordem_tipos.index(s["tipo"])
                pos = sum(1 for c in tv.get_children(hw_id)
                          if self._ordem_tipos.index(c.rsplit("|", 1)[1]) < ordem)
                aberto = s["tipo"] in ("Temperature", "Fan", "Power")
                tv.insert(hw_id, pos, iid=grp_id, text=t(TIPOS_SENSOR[s["tipo"]][0]), open=aberto,
                         tags=("grupo",))
            tag = ()
            nome = s["nome"]
            valor = self._fmt(s["tipo"], s["valor"])
            mn, mx = self._fmt(s["tipo"], s["min"]), self._fmt(s["tipo"], s["max"])
            if s["tipo"] == "Temperature":
                lim = limites.get(s["hw"])
                if s["id"] in ids_limite:
                    # limite de fabrica (ex.: SSD), nao e uma leitura
                    tag, mn, mx = ("limite",), "", ""
                    nome += "  " + t("(limite de fábrica)")
                elif lim:
                    alerta, critico = lim
                    if critico is not None and s["valor"] >= critico:
                        tag = ("quente",)
                    elif alerta is not None and s["valor"] >= alerta:
                        tag = ("morno",)
                else:
                    tag = ("quente",) if s["valor"] >= 90 else ("morno",) if s["valor"] >= 80 else ()
                if s["min"] is not None and s["min"] <= 0:
                    mn = ""  # primeira leitura vazia de alguns sensores
            elif s["tipo"] == "Fan" and s["valor"] < 1:
                tag, valor = ("parada",), t("parada")
            vals = (valor, mn, mx)
            if tv.exists(s["id"]):
                tv.item(s["id"], text=nome, values=vals, tags=tag)
            else:
                tv.insert(grp_id, "end", iid=s["id"], text=nome, values=vals, tags=tag)

    def linhas_barra(self, s, g, cpu_t):
        """Ex.: [('CPU ', cinza), ('71°', branco), ('  12%', branco)] por linha."""
        met = self.cfg["metricas"]
        rot = "#9fb4c8"

        def cor_t(t, lim):  # branco normal; amarelo/vermelho perto/acima do limite
            c = self.cor_temp(t, lim)
            return FG if c == OK else c

        linhas = []
        for nome, temp, uso, lim, kt, ku in (
            ("CPU", cpu_t, s["cpu_uso"], self.cfg["limite_cpu"], "cpu_temp", "cpu_uso"),
            ("GPU", g["temp"] if g else None, g["uso"] if g else None,
             self.cfg["limite_gpu"], "gpu_temp", "gpu_uso"),
        ):
            if kt not in met and ku not in met:
                continue
            p = [(f"{nome} ", rot)]
            if kt in met:
                p.append((f"{temp:.0f}°C" if temp is not None else "--", cor_t(temp, lim)))
            if ku in met:
                p.append(((" " if kt in met else "") + (f"{uso:.0f}%" if uso is not None else "--"), FG))
            linhas.append(p)
        if "ram" in met:
            linhas.append([("RAM ", rot), (f"{s['ram_pct']:.0f}%", HOT if s["ram_pct"] > 90 else FG)])
        return [[(txt, no_escuro(cor)) for txt, cor in linha] for linha in linhas]  # barra escura

    def variantes_barra(self, s, g, cpu_t):
        """Do maior para o menor: completo, sem os rotulos (CPU/GPU/RAM), so as temperaturas."""
        completo = self.linhas_barra(s, g, cpu_t)
        rot = no_escuro("#9fb4c8")
        sem_rotulo = []
        for linha in completo:
            pedacos = [(txt, cor) for txt, cor in linha if cor != rot]
            if pedacos:
                pedacos[0] = (pedacos[0][0].lstrip(), pedacos[0][1])  # tira o espaco que vinha apos o rotulo
                sem_rotulo.append(pedacos)
        temps = [[p for p in l if "°" in p[0] or p[0] == "--"][:1] for l in sem_rotulo]
        temps = [l for l in temps if l] or sem_rotulo[:2]
        return [completo, sem_rotulo, temps]

    def valores_bandeja(self, s, g, cpu_t):
        lc, lg = self.cfg["limite_cpu"], self.cfg["limite_gpu"]
        pct = lambda p: HOT if p >= 90 else WARN if p >= 75 else OK
        v = {}
        uso = t("uso")
        if cpu_t is not None:
            v["cpu_temp"] = (f"{cpu_t:.0f}", self.cor_temp(cpu_t, lc),
                             f"CPU {cpu_t:.0f} °C  •  {uso} {s['cpu_uso']:.0f}%")
        else:
            v["cpu_temp"] = ("--", MUTED, t("CPU: temperatura indisponível"))
        if g:
            v["gpu_temp"] = (f"{g['temp']:.0f}", self.cor_temp(g["temp"], lg),
                             f"GPU {g['temp']:.0f} °C  •  {uso} {g['uso']:.0f}%  •  {g['watts'] or 0:.0f} W")
            v["gpu_uso"] = (f"{g['uso']:.0f}", pct(g["uso"]), f"GPU {uso} {g['uso']:.0f}%")
        else:
            v["gpu_temp"] = v["gpu_uso"] = ("--", MUTED, t("GPU indisponível"))
        v["cpu_uso"] = (f"{s['cpu_uso']:.0f}", pct(s["cpu_uso"]), f"CPU {uso} {s['cpu_uso']:.0f}%")
        v["ram"] = (f"{s['ram_pct']:.0f}", pct(s["ram_pct"]),
                    f"RAM {s['ram_pct']:.0f}%  •  {n(s['ram_usada'], 1)} / {n(s['ram_total'], 1)} GB")
        return {k: (txt, no_escuro(cor), dica) for k, (txt, cor, dica) in v.items()}

    # --- interface
    def cor_temp(self, t, limite):
        if t is None:
            return MUTED
        return HOT if t >= limite else WARN if t >= limite - 10 else OK

    def atualizar(self, d):
        s, g = d["sys"], d["gpu"]
        cpu_t, cpu_info = d["cpu_temp"]
        lc, lg = self.cfg["limite_cpu"], self.cfg["limite_gpu"]

        if cpu_t is not None:
            self.max_sessao["cpu"] = max(cpu_t, self.max_sessao["cpu"] or 0)
            self.c_cpu_t.set(f"{cpu_t:.0f} °C", t("máx. {m} °C  •  limite {l} °C",
                                                  m=f"{self.max_sessao['cpu']:.0f}", l=lc),
                             self.cor_temp(cpu_t, lc))
            self.btn_lhm.pack_forget()
        else:
            self.c_cpu_t.set("--", cpu_info, MUTED)
            if not eh_admin():
                self.btn_lhm.pack(side="right", padx=6)

        self.c_cpu_u.set(f"{s['cpu_uso']:.0f} %", f"{psutil.cpu_count()} threads")
        self.c_ram.set(f"{s['ram_pct']:.0f} %", f"{n(s['ram_usada'], 1)} / {n(s['ram_total'], 1)} GB",
                       HOT if s["ram_pct"] > 90 else FG)
        self.c_disco.set(f"{s['disco_pct']:.0f} %", t("{gb} GB livres", gb=f"{s['disco_livre']:.0f}"),
                         HOT if s["disco_pct"] > 90 else FG)

        if g:
            if g.get("vram_total", 0) > 1 and self.vram_mb != g["vram_total"]:
                self.vram_mb = g["vram_total"]
                if self.pecas_dados and "erro" not in self.pecas_dados:
                    self.mostrar_pecas(self.pecas_dados)  # agora com a VRAM real
            self.max_sessao["gpu"] = max(g["temp"] or 0, self.max_sessao["gpu"] or 0)
            self.c_gpu_t.set(f"{g['temp']:.0f} °C",
                             t("máx. {m} °C  •  fan {f}%  •  {w} W", m=f"{self.max_sessao['gpu']:.0f}",
                               f=f"{g['fan'] or 0:.0f}", w=f"{g['watts'] or 0:.0f}"),
                             self.cor_temp(g["temp"], lg))
            self.c_gpu_u.set(f"{g['uso']:.0f} %",
                             f"VRAM {n(g['vram_usada'] / 1024, 1)} / {g['vram_total'] / 1024:.0f} GB")
        else:
            self.c_gpu_t.set("--", t("GPU indisponível"), MUTED)
            self.c_gpu_u.set("--", "")

        gpu_t = g["temp"] if g else None
        self.hist_cpu.append(cpu_t)
        self.hist_gpu.append(gpu_t)
        self.bandeja.atualizar(self.valores_bandeja(s, g, cpu_t))
        if self.cfg["exibicao"] == "barra":
            self.barra_tarefas.atualizar(self.variantes_barra(s, g, cpu_t))
        self.extras = self.ler_extras(d["sensores"])
        self.ultima_cpu_t = cpu_t
        self.ultima_gpu_t = g["temp"] if g else None
        if self.teste and self.teste.rodando:  # teste de estabilidade: cada leitura confere o limite
            if self.teste.tipo == "gpu":
                self.teste.amostra(self.ultima_gpu_t, None, g and g["watts"], g and g["uso"])
            elif self.teste.tipo == "jogo":
                self.teste.amostra(cpu_t, self.extras.get("cpu_clock"), self.extras.get("cpu_w"), s["cpu_uso"],
                                   self.ultima_gpu_t, g and g["watts"])
            else:
                self.teste.amostra(cpu_t, self.extras.get("cpu_clock"), self.extras.get("cpu_w"),
                                   s["cpu_uso"])
        self.overlay.atualizar(self.texto_overlay(s, g, cpu_t))
        if d["jogo"] and d["jogo"] not in self.lista_jogos():
            self.lembrar_jogo(d["jogo"])  # achado pela pasta de jogos (Steam, Epic...)
        # FPS: o PresentMon so roda enquanto um jogo da lista esta aberto
        self.medidor.seguir(d["jogo"] if self.cfg.get("medir_fps", True) else None)
        self.fps_atual = self.medidor.estado()
        self.analisar(s, g, cpu_t, d)
        self.calcular_calor(cpu_t, g)
        if self.root.state() != "withdrawn":
            self.desenhar()
            self.atualizar_detalhes(d["sensores"], cpu_info)
        self.alertas(cpu_t, gpu_t)
        self.registrar(s, g, cpu_t)
        agora = time.time()
        if agora - self.uso_proprio_quando >= 10:  # item 6: transparencia sobre o proprio consumo
            self.uso_proprio_quando = agora
            cpu = self.proc.cpu_percent(None) / max(1, psutil.cpu_count())
            mem = self.proc.memory_info().rss / 2**20
            self.uso_proprio = t("o monitor usa {cpu}% da CPU e {mem} MB", cpu=n(cpu, 1),
                                 mem=f"{mem:.0f}")
        self.status.config(text=t("Atualizado {hora}", hora=f"{datetime.now():%H:%M:%S}")
                           + (f"  •  {self.uso_proprio}" if self.uso_proprio else ""))

    def desenhar(self):
        c = self.canvas
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        if w < 10:
            return
        lo, hi = 20, 100
        y = lambda t: h - 8 - (t - lo) / (hi - lo) * (h - 16)
        for t in (40, 60, 80):
            c.create_line(30, y(t), w, y(t), fill=BTN)
            c.create_text(4, y(t), text=f"{t}°", anchor="w", fill=MUTED, font=("Segoe UI", 8))
        for lim, cor in ((self.cfg["limite_cpu"], CPU_COLOR), (self.cfg["limite_gpu"], GPU_COLOR)):
            c.create_line(30, y(lim), w, y(lim), fill=cor, dash=(2, 4))
        passo = (w - 34) / (HIST - 1)
        for hist, cor, nome in ((self.hist_cpu, CPU_COLOR, "CPU"), (self.hist_gpu, GPU_COLOR, "GPU")):
            pts = []
            for i, t in enumerate(hist):
                if t is None:
                    if len(pts) >= 4:
                        c.create_line(*pts, fill=cor, width=2)
                    pts = []
                    continue
                pts += [32 + i * passo, y(max(lo, min(hi, t)))]
            if len(pts) >= 4:
                c.create_line(*pts, fill=cor, width=2, smooth=True)
        c.create_text(w - 90, 12, text="● CPU", fill=CPU_COLOR, font=("Segoe UI", 9), anchor="w")
        c.create_text(w - 45, 12, text="● GPU", fill=GPU_COLOR, font=("Segoe UI", 9), anchor="w")

    def alertas(self, cpu_t, gpu_t):
        agora = time.time()
        for chave, t, lim, nome in (("cpu", cpu_t, self.cfg["limite_cpu"], "CPU"),
                                    ("gpu", gpu_t, self.cfg["limite_gpu"], "GPU")):
            if t is not None and t >= lim and agora - self.ultimo_alerta[chave] > 300:
                self.ultimo_alerta[chave] = agora
                notificar(tr("{nome} quente: {temp} °C", nome=nome, temp=f"{t:.0f}"),
                          tr("A {nome} passou do limite de {lim} °C. Verifique ventilação e poeira.",
                             nome=nome, lim=lim))

    def registrar(self, s, g, cpu_t):
        agora = time.time()
        if agora - self.ultimo_log < self.cfg["log_a_cada_s"]:
            return
        self.ultimo_log = agora
        LOG_DIR.mkdir(exist_ok=True)
        arq = LOG_DIR / f"{datetime.now():%Y-%m}.csv"
        novo = not arq.exists()
        with open(arq, "a", newline="", encoding="utf-8") as f:
            w = csv.writer(f, delimiter=";")
            if novo:
                w.writerow(["data_hora", "cpu_temp", "cpu_uso", "gpu_temp", "gpu_uso", "gpu_watts", "ram_pct"])
            w.writerow([f"{datetime.now():%Y-%m-%d %H:%M:%S}", cpu_t, s["cpu_uso"],
                        g and g["temp"], g and g["uso"], g and g["watts"], s["ram_pct"]])

    def on_lhm(self):
        global _mutex
        if eh_admin():
            return
        # Solta a trava de instancia unica antes: senao a copia elevada abre enquanto esta ainda
        # existe, acha que o ColdMonitor ja esta aberto e fecha sozinha (nenhuma janela volta).
        if _mutex:
            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(_mutex))
            _mutex = None
        if reabrir_como_admin():
            self.sair()
        else:
            _mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\ColdMonitor_Instancia")
            self.status.config(text=t("Elevação cancelada"))

    def lista_jogos(self):
        """Cadastrados na mao + identificados automaticamente."""
        auto = self.cfg.get("jogos_auto", []) if self.cfg.get("detectar_jogos", True) else []
        return list(dict.fromkeys([*self.cfg["jogos"], *auto]))

    def lembrar_jogo(self, nome):
        """Guarda um jogo identificado automaticamente (pasta de jogos ou tela cheia)."""
        nome = (nome or "").lower()
        if not nome or nome in self.lista_jogos():
            return
        auto = [*self.cfg.get("jogos_auto", []), nome][-idjogos.MAX_APRENDIDOS:]
        self.cfg["jogos_auto"] = auto
        save_config(self.cfg)
        self.status.config(text=t("Jogo identificado automaticamente: {j}", j=nome))

    def toggle_topo(self):
        self.cfg["sempre_no_topo"] = not self.cfg["sempre_no_topo"]
        self.root.attributes("-topmost", self.cfg["sempre_no_topo"])
        save_config(self.cfg)
        self.btn_topo.config(text=t("Desafixar") if self.cfg["sempre_no_topo"] else t("Fixar no topo"))


if __name__ == "__main__":
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass
    k32 = ctypes.windll.kernel32
    k32.CreateMutexW.restype = k32.CreateEventW.restype = ctypes.c_void_p
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    k32.SetEvent.argtypes = [ctypes.c_void_p]
    k32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    # Sinal "mostre a janela", usado quando o programa e aberto de novo (ex.: Menu Iniciar)
    evento = k32.CreateEventW(None, False, False, "Local\\ColdMonitor_Mostrar")
    _mutex = k32.CreateMutexW(None, False, "Local\\ColdMonitor_Instancia")
    ja_aberto = k32.GetLastError() == 183  # ERROR_ALREADY_EXISTS
    # --reaberto (admin, idioma, tema): a instancia anterior ainda pode estar fechando; espera
    # ate 10 s por ela em vez de desistir
    prazo = time.time() + (10 if "--reaberto" in sys.argv else 0)
    while ja_aberto and time.time() < prazo:
        k32.CloseHandle(_mutex)
        time.sleep(0.25)
        _mutex = k32.CreateMutexW(None, False, "Local\\ColdMonitor_Instancia")
        ja_aberto = k32.GetLastError() == 183
    if ja_aberto:  # ja esta rodando: so pede para mostrar a janela
        k32.SetEvent(evento)
        sys.exit(0)

    # Identidade propria na barra de tarefas: sem isso, rodando pelo codigo (pythonw.exe) o
    # Windows agrupa a janela sob o icone do Python em vez do floco do ColdMonitor.
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("LuckCold.ColdMonitor")
    except (AttributeError, OSError):
        pass
    root = tk.Tk()
    app = App(root, evento_mostrar=evento)
    if "--minimizado" in sys.argv and app.cfg["metricas"]:
        root.withdraw()  # so o texto na barra (ou os icones na bandeja)
        app.aplicar_exibicao()
    root.mainloop()
