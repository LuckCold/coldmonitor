"""Diagnostico completo do ColdMonitor: le o historico, mede, conclui a causa provavel e monta
um prompt (em ingles) para o usuario colar numa IA.

Nada aqui depende de interface. Os textos dos achados passam por idiomas.t(); o prompt nao.
"""
import math
import statistics
import time

import idiomas
from analise import NIVEIS, Achado, Tendencia
from idiomas import n, t

DIA = 86400
MIN_PONTOS_REG = 60   # amostras com potencia para estimar °C por watt
MIN_FAIXA_W = 20      # diferenca minima de potencia (W) entre a menor e a maior leitura

# Limiares das regras (calibrados com um Ryzen 7 5700X de cooler fraco: 0,85 °C/W)
MIN_AMOSTRAS_JOGO = 90   # 15 min de jogo (amostras a cada 10 s)
PCT_QUENTE = 5           # % do tempo de jogo acima do limite para considerar "quente"
CPW_ALTO_CPU = 0.6       # °C por watt; um cooler torre comum fica perto de 0,35-0,45
CPW_ALTO_GPU = 0.35
USO_BAIXO = 60           # % de uso: abaixo disso, o calor nao vem de carga pesada
TENDENCIA_ALTA = 5       # °C a mais com a mesma carga
MELHORA_PEQUENA = -5     # manutencao que baixou menos que isso nao resolveu


# ---------------------------------------------------------------- medidas
def _nome_jogo(jogo):
    nome = (jogo or "").replace("\\", "/").rsplit("/", 1)[-1]
    return nome[:-4] if nome.lower().endswith(".exe") else nome


def _quantil(valores, q):
    """Quantil q (0-1) por interpolacao; None se nao houver valores."""
    if not valores:
        return None
    v = sorted(valores)
    pos = (len(v) - 1) * q
    i = int(pos)
    j = min(i + 1, len(v) - 1)
    return v[i] + (v[j] - v[i]) * (pos - i)


def _mediana(valores):
    return statistics.median(valores) if valores else None


def _inclinacao(pares):
    """Minimos quadrados de temp x W: (inclinacao, intercepto) ou (None, None)."""
    if len(pares) < MIN_PONTOS_REG:
        return None, None
    ws = [w for w, _ in pares]
    if max(ws) - min(ws) < MIN_FAIXA_W:
        return None, None
    mw = statistics.fmean(ws)
    mt = statistics.fmean(t for _, t in pares)
    var = sum((w - mw) ** 2 for w in ws)
    if var == 0:
        return None, None
    a = sum((w - mw) * (t - mt) for w, t in pares) / var
    return a, mt - a * mw


def _componente(linhas, i_temp, i_uso, i_w, i_lim, limite):
    jogo = [r for r in linhas if r[7] is not None]
    temps = [r[i_temp] for r in jogo if r[i_temp] is not None]
    quentes = [r for r in jogo if r[i_temp] is not None and r[i_temp] >= limite]
    lims = [r[i_lim] for r in jogo if r[i_lim] is not None]
    pares = [(r[i_w], r[i_temp]) for r in linhas
             if r[i_w] is not None and r[i_temp] is not None and r[i_w] >= 15]
    a, b = _inclinacao(pares)
    teto = _quantil([w for w, _ in pares], 0.98)
    usos = [r[i_uso] for r in quentes if r[i_uso] is not None]
    ociosa = [r[i_temp] for r in linhas
              if r[7] is None and r[i_temp] is not None and r[i_uso] is not None and r[i_uso] < 10]
    return {
        "max": max(temps) if temps else None,
        "mediana": _mediana(temps),
        "p95": _quantil(temps, 0.95),
        "pct_acima": 100 * len(quentes) / len(temps) if temps else None,
        "c_por_w": a,
        "teto_w": teto,
        "temp_no_teto": a * teto + b if a is not None and teto is not None else None,
        "uso_quente": _mediana(usos),
        "pct_limitando": 100 * sum(1 for x in lims if x > 0) / len(lims) if lims else None,
        "ociosa": _mediana(ociosa),
    }


