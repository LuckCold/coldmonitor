"""Proximos upgrades: descobre o gargalo pelo historico de uso e sugere pecas.

Os indices de desempenho vem de benchmarks.json (ver tabela.py), que pode ser
atualizado pela internet sem reinstalar. Sao APROXIMADOS: servem para comparar.
"""
import re
import time
from dataclasses import dataclass, field

from idiomas import n, t

VERSAO_TABELA = "?"
ORIGEM_TABELA = "embutida"


def usar_tabela(d, origem):
    """Troca as tabelas em uso pelas do benchmarks.json carregado."""
    global GPUS, GPUS_ATUAIS, CPUS, CPUS_ATUAIS, VERSAO_TABELA, ORIGEM_TABELA
    GPUS = {k: (v["indice"], v["fonte_w"], v.get("ano")) for k, v in d["gpus"].items()}
    CPUS = {k: (v["indice"], v["soquete"]) for k, v in d["cpus"].items()}
    GPUS_ATUAIS, CPUS_ATUAIS = list(d.get("gpus_atuais", [])), list(d.get("cpus_atuais", []))
    VERSAO_TABELA, ORIGEM_TABELA = d["versao"], origem


# Valores padrao (iguais ao benchmarks.json embutido), usados so se o arquivo faltar.
# GPU: indice relativo (RTX 3060 12 GB = 100), fonte recomendada (W), geracao (ano)
GPUS = {
    "GTX 1650": (50, 350, 2019), "GTX 1660 Super": (70, 450, 2019), "RTX 2060": (88, 500, 2019),
    "RTX 3050": (75, 450, 2022), "RTX 3060": (100, 550, 2021), "RTX 3060 Ti": (125, 600, 2020),
    "RTX 3070": (140, 650, 2020), "RTX 3080": (175, 750, 2020),
    "RTX 4060": (118, 550, 2023), "RTX 4060 Ti": (140, 550, 2023), "RTX 4070": (180, 650, 2023),
    "RTX 4070 Super": (205, 650, 2024), "RTX 4070 Ti Super": (240, 700, 2024),
    "RTX 4080 Super": (290, 750, 2024),
    "RTX 5060": (147, 550, 2025), "RTX 5060 Ti": (165, 600, 2025), "RTX 5070": (215, 650, 2025),
    "RTX 5070 Ti": (270, 750, 2025), "RTX 5080": (310, 850, 2025),
    "RX 6600": (100, 500, 2021), "RX 6650 XT": (115, 550, 2022), "RX 6700 XT": (135, 650, 2021),
    "RX 6750 XT": (142, 650, 2022), "RX 7600": (115, 550, 2023), "RX 7600 XT": (120, 600, 2024),
    "RX 7700 XT": (165, 700, 2023), "RX 7800 XT": (195, 700, 2023),
    "RX 9060 XT": (160, 600, 2025), "RX 9070": (245, 650, 2025), "RX 9070 XT": (275, 750, 2025),
    "Arc B580": (130, 600, 2024),
}
# Sugestoes de GPU atuais (a venda), em ordem de faixa de preco
GPUS_ATUAIS = ["Arc B580", "RTX 5060", "RX 9060 XT", "RTX 5060 Ti", "RTX 5070", "RX 9070",
               "RTX 5070 Ti", "RX 9070 XT", "RTX 5080"]

# CPU: indice para jogos (Ryzen 7 5700X = 100), soquete
CPUS = {
    "Ryzen 5 3600": (75, "AM4"), "Ryzen 5 5500": (82, "AM4"), "Ryzen 5 5600": (92, "AM4"),
    "Ryzen 5 5600X": (95, "AM4"), "Ryzen 7 5700X": (100, "AM4"), "Ryzen 7 5800X": (104, "AM4"),
    "Ryzen 7 5700X3D": (122, "AM4"), "Ryzen 7 5800X3D": (127, "AM4"),
    "Ryzen 5 7600": (120, "AM5"), "Ryzen 5 9600X": (130, "AM5"), "Ryzen 7 7800X3D": (160, "AM5"),
    "Ryzen 7 9800X3D": (175, "AM5"),
    "Core i5-12400F": (95, "LGA1700"), "Core i5-13400F": (105, "LGA1700"),
    "Core i5-14600K": (130, "LGA1700"), "Core i7-14700K": (140, "LGA1700"),
}
CPUS_ATUAIS = ["Ryzen 7 5700X3D", "Ryzen 7 5800X3D", "Core i5-14600K", "Ryzen 5 9600X",
               "Ryzen 7 7800X3D", "Ryzen 7 9800X3D"]


