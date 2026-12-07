"""Historico sintetico para os testes do laudo (perfis fixos do plano)."""
import statistics
from pathlib import Path

from analise import Historico

# perfil -> (cpu_temp(w), cpu_uso, gpu_temp, gpu_w)
PERFIS = {
    "cooler_fraco": (lambda w: 27 + 0.85 * w, 35, 70, 150),
    "gabinete": (lambda w: 55 + 0.45 * w, 40, 86, 160),
    "carga_legitima": (lambda w: 60 + 0.35 * w, 95, 65, 120),
    "frio": (lambda w: 40 + 0.4 * w, 30, 62, 120),
}


def criar_hist(dirpath):
    return Historico(Path(dirpath) / "historico.db")


def gerar(hist, perfil, horas, inicio, jogo="jogo.exe", com_watts=True, watts_fixo=None,
          com_temp_cpu=True):
    """Uma amostra a cada 10 s (cpu_w circula 30->78 W) e uma linha em sessoes."""
    temp, cpu_uso, gpu_temp, gpu_w = PERFIS[perfil]
    n = int(horas * 360)
    linhas = []
    for i in range(n):
        w = watts_fixo if watts_fixo is not None else 30 + (i % 49)
        linhas.append((inicio + i * 10, temp(w) if com_temp_cpu else None, cpu_uso, w if com_watts else None, gpu_temp, 80,
                       gpu_w if com_watts else None, 50, jogo, 0, 0))
    hist.db.executemany("INSERT INTO amostras (ts, cpu_temp, cpu_uso, cpu_w, gpu_temp, gpu_uso, gpu_w, "
                        "ram, jogo, lim_cpu, lim_gpu) VALUES (?,?,?,?,?,?,?,?,?,?,?)", linhas)
    cpus = [x[1] for x in linhas if x[1] is not None] or [0]
    hist.db.execute("INSERT INTO sessoes (jogo, inicio, fim, cpu_max, cpu_med, gpu_max, gpu_med, "
                    "cpu_uso_med, gpu_uso_med, kwh, custo, fps_med, fps_low) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (jogo, inicio, inicio + n * 10, max(cpus), statistics.fmean(cpus), gpu_temp,
                     gpu_temp, cpu_uso, 80, 0.1, 0.09, 60, 45))
    hist.db.commit()
    return inicio + n * 10