def medir(hist, cfg, dias=14, agora=None):
    """Medidas dos ultimos `dias` dias de historico (ver o plano para o formato)."""
    agora = time.time() if agora is None else agora
    ini = agora - dias * DIA
    db = hist.db
    linhas = db.execute("SELECT ts, cpu_temp, cpu_uso, cpu_w, gpu_temp, gpu_uso, gpu_w, jogo, "
                        "lim_cpu, lim_gpu FROM amostras WHERE ts >= ? AND ts <= ?",
                        (ini, agora)).fetchall()
    limites = {"cpu": cfg["limite_cpu"], "gpu": cfg["limite_gpu"]}
    sess = db.execute("SELECT jogo, inicio, fim, cpu_max, cpu_med, gpu_max, gpu_med, cpu_uso_med, "
                      "gpu_uso_med, fps_med FROM sessoes WHERE inicio >= ? AND inicio <= ? "
                      "ORDER BY inicio DESC", (ini, agora)).fetchall()

    # por jogo (amostras a cada 10 s)
    grupos = {}
    for r in linhas:
        if r[7] is not None:
            grupos.setdefault(_nome_jogo(r[7]), []).append(r)
    jogos = []
    for nome, rs in grupos.items():
        col = lambda i: [r[i] for r in rs if r[i] is not None]
        jogos.append({"jogo": nome, "horas": len(rs) * 10 / 3600, "cpu_med": _mediana(col(1)),
                      "gpu_med": _mediana(col(4)), "cpu_w_med": _mediana(col(3)),
                      "gpu_w_med": _mediana(col(6))})
    jogos.sort(key=lambda j: -j["horas"])

    tend = Tendencia(hist)
    tendencia = {}
    for nome, ct, cw in (("CPU", "cpu_temp", "cpu_w"), ("GPU", "gpu_temp", "gpu_w")):
        tendencia[nome] = tend.comparar(ct, cw, (agora - dias * DIA, agora - 7 * DIA),
                                        (agora - 7 * DIA, agora))[0]

    manutencao = None
    manuts = [m for m in hist.manutencoes() if m[0] <= agora]
    if manuts:
        ts, nota = manuts[-1]
        efeito = {"CPU": None, "GPU": None}
        for nome, _, dif in tend.antes_depois(ts):
            efeito[nome] = dif
        manutencao = {"ts": ts, "nota": nota, "efeito": efeito}

    amostras_jogo = sum(1 for r in linhas if r[7] is not None)
    return {
        "dias": dias,
        "amostras": len(linhas),
        "amostras_jogo": amostras_jogo,
        "horas_jogo": sum(s[2] - s[1] for s in sess) / 3600 if sess else amostras_jogo * 10 / 3600,
        "limites": limites,
        "cpu": _componente(linhas, 1, 2, 3, 8, limites["cpu"]),
        "gpu": _componente(linhas, 4, 5, 6, 9, limites["gpu"]),
        "manutencao": manutencao,
        "tendencia": tendencia,
        "jogos": jogos[:5],
        "sessoes": [{"jogo": _nome_jogo(s[0]), "inicio": s[1], "min": (s[2] - s[1]) / 60,
                     "cpu_max": s[3], "cpu_med": s[4], "gpu_max": s[5], "gpu_med": s[6],
                     "cpu_uso": s[7], "gpu_uso": s[8], "fps": s[9]} for s in sess[:10]],
    }


# ---------------------------------------------------------------- regras
def _f(v, casas=0):
    return "--" if v is None else n(v, casas)