@dataclass
class Opcao:
    nome: str
    ganho: float = None   # fracao (0.35 = +35%)
    nota: str = ""
    busca: str = ""       # termo para pesquisar preco


@dataclass
class Recomendacao:
    prioridade: int       # 1 = fazer primeiro
    titulo: str
    motivo: str
    opcoes: list = field(default_factory=list)


def _achar(nome, tabela):
    """Acha o modelo da tabela dentro do nome detectado (o mais especifico primeiro)."""
    alvo = re.sub(r"[\s\-]+", " ", (nome or "").lower())
    for chave in sorted(tabela, key=len, reverse=True):
        k = re.sub(r"[\s\-]+", " ", chave.lower())
        if re.search(r"(^|\s)" + re.escape(k) + r"($|\s)", alvo):
            return chave
    return None


def gargalos(hist, dias=30):
    """Por jogo: horas analisadas e % do tempo em que GPU / CPU / RAM limitaram."""
    """Usa a medicao por frame do PresentMon quando existe (precisa); senao, estima pelo
    uso de GPU e do nucleo mais carregado da CPU."""
    desde = time.time() - dias * 86400
    linhas = hist.db.execute(
        "SELECT COALESCE(jogo, '*'), gpu_uso, cpu_core, ram, fps, lim_gpu, lim_cpu FROM amostras "
        "WHERE ts >= ? AND gpu_uso IS NOT NULL", (desde,)).fetchall()
    por = {}
    for jogo, gpu, core, ram, fps, lim_gpu, lim_cpu in linhas:
        if jogo == "*" and (gpu or 0) < 60:
            continue  # fora de jogo, so conta uso pesado (ex.: jogo que nao esta na lista)
        d = por.setdefault(jogo, {"n": 0, "gpu": 0, "cpu": 0, "trava": 0, "ram": 0, "ram_max": 0,
                                  "fps": [], "medido": 0})
        d["n"] += 1
        if lim_gpu is not None and lim_cpu is not None:  # medido frame a frame
            d["medido"] += 1
            if fps:
                d["fps"].append(fps)
            if lim_gpu >= 0.5:
                d["gpu"] += 1
            elif lim_cpu >= 0.5:
                d["cpu"] += 1
            else:
                d["trava"] += 1  # FPS travado (limite/V-Sync): o PC tem folga
        elif gpu >= 90:
            d["gpu"] += 1
        elif core is not None and core >= 90 and gpu < 80:
            d["cpu"] += 1
        if ram is not None:
            d["ram_max"] = max(d["ram_max"], ram)
            if ram >= 85:
                d["ram"] += 1
    saida = []
    for jogo, d in por.items():
        if d["n"] < 30:  # menos de ~5 min: pouco para concluir
            continue
        saida.append({"jogo": jogo, "horas": d["n"] * 10 / 3600, "gpu": d["gpu"] / d["n"],
                      "cpu": d["cpu"] / d["n"], "trava": d["trava"] / d["n"],
                      "ram": d["ram"] / d["n"], "ram_max": d["ram_max"], "amostras": d["n"],
                      "fps": sum(d["fps"]) / len(d["fps"]) if d["fps"] else None,
                      "medido": d["medido"] / d["n"]})
    return sorted(saida, key=lambda x: -x["horas"])


