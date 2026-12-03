"""Medicao de FPS e gargalo por frame com o PresentMon (Intel, licenca MIT).

O PresentMon le os eventos de apresentacao de frames do Windows (ETW), sem se
injetar no jogo. Precisa de administrador (o ColdMonitor ja roda assim).

Por frame:
  FrameTime  = MsBetweenPresents
  GPU limita = MsGPUBusy >= 85% do FrameTime   (a GPU nao para: ela e o gargalo)
  CPU limita = MsCPUBusy >= 85% do FrameTime e a GPU nao (a GPU fica esperando)
  senao      = trava de FPS / V-Sync / limite do monitor (o PC tem folga)
"""
import csv
import subprocess
import threading
import time
from collections import deque

NO_WINDOW = 0x08000000
LIMIAR = 0.85


class MedidorFPS:
    def __init__(self, exe_presentmon):
        self.exe = exe_presentmon
        self.proc = None
        self.alvo = None
        self.trava = threading.Lock()
        self.frames = deque()  # (instante, frame_ms, classe) dos ultimos 10 s
        self.ultimo_frame = 0

    # --- controle
    def seguir(self, jogo):
        """Mede o jogo indicado (nome do exe) ou para, se None. Chamar periodicamente."""
        if jogo == self.alvo and (jogo is None or (self.proc and self.proc.poll() is None)):
            return
        self.parar()
        if jogo and self.exe and self.exe.exists():
            self.alvo = jogo
            self._iniciar(jogo)

    def _iniciar(self, jogo):
        args = [str(self.exe), "--process_name", jogo, "--output_stdout", "--no_console_stats",
                "--session_name", "ColdMonitor", "--stop_existing_session",
                "--no_track_display", "--no_track_input"]
        try:
            self.proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                         creationflags=NO_WINDOW, text=True, bufsize=1)
        except OSError:
            self.proc = None
            return
        threading.Thread(target=self._ler, args=(self.proc,), daemon=True).start()

    def parar(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc, self.alvo = None, None
        with self.trava:
            self.frames.clear()

    # --- leitura do CSV (thread propria)
    def _ler(self, proc):
        leitor = csv.reader(proc.stdout)
        try:
            cab = next(leitor)
        except StopIteration:
            return
        try:
            i_ft, i_cpu, i_gpu = (cab.index(c) for c in ("MsBetweenPresents", "MsCPUBusy", "MsGPUBusy"))
        except ValueError:
            return  # formato de CSV inesperado: nao mede
        for linha in leitor:
            try:
                ft = float(linha[i_ft])
                cpu = float(linha[i_cpu])
                gpu = float(linha[i_gpu])
            except (ValueError, IndexError):
                continue
            if ft <= 0:
                continue
            classe = "gpu" if gpu >= LIMIAR * ft else "cpu" if cpu >= LIMIAR * ft else "trava"
            agora = time.monotonic()
            with self.trava:
                self.frames.append((agora, ft, classe))
                while self.frames and agora - self.frames[0][0] > 10:
                    self.frames.popleft()
                self.ultimo_frame = agora

    # --- resultado
    def estado(self, janela_s=3):
        """dict com fps, fps_1low e fracoes gpu/cpu/trava dos ultimos segundos; None sem dados."""
        with self.trava:
            if not self.frames or time.monotonic() - self.ultimo_frame > 3:
                return None  # jogo minimizado/pausado: nao inventa numero
            limite = self.ultimo_frame - janela_s
            recentes = [f for f in self.frames if f[0] >= limite]
            todos = list(self.frames)
        if len(recentes) < 5:
            return None
        tempos = sorted(f[1] for f in todos)
        p99 = tempos[min(len(tempos) - 1, int(len(tempos) * 0.99))]
        qtd = len(recentes)
        return {
            "fps": 1000 * qtd / sum(f[1] for f in recentes),
            "fps_1low": 1000 / p99,
            "gpu": sum(1 for f in recentes if f[2] == "gpu") / qtd,
            "cpu": sum(1 for f in recentes if f[2] == "cpu") / qtd,
            "trava": sum(1 for f in recentes if f[2] == "trava") / qtd,
        }