def _cooler_cpu(m, manuais):
    c, lim = m["cpu"], m["limites"]["cpu"]
    frases = [t("A CPU chegou a {max} °C nos jogos e passou de {lim} °C em {pct}% do tempo.",
                max=_f(c["max"]), lim=lim, pct=_f(c["pct_acima"]))]
    if c["uso_quente"] is not None:
        frases.append(t("Nesses momentos ela usava só {uso}% do processador, com no máximo {w} W.",
                        uso=_f(c["uso_quente"]), w=_f(c["teto_w"])))
    frases.append(t("A temperatura sobe {cpw} °C a cada watt; com um cooler adequado fica perto de "
                    "{ref}. O calor não vem de excesso de carga: o cooler não está dando conta desta CPU.",
                    cpw=_f(c["c_por_w"], 2), ref=n(0.4, 1)))
    man = m.get("manutencao")
    efeito = man["efeito"].get("CPU") if man else None
    if efeito is not None and efeito > MELHORA_PEQUENA:
        if efeito < 0:
            frases.append(t("A manutenção de {data} baixou só {d} °C, então não era só poeira ou pasta.",
                            data=idiomas.data(man["ts"]), d=_f(-efeito)))
        else:
            frases.append(t("A manutenção de {data} não baixou a temperatura, então não era poeira "
                            "nem pasta.", data=idiomas.data(man["ts"])))
    acao = t("1) Nas Opções de energia do Windows, deixe o \"Estado máximo do processador\" em 99% "
             "(desliga o boost e costuma baixar de 10 a 20 °C). 2) Na BIOS, confira a curva da "
             "ventoinha da CPU e se o cooler está firme. 3) Se continuar, troque por um cooler torre "
             "de 4 heatpipes.")
    if not (manuais or {}).get("cooler"):
        acao += " " + t("Preencha o modelo do cooler em Meu PC para um diagnóstico melhor.")
    nivel = "critico" if (c["p95"] or 0) >= lim + 5 else "atencao"
    return Achado(nivel, t("Cooler da CPU fraco para este processador"), " ".join(frases), acao,
                  "laudo_cooler_cpu")


def _gabinete(m, cpu_q, gpu_q, placa):
    if cpu_q and gpu_q:
        txt = t("A CPU passou de {lc} °C em {pc}% do tempo de jogo e a GPU passou de {lg} °C em {pg}%. "
                "Quando as duas esquentam juntas, o ar quente não está saindo do gabinete.",
                lc=m["limites"]["cpu"], pc=_f(m["cpu"]["pct_acima"]),
                lg=m["limites"]["gpu"], pg=_f(m["gpu"]["pct_acima"]))
    else:
        txt = t("Um sensor da placa-mãe marca {temp} °C: o ar quente não está saindo do gabinete.",
                temp=_f(placa))
    return Achado("atencao", t("Pouca ventilação no gabinete"), txt,
                  t("Confira se as ventoinhas da frente puxam ar para dentro e a traseira joga para fora, "
                    "limpe os filtros de poeira e deixe o gabinete afastado da parede."), "laudo_gabinete")


def _gpu(m):
    g = m["gpu"]
    return Achado("atencao", t("Resfriamento da placa de vídeo fraco"),
                  t("A GPU passou de {lim} °C em {pct}% do tempo de jogo (máx. {max} °C) e sobe {cpw} °C "
                    "a cada watt, enquanto a CPU está normal.", lim=m["limites"]["gpu"],
                    pct=_f(g["pct_acima"]), max=_f(g["max"]), cpw=_f(g["c_por_w"], 2)),
                  t("Limpe as ventoinhas da placa de vídeo, use uma curva de ventoinha mais forte (MSI "
                    "Afterburner) e, se a placa tiver mais de 3 anos, troque a pasta térmica dela."),
                  "laudo_gpu")


def _carga(m, comp):
    c, lim, nome = m[comp], m["limites"][comp], comp.upper()
    if c["c_por_w"] is None:
        return Achado("info", t("{comp} quente nos jogos", comp=nome),
                      t("A {comp} passou de {lim} °C em {pct}% do tempo de jogo. Sem a leitura de "
                        "potência, não dá para saber se é carga alta ou resfriamento fraco.",
                        comp=nome, lim=lim, pct=_f(c["pct_acima"])),
                      t("Abra o ColdMonitor como administrador (atalho do Menu Iniciar) para medir a "
                        "potência."), f"laudo_carga_{comp}")
    return Achado("info", t("{comp} quente por carga alta", comp=nome),
                  t("A {comp} passou de {lim} °C em {pct}% do tempo, mas sobe só {cpw} °C por watt e "
                    "trabalha a {uso}% nesses momentos: é carga alta de verdade, não falha de resfriamento.",
                    comp=nome, lim=lim, pct=_f(c["pct_acima"]), cpw=_f(c["c_por_w"], 2),
                    uso=_f(c["uso_quente"])),
                  t("Limite o FPS do jogo ao Hz do monitor ou desligue o boost: a temperatura cai sem "
                    "trocar peça."), f"laudo_carga_{comp}")