def _cpu_quente(hist, dias=30, limite=85):
    """Mediana da CPU com carga de jogo (>= 45 W). None se faltar dado."""
    desde = time.time() - dias * 86400
    v = sorted(r[0] for r in hist.db.execute(
        "SELECT cpu_temp FROM amostras WHERE ts >= ? AND cpu_w >= 45 AND cpu_temp IS NOT NULL", (desde,)))
    if len(v) < 30:
        return None
    return v[len(v) // 2]


def _watts_fonte(texto):
    m = re.search(r"(\d{3,4})\s*w", (texto or "").lower())
    return int(m.group(1)) if m else None


def recomendar(hist, pecas_dados, cfg, ultima_amostra=None, caminhos_jogos=None):
    """Retorna (recomendacoes ordenadas, gargalos por jogo, avisos)."""
    recs, avisos = [], []
    gs = gargalos(hist)
    total = sum(g["amostras"] for g in gs) or 0
    peso = lambda chave: sum(g[chave] * g["amostras"] for g in gs) / total if total else 0
    f_gpu, f_cpu, f_ram = peso("gpu"), peso("cpu"), peso("ram")
    d = pecas_dados or {}
    fonte_w = _watts_fonte((cfg.get("pecas_manuais") or {}).get("fonte"))

    # 1) Resfriamento: CPU quente com carga moderada -> cooler antes de qualquer peca cara
    mediana = _cpu_quente(hist, limite=cfg["limite_cpu"])
    if mediana is not None and mediana >= cfg["limite_cpu"] - 5:
        quente = mediana >= cfg["limite_cpu"]
        recs.append(Recomendacao(1 if quente else 2, t("Cooler melhor para a CPU"),
            (t("Jogando, sua CPU fica em {temp} °C (mediana). Acima de ~90 °C ela perde velocidade: "
               "trocar CPU ou GPU antes de resolver isso desperdiça dinheiro.", temp=f"{mediana:.0f}")
             if quente else
             t("Jogando, sua CPU fica em {temp} °C (mediana), perto do limite. Um cooler melhor "
               "deixa folga para os dias quentes e para jogos mais pesados.", temp=f"{mediana:.0f}")),
            [Opcao(t("Cooler torre com 4 heatpipes (120 mm)"), nota=t("bom custo-benefício"),
                   busca="cooler torre 4 heatpipes 120mm"),
             Opcao(t("Cooler torre duplo ou water cooler 240 mm"), nota=t("para quem quer silêncio"),
                   busca="water cooler 240mm")]))
    fans = (ultima_amostra or {}).get("fans") or {}
    placa = (ultima_amostra or {}).get("placa_temp")
    if any(r < 1 for r in fans.values()) and ((mediana or 0) >= 80 or (placa or 0) >= 70):
        recs.append(Recomendacao(2, t("Ventoinha de exaustão no gabinete"),
            t("Há um conector de ventoinha da placa-mãe sem ventoinha, e o PC esquenta. Uma "
              "ventoinha tirando o ar quente pela traseira é o upgrade mais barato que existe."),
            [Opcao(t("Ventoinha 120 mm (3 ou 4 pinos)"), busca="fan 120mm gabinete")]))

    # 2) Placa de video
    gpu_nome = next((g["nome"] for g in d.get("gpu", []) if _achar(g.get("nome"), GPUS)), None)
    gpu_atual = _achar(gpu_nome, GPUS)
    if gpu_atual and f_gpu >= 0.5:
        idx = GPUS[gpu_atual][0]
        opcoes = []
        for modelo in GPUS_ATUAIS:
            idx_novo, fonte_min, _ = GPUS[modelo]
            if idx_novo >= idx * 1.3 and len(opcoes) < 3:
                nota = t("fonte de {w} W recomendada", w=fonte_min)
                if fonte_w and fonte_w < fonte_min:
                    nota = t("precisa de fonte maior (a sua: {w} W)", w=fonte_w)
                fps_gpu = [g["fps"] for g in gs if g["fps"] and g["gpu"] >= 0.5]
                if fps_gpu:  # FPS real medido nos jogos em que a GPU limita
                    atual = sum(fps_gpu) / len(fps_gpu)
                    nota = t("~{a} → ~{b} FPS", a=f"{atual:.0f}",
                             b=f"{atual * idx_novo / idx:.0f}") + "  •  " + nota
                opcoes.append(Opcao(modelo, idx_novo / idx - 1, nota, busca=f"{modelo} placa de video"))
        if opcoes:
            recs.append(Recomendacao(3 if recs else 1, t("Placa de vídeo"),
                t("Nos seus jogos a {gpu} fica no limite (90%+ de uso) em {p}% do tempo: ela é o gargalo. "
                  "Uma placa mais forte aumenta o FPS quase na mesma proporção.",
                  gpu=gpu_atual, p=f"{f_gpu * 100:.0f}"), opcoes))
        if (d.get("gpu") or [{}])[0].get("hz"):
            avisos.append(t("Antes de gastar: limite o FPS dos jogos a {hz} (a taxa do seu monitor). "
                            "A GPU trabalha menos, esquenta menos e você não perde nada na tela.",
                            hz=d["gpu"][0]["hz"]))

    # 3) Processador
    cpu_nome = (d.get("cpu") or [{}])[0].get("nome")
    cpu_atual = _achar(cpu_nome, CPUS)
    if cpu_atual and f_cpu >= 0.25:
        idx, soquete = CPUS[cpu_atual]
        opcoes = [Opcao(m, CPUS[m][0] / idx - 1,
                        t("mesmo soquete ({s}): troca só o processador", s=soquete) if CPUS[m][1] == soquete
                        else t("exige placa-mãe nova ({s})", s=CPUS[m][1]), busca=f"{m} processador")
                  for m in CPUS_ATUAIS if CPUS[m][0] >= idx * 1.15]
        opcoes.sort(key=lambda o: (CPUS[o.nome][1] != soquete, o.ganho))
        if opcoes:
            recs.append(Recomendacao(3 if recs else 1, t("Processador"),
                t("Em {p}% do tempo de jogo um núcleo da CPU fica em 90%+ enquanto a GPU sobra: o "
                  "processador está segurando o FPS.", p=f"{f_cpu * 100:.0f}"), opcoes[:3]))
            if soquete == "AM4":
                avisos.append(t("Processadores no mesmo soquete podem exigir atualizar a BIOS. Confira "
                                "a lista de CPUs suportadas no site da sua placa-mãe antes de comprar."))

    # 4) Memoria
    ram = d.get("ram") or []
    total_gb = sum(m.get("bytes") or 0 for m in ram) / 2**30
    if f_ram >= 0.2 or (total_gb and total_gb < 15):
        alvo = 32 if total_gb < 31 else 64
        recs.append(Recomendacao(4, t("Mais memória RAM"),
            t("A RAM passa de 85% em {p}% do tempo de jogo. Quando enche, o Windows usa o disco e o "
              "jogo engasga.", p=f"{f_ram * 100:.0f}") if f_ram >= 0.2 else
            t("{gb} GB é pouco para jogos atuais.", gb=f"{total_gb:.0f}"),
            [Opcao(t("Kit {gb} GB (2 pentes iguais)", gb=alvo), busca=f"memoria ram {alvo}gb kit")]))
    elif len(ram) == 1:
        recs.append(Recomendacao(4, t("Segundo pente de RAM (dual channel)"),
            t("Com 1 pente só, a memória roda em single channel e rende quase metade."),
            [Opcao(t("Pente igual ao atual"), busca="memoria ram")]))

    # 5) Disco: jogos instalados em HD
    letras = {v["letra"].upper(): v for v in d.get("volumes", []) if v.get("letra")}
    em_hd = sorted({j for j, c in (caminhos_jogos or {}).items()
                    if c and letras.get(c[0].upper(), {}).get("midia") == "HDD"})
    if em_hd:
        recs.append(Recomendacao(5, t("Jogos no SSD"),
            t("{jogos} está instalado num HD. Num SSD carrega bem mais rápido e trava menos ao abrir "
              "mapas.", jogos=", ".join(j.replace(".exe", "") for j in em_hd)),
            [Opcao(t("Mover o jogo para o SSD que você já tem"), nota=t("grátis, se houver espaço")),
             Opcao(t("SSD NVMe de 1 TB"), busca="ssd nvme 1tb")]))

    for g in gs:  # FPS travado a maior parte do tempo: upgrade nao mudaria nada na tela
        if g["trava"] >= 0.7 and g["fps"]:
            avisos.append(t("{jogo} fica travado em ~{fps} FPS em {p}% do tempo (limite de FPS ou "
                            "V-Sync): o seu PC tem folga, e uma peça nova não aumentaria o FPS que "
                            "você vê.", jogo=g["jogo"].replace(".exe", ""), fps=f"{g['fps']:.0f}",
                            p=f"{g['trava'] * 100:.0f}"))
    if not gs:
        avisos.insert(0, t("Ainda não há histórico de jogo suficiente para descobrir o gargalo. Jogue "
                           "pelo menos 5 minutos com o ColdMonitor aberto (e o jogo na lista em "
                           "Configurações)."))
    recs.sort(key=lambda r: r.prioridade)
    return recs, gs, avisos