def concluir(m, manuais, placa_ao_vivo=None):
    """Regras -> causa provavel. Devolve [Achado] em ordem de gravidade."""
    if m["amostras_jogo"] < MIN_AMOSTRAS_JOGO:
        falta = math.ceil((MIN_AMOSTRAS_JOGO - m["amostras_jogo"]) * 10 / 60)
        return [Achado("info", t("Dados insuficientes"),
                       t("Ainda há pouco tempo de jogo nos últimos {dias} dias para um diagnóstico "
                         "confiável. Faltam cerca de {min} min de jogo.", dias=m["dias"], min=falta),
                       t("Jogue normalmente com o ColdMonitor aberto e volte aqui depois."),
                       "laudo_poucos_dados")]
    cpu, gpu = m["cpu"], m["gpu"]
    cpu_q = (cpu["pct_acima"] or 0) >= PCT_QUENTE
    gpu_q = (gpu["pct_acima"] or 0) >= PCT_QUENTE
    achados, explicados = [], set()
    for comp in ("cpu", "gpu"):
        if m[comp]["max"] is None:  # sem leitura (ex.: sem administrador): nao da para dizer que esta ok
            achados.append(Achado("info", t("Sem leitura de temperatura da {comp}", comp=comp.upper()),
                                  t("O ColdMonitor não conseguiu ler a temperatura da {comp} durante os jogos, "
                                    "então não dá para diagnosticá-la.", comp=comp.upper()),
                                  t("Abra o ColdMonitor como administrador (atalho do Menu Iniciar)."),
                                  f"laudo_sem_temp_{comp}"))
    if (cpu_q and gpu_q) or (placa_ao_vivo or 0) >= 75:
        achados.append(_gabinete(m, cpu_q, gpu_q, placa_ao_vivo))
        explicados |= {"cpu", "gpu"} if cpu_q and gpu_q else set()
    if (cpu_q and not gpu_q and (cpu["c_por_w"] or 0) >= CPW_ALTO_CPU
            and (cpu["uso_quente"] is None or cpu["uso_quente"] < USO_BAIXO)):
        achados.append(_cooler_cpu(m, manuais))
        explicados.add("cpu")
    if gpu_q and not cpu_q and (gpu["c_por_w"] or 0) >= CPW_ALTO_GPU:
        achados.append(_gpu(m))
        explicados.add("gpu")
    for comp, quente in (("cpu", cpu_q), ("gpu", gpu_q)):
        if quente and comp not in explicados:
            achados.append(_carga(m, comp))
    for comp, dif in (m.get("tendencia") or {}).items():
        if dif is not None and dif >= TENDENCIA_ALTA:
            achados.append(Achado("atencao", t("{comp} esquentando com o tempo", comp=comp),
                                  t("Com a mesma carga, a {comp} está {d} °C mais quente nos últimos 7 dias "
                                    "do que na semana anterior. Costuma ser poeira acumulando.",
                                    comp=comp, d=_f(dif)),
                                  t("Limpe a poeira e clique em \"Fiz manutenção\" para comparar o antes e "
                                    "depois."), f"laudo_tendencia_{comp}"))
    if not achados:
        achados.append(Achado("ok", t("Resfriamento em dia"),
                              t("Nos últimos {dias} dias de jogo a CPU chegou a {cpu} °C e a GPU a {gpu} °C, "
                                "abaixo dos limites. Nada a fazer.", dias=m["dias"],
                                cpu=_f(cpu["max"]), gpu=_f(gpu["max"])), chave="laudo_ok"))
    achados.sort(key=lambda x: NIVEIS[x.nivel])
    return achados


# ---------------------------------------------------------------- prompt para IA (sempre em ingles)
IDIOMAS_IA = {"pt": "Brazilian Portuguese", "en": "English", "es": "Spanish"}
HIPOTESES = {
    "laudo_cooler_cpu": "CPU cooler undersized for this CPU (high °C per watt, hot even at low CPU usage)",
    "laudo_gabinete": "Poor case airflow (CPU and GPU hot at the same time; hot air not leaving the case)",
    "laudo_gpu": "Weak GPU cooling (GPU fans, dust or old thermal paste on the graphics card)",
    "laudo_carga_cpu": "CPU hot from genuinely high load (or no power data to tell)",
    "laudo_carga_gpu": "GPU hot from genuinely high load (or no power data to tell)",
    "laudo_tendencia_CPU": "CPU getting hotter over time at the same load (dust building up?)",
    "laudo_tendencia_GPU": "GPU getting hotter over time at the same load (dust building up?)",
    "laudo_ok": "No cooling problem found",
    "laudo_sem_temp_cpu": "No CPU temperature readings (cannot judge the CPU)",
    "laudo_sem_temp_gpu": "No GPU temperature readings (cannot judge the GPU)",
    "laudo_poucos_dados": "Not enough gaming data yet",
}
MANUTENCAO_EN = {"Limpeza de poeira": "dust cleaning", "Pasta térmica da CPU": "new CPU thermal paste",
                 "Pasta térmica da GPU": "new GPU thermal paste", "Cooler novo": "new cooler",
                 "Ventoinha nova": "new fan", "Reorganizei os cabos / fluxo de ar": "rearranged cables / airflow"}


def _v(valor, casas=0, unidade=""):
    return "unknown" if valor is None else f"{valor:.{casas}f}{unidade}"


def _data_iso(ts):
    return time.strftime("%Y-%m-%d", time.localtime(ts))


def _hardware(pecas_dados, manuais):
    d = pecas_dados if pecas_dados and "erro" not in pecas_dados else {}
    cpu = (d.get("cpu") or [{}])[0]
    ignorar = ("microsoft basic", "remote", "virtual", "parsec", "meta", "citrix")
    gpus = [g["nome"] for g in d.get("gpu") or [] if g.get("nome")
            and not any(i in g["nome"].lower() for i in ignorar)]
    placa = d.get("placa") or {}
    ram = d.get("ram") or []
    so = d.get("so") or {}
    linhas = []
    if cpu.get("nome"):
        linhas.append(f"- CPU: {cpu['nome'].strip()} ({cpu.get('nucleos', '?')} cores / "
                      f"{cpu.get('threads', '?')} threads)")
    else:
        linhas.append("- CPU: unknown")
    linhas.append(f"- GPU: {', '.join(gpus) if gpus else 'unknown'}")
    mb = f"{placa.get('fabricante', '')} {placa.get('modelo', '')}".strip()
    linhas.append(f"- Motherboard: {mb or 'unknown'}")
    if ram:
        total = sum(m.get("bytes") or 0 for m in ram) / 2**30
        linhas.append(f"- RAM: {total:.0f} GB in {len(ram)} stick(s), rated {ram[0].get('mhz') or '?'} MHz, "
                      f"running at {ram[0].get('mhz_atual') or '?'} MHz")
    else:
        linhas.append("- RAM: unknown")
    for chave, rotulo in (("cooler", "Cooler"), ("gabinete", "Case"), ("fonte", "PSU")):
        linhas.append(f"- {rotulo}: {(manuais or {}).get(chave) or 'unknown'}")
    linhas.append(f"- OS: {(so.get('nome') or 'unknown')}" + (f" (build {so['build']})" if so.get("build") else ""))
    return linhas


def _medidas(m):
    linhas = [f"- Gaming time: {m['horas_jogo']:.1f} h; readings: {m['amostras']} "
              f"({m['amostras_jogo']} while gaming, one every 10 s)"]
    for comp in ("cpu", "gpu"):
        c, lim, nome = m[comp], m["limites"][comp], comp.upper()
        linhas += [
            f"- {nome} in-game temperature: max {_v(c['max'], 1, ' °C')}, median {_v(c['mediana'], 1, ' °C')}, "
            f"p95 {_v(c['p95'], 1, ' °C')}; above the {lim} °C limit {_v(c['pct_acima'], 1, '%')} of game time",
            f"- {nome} power: ceiling ~{_v(c['teto_w'], 1, ' W')} (p98); temperature rises "
            f"{_v(c['c_por_w'], 2, ' °C per W')}; predicted temperature at the ceiling {_v(c['temp_no_teto'], 1, ' °C')}",
            f"- {nome} usage while above the limit (median): {_v(c['uso_quente'], 0, '%')}; flagged as the "
            f"limiting factor in {_v(c['pct_limitando'], 1, '%')} of game readings; idle temperature (median): "
            f"{_v(c['ociosa'], 1, ' °C')}",
        ]
    for comp, dif in (m.get("tendencia") or {}).items():
        linhas.append(f"- {comp} trend, last 7 days vs the 7 before, same load: {_v(dif, 1, ' °C')}")
    if m["jogos"]:
        linhas.append("- Per game (median while playing):")
        for j in m["jogos"]:
            linhas.append(f"  - {j['jogo']}: {j['horas']:.1f} h, CPU {_v(j['cpu_med'], 0, ' °C')} at "
                          f"{_v(j['cpu_w_med'], 0, ' W')}, GPU {_v(j['gpu_med'], 0, ' °C')} at {_v(j['gpu_w_med'], 0, ' W')}")
    return linhas


def prompt_ia(m, achados, pecas_dados, manuais, idioma):
    """Texto pronto (em ingles) para o usuario colar numa IA."""
    lingua = IDIOMAS_IA.get(idioma, "English")
    p = ["## Request",
         "You are a PC hardware troubleshooting expert. My PC gets hot while gaming. Below is data "
         "recorded by ColdMonitor, a hardware monitor on my PC. Using it, tell me the most likely cause, "
         "how to confirm it, and the fixes ordered from free to most expensive. Do not invent data: if "
         f"something is missing, say so or ask me. Reply in {lingua}.",
         "", "## Hardware", *_hardware(pecas_dados, manuais),
         "", f"## Measurements (last {m['dias']} days)",
         f"Temperature limits set in the app: CPU {m['limites']['cpu']} °C, GPU {m['limites']['gpu']} °C.",
         *_medidas(m),
         "", "## Recent gaming sessions"]
    if m["sessoes"]:
        for s in m["sessoes"]:
            p.append(f"- {s['jogo']}, {_data_iso(s['inicio'])}, {s['min']:.0f} min: CPU max/avg "
                     f"{_v(s['cpu_max'])}/{_v(s['cpu_med'])} °C, GPU max/avg {_v(s['gpu_max'])}/{_v(s['gpu_med'])} °C, "
                     f"usage CPU/GPU {_v(s['cpu_uso'])}/{_v(s['gpu_uso'])}%, FPS {_v(s['fps'])}")
    else:
        p.append("- none recorded")
    p += ["", "## Maintenance"]
    man = m.get("manutencao")
    if man:
        # so os itens fixos da lista; texto livre do usuario nao vai (pode ter nome de pessoa)
        itens = [MANUTENCAO_EN.get(x, "other (user note)") for x in (man["nota"] or "").split("; ") if x]
        p.append(f"- Last maintenance: {_data_iso(man['ts'])} ({', '.join(itens) or 'no details'})")
        for comp, dif in man["efeito"].items():
            p.append(f"- {comp} change after it, same load: {_v(dif, 1, ' °C')} (negative = cooler)")
    else:
        p.append("- none recorded")
    p += ["", "## ColdMonitor's hypotheses (verify, don't assume)"]
    p += [f"- {HIPOTESES.get(a.chave, a.chave)}" for a in achados]
    p += ["", "## If you need more info, ask me about",
          "- The exact CPU cooler model and how it is mounted",
          "- The case model and each fan's position and direction (intake or exhaust)",
          "- Whether every fan is plugged in and spinning (BIOS fan readings)",
          "- Room temperature"]
    return "\n".join(p)
