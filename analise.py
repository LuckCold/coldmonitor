"""Inteligencia do ColdMonitor: historico, diagnostico, energia, sessoes de jogo e tendencias.

Nada aqui depende de interface: recebe "amostras" (dicts) e devolve dados/achados.
Os textos passam por idiomas.t() (o texto em portugues e a chave da traducao).
"""
import sqlite3
import statistics
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta

import idiomas
from idiomas import n, t, moeda

NIVEIS = {"critico": 0, "atencao": 1, "ok": 2, "info": 3}  # ordem de exibicao


@dataclass
class Achado:
    nivel: str      # critico | atencao | info | ok
    titulo: str
    texto: str
    acao: str = ""
    chave: str = ""


# ---------------------------------------------------------------- amostra
def montar_amostra(ts, s, g, cpu_t, sensores, jogo, fps=None):
    """Junta tudo que as analises precisam num dict simples. fps: estado do MedidorFPS."""
    fps = fps or {}
    a = {"ts": ts, "cpu_temp": cpu_t, "cpu_uso": s["cpu_uso"], "ram": s["ram_pct"],
         "fps": fps.get("fps"), "fps_low": fps.get("fps_1low"), "lim_gpu": fps.get("gpu"),
         "lim_cpu": fps.get("cpu"),
         "disco_pct": s["disco_pct"], "disco_livre": s["disco_livre"],
         "gpu_temp": g["temp"] if g else None, "gpu_uso": g["uso"] if g else None,
         "gpu_w": g["watts"] if g else None, "cpu_w": None, "gpu_hot": None, "cpu_core": None,
         "placa_temp": None, "fans": {}, "ssds": [], "jogo": jogo}
    placa, ssd = [], {}
    for x in sensores:
        tipo, hw, nome = x["tipo"], x["hw_tipo"], x["nome"]
        if tipo == "Power" and hw.startswith("Cpu") and "package" in nome.lower():
            a["cpu_w"] = x["valor"]
        elif tipo == "Load" and hw.startswith("Cpu") and nome == "CPU Core Max":
            a["cpu_core"] = x["valor"]  # nucleo mais carregado (jogos costumam travar em 1 nucleo)
        elif tipo == "Temperature" and hw.startswith("Gpu") and "hot spot" in nome.lower():
            a["gpu_hot"] = x["valor"]
        elif tipo == "Temperature" and hw == "SuperIO":
            placa.append(x["valor"])
        elif tipo == "Fan" and hw == "SuperIO":
            a["fans"][f"{x['hw'].split(' › ')[-1]} {nome}"] = x["valor"]
        elif hw == "Storage" and tipo == "Temperature":
            d = ssd.setdefault(x["hw"], {"nome": x["hw"], "temp": None, "alerta": None, "critico": None})
            nl = nome.lower()
            if "warning" in nl:
                d["alerta"] = x["valor"]
            elif "critical" in nl:
                d["critico"] = x["valor"]
            elif d["temp"] is None or "composite" in nl:
                d["temp"] = x["valor"]
    if placa:
        a["placa_temp"] = max(placa)
    a["ssds"] = [d for d in ssd.values() if d["temp"] is not None]
    return a


# ---------------------------------------------------------------- historico
class Historico:
    """SQLite local: amostras (a cada 10 s), energia por dia, sessoes de jogo e manutencoes."""

    def __init__(self, caminho):
        caminho.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(caminho))
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS amostras (ts REAL PRIMARY KEY, cpu_temp REAL, cpu_uso REAL,
                cpu_w REAL, gpu_temp REAL, gpu_uso REAL, gpu_w REAL, ram REAL, jogo TEXT);
            CREATE TABLE IF NOT EXISTS energia_dia (dia TEXT PRIMARY KEY, kwh REAL, custo REAL);
            CREATE TABLE IF NOT EXISTS energia_cat (dia TEXT, cat TEXT, kwh REAL, custo REAL,
                PRIMARY KEY (dia, cat));
            CREATE TABLE IF NOT EXISTS sessoes (id INTEGER PRIMARY KEY, jogo TEXT, inicio REAL,
                fim REAL, cpu_max REAL, cpu_med REAL, gpu_max REAL, gpu_med REAL, cpu_uso_med REAL,
                gpu_uso_med REAL, kwh REAL, custo REAL);
            CREATE TABLE IF NOT EXISTS manutencoes (ts REAL PRIMARY KEY, nota TEXT);
        """)
        # colunas adicionadas em versoes novas (bancos antigos ganham as colunas vazias)
        for tabela, novas in (("amostras", ("cpu_core", "fps", "fps_low", "lim_gpu", "lim_cpu")),
                              ("sessoes", ("fps_med", "fps_low"))):
            existentes = {c[1] for c in self.db.execute(f"PRAGMA table_info({tabela})")}
            for col in novas:
                if col not in existentes:
                    self.db.execute(f"ALTER TABLE {tabela} ADD COLUMN {col} REAL")
        self.db.commit()
        self.ultimo_registro = 0

    def registrar(self, a, a_cada=10):
        if a["ts"] - self.ultimo_registro < a_cada:
            return
        self.ultimo_registro = a["ts"]
        self.db.execute("INSERT OR REPLACE INTO amostras (ts, cpu_temp, cpu_uso, cpu_w, gpu_temp, "
                        "gpu_uso, gpu_w, ram, jogo, cpu_core, fps, fps_low, lim_gpu, lim_cpu) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (a["ts"], a["cpu_temp"], a["cpu_uso"], a["cpu_w"], a["gpu_temp"],
                         a["gpu_uso"], a["gpu_w"], a["ram"], a["jogo"], a.get("cpu_core"),
                         a.get("fps"), a.get("fps_low"), a.get("lim_gpu"), a.get("lim_cpu")))
        self.db.commit()

    def limpar_antigas(self, dias=120):
        self.db.execute("DELETE FROM amostras WHERE ts < ?", (time.time() - dias * 86400,))
        self.db.commit()

    def manutencoes(self):
        """[(ts, nota), ...] em ordem cronologica."""
        return list(self.db.execute("SELECT ts, nota FROM manutencoes ORDER BY ts"))

    def marcar_manutencao(self, nota=""):
        self.db.execute("INSERT INTO manutencoes VALUES (?, ?)", (time.time(), nota))
        self.db.commit()


# ---------------------------------------------------------------- energia
CATEGORIAS = ("jogos", "uso", "parado")  # jogando / usando o PC / ninguem usando


class Energia:
    """Estimativa de consumo na tomada do PC inteiro:
    (CPU + GPU + resto do PC) / eficiencia da fonte + monitor(es) enquanto a tela esta ligada.
    Cada trecho e separado em jogos, uso normal ou parado (sem teclado/mouse ha 5 min)."""

    def __init__(self, hist, cfg):
        self.hist, self.cfg = hist, cfg
        self.watts = None
        self.watts_monitor = 0.0
        self.categoria = "uso"
        self.ultimo_ts = None
        self.pendente = {}  # categoria -> kWh ainda nao gravados

    def potencia(self, a, tela_ligada=True):
        cpu = a["cpu_w"]
        if cpu is None:  # sem admin: estima pelo uso (TDP tipico de 65 W)
            cpu = 10 + 55 * (a["cpu_uso"] or 0) / 100
        gpu = a["gpu_w"] or 0
        pc = (cpu + gpu + self.cfg["consumo_resto_w"]) / max(0.5, self.cfg["eficiencia_fonte"])
        # o monitor tem fonte propria: nao passa pela eficiencia da fonte do PC
        self.watts_monitor = float(self.cfg.get("monitor_w", 0) or 0) if tela_ligada else 0.0
        return pc + self.watts_monitor

    def tick(self, a, categoria="uso", tela_ligada=True):
        """Retorna o kWh consumido desde a ultima amostra."""
        self.watts = self.potencia(a, tela_ligada)
        self.categoria = categoria if categoria in CATEGORIAS else "uso"
        kwh = 0.0
        if self.ultimo_ts is not None:
            dt = min(a["ts"] - self.ultimo_ts, 30)  # ignora buracos (PC suspenso)
            kwh = self.watts * dt / 3.6e6
        self.ultimo_ts = a["ts"]
        self.pendente[self.categoria] = self.pendente.get(self.categoria, 0.0) + kwh
        if sum(self.pendente.values()) > 0.002:  # grava a cada ~2 Wh
            self.gravar()
        return kwh

    def gravar(self):
        total = sum(self.pendente.values())
        if total <= 0:
            return
        dia = datetime.now().strftime("%Y-%m-%d")
        tarifa = self.cfg["tarifa_kwh"]
        db = self.hist.db
        db.execute("INSERT INTO energia_dia VALUES (?,?,?) ON CONFLICT(dia) DO UPDATE SET "
                   "kwh = kwh + excluded.kwh, custo = custo + excluded.custo", (dia, total, total * tarifa))
        for cat, kwh in self.pendente.items():
            if kwh > 0:
                db.execute("INSERT INTO energia_cat VALUES (?,?,?,?) ON CONFLICT(dia, cat) DO UPDATE SET "
                           "kwh = kwh + excluded.kwh, custo = custo + excluded.custo",
                           (dia, cat, kwh, kwh * tarifa))
        db.commit()
        self.pendente = {}

    def por_dia(self, dias=30):
        """[(datetime, total, jogos, parado), ...] em dinheiro, do mais antigo ao de hoje.
        Dias sem separacao (versoes antigas) contam tudo como uso normal."""
        hoje = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        inicio = (hoje - timedelta(days=dias - 1)).strftime("%Y-%m-%d")
        db = self.hist.db
        tot = dict(db.execute("SELECT dia, custo FROM energia_dia WHERE dia >= ?", (inicio,)))
        cats = {}
        for dia, cat, custo in db.execute("SELECT dia, cat, custo FROM energia_cat WHERE dia >= ?", (inicio,)):
            cats[(dia, cat)] = custo
        tarifa = self.cfg["tarifa_kwh"]
        hoje_s = hoje.strftime("%Y-%m-%d")
        lista = []
        for i in range(dias):
            d = hoje - timedelta(days=dias - 1 - i)
            ds = d.strftime("%Y-%m-%d")
            total = tot.get(ds, 0) or 0
            jogos, parado = cats.get((ds, "jogos"), 0) or 0, cats.get((ds, "parado"), 0) or 0
            if ds == hoje_s:  # inclui o que ainda nao foi gravado
                total += sum(self.pendente.values()) * tarifa
                jogos += self.pendente.get("jogos", 0) * tarifa
                parado += self.pendente.get("parado", 0) * tarifa
            lista.append((d, total, jogos, parado))
        return lista

    def resumo(self):
        hoje = datetime.now()
        db = self.hist.db
        d = db.execute("SELECT kwh, custo FROM energia_dia WHERE dia = ?",
                       (hoje.strftime("%Y-%m-%d"),)).fetchone() or (0, 0)
        m = db.execute("SELECT SUM(kwh), SUM(custo), COUNT(*) FROM energia_dia WHERE dia LIKE ?",
                       (hoje.strftime("%Y-%m-") + "%",)).fetchone()
        m = (m[0] or 0, m[1] or 0, m[2] or 0)
        tarifa = self.cfg["tarifa_kwh"]
        pend = sum(self.pendente.values())
        d = (d[0] + pend, d[1] + pend * tarifa)
        m = (m[0] + pend, m[1] + pend * tarifa, m[2])
        # separacao do mes: jogos e parado gravados; "uso" = o resto (inclui dias de versoes antigas)
        cat_mes = dict(db.execute("SELECT cat, SUM(custo) FROM energia_cat WHERE dia LIKE ? GROUP BY cat",
                                  (hoje.strftime("%Y-%m-") + "%",)))
        jogos_r = (cat_mes.get("jogos") or 0) + self.pendente.get("jogos", 0) * tarifa
        parado_r = (cat_mes.get("parado") or 0) + self.pendente.get("parado", 0) * tarifa
        separacao = {"jogos": jogos_r, "parado": parado_r, "uso": max(0.0, m[1] - jogos_r - parado_r)}
        # projecao: media dos dias com registro no mes x dias do mes
        dias_mes = ((hoje.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)).day
        proj = m[1] / max(1, m[2]) * dias_mes if m[2] else 0
        por_jogo = db.execute(
            "SELECT jogo, SUM(custo), SUM(fim - inicio) FROM sessoes WHERE inicio >= ? "
            "GROUP BY jogo ORDER BY 2 DESC",
            (hoje.replace(day=1, hour=0, minute=0, second=0).timestamp(),)).fetchall()
        return {"watts": self.watts, "reais_hora": (self.watts or 0) / 1000 * tarifa,
                "hoje_kwh": d[0], "hoje_r": d[1], "mes_kwh": m[0], "mes_r": m[1],
                "projecao_r": proj, "por_jogo": por_jogo, "separacao": separacao,
                "watts_monitor": self.watts_monitor, "categoria": self.categoria}


# ---------------------------------------------------------------- sessoes de jogo
class Sessoes:
    """Detecta quando um jogo da lista abre/fecha e grava um resumo da sessao."""

    MINIMO_S = 120     # sessoes menores sao descartadas
    TOLERANCIA_S = 20  # jogo sumiu por menos que isso = mesma sessao

    def __init__(self, hist, cfg):
        self.hist, self.cfg = hist, cfg
        self.atual = None  # dict da sessao em andamento

    def tick(self, a, jogo_rodando, kwh):
        """jogo_rodando: nome do exe do jogo aberto (ou None). Retorna sessao encerrada, se houver."""
        agora = a["ts"]
        encerrada = None
        if self.atual and (jogo_rodando != self.atual["jogo"]):
            if jogo_rodando is None and agora - self.atual["visto"] < self.TOLERANCIA_S:
                return None  # pode ser so um "piscar" do processo
            encerrada = self._fechar()
        if jogo_rodando:
            if not self.atual:
                self.atual = {"jogo": jogo_rodando, "inicio": agora, "cpu": [], "gpu": [],
                              "cpu_uso": [], "gpu_uso": [], "fps": [], "fps_low": [], "kwh": 0.0}
            s = self.atual
            s["visto"] = agora
            s["kwh"] += kwh
            for chave, campo in (("cpu", "cpu_temp"), ("gpu", "gpu_temp"), ("cpu_uso", "cpu_uso"),
                                 ("gpu_uso", "gpu_uso"), ("fps", "fps"), ("fps_low", "fps_low")):
                if a[campo] is not None:
                    s[chave].append(a[campo])
        return encerrada

    def _fechar(self):
        s, self.atual = self.atual, None
        dur = s["visto"] - s["inicio"]
        if dur < self.MINIMO_S:
            return None
        med = lambda v: statistics.fmean(v) if v else None
        mx = lambda v: max(v) if v else None
        custo = s["kwh"] * self.cfg["tarifa_kwh"]
        linha = (s["jogo"], s["inicio"], s["visto"], mx(s["cpu"]), med(s["cpu"]), mx(s["gpu"]),
                 med(s["gpu"]), med(s["cpu_uso"]), med(s["gpu_uso"]), s["kwh"], custo,
                 med(s["fps"]), med(s["fps_low"]))
        self.hist.db.execute("INSERT INTO sessoes (jogo, inicio, fim, cpu_max, cpu_med, gpu_max, "
                             "gpu_med, cpu_uso_med, gpu_uso_med, kwh, custo, fps_med, fps_low) "
                             "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", linha)
        self.hist.db.commit()
        return dict(zip(("jogo", "inicio", "fim", "cpu_max", "cpu_med", "gpu_max", "gpu_med",
                         "cpu_uso_med", "gpu_uso_med", "kwh", "custo", "fps_med", "fps_low"), linha))

    def encerrar(self):
        """Chamado ao fechar o programa: grava a sessao em andamento."""
        return self._fechar() if self.atual else None

    def ultimas(self, qtd=50):
        return self.hist.db.execute(
            "SELECT jogo, inicio, fim, cpu_max, gpu_max, gpu_med, custo, fps_med FROM sessoes "
            "ORDER BY inicio DESC LIMIT ?", (qtd,)).fetchall()


def texto_sessao(s):
    dur = int(s["fim"] - s["inicio"])
    h, m = divmod(dur // 60, 60)
    tempo = f"{h}h{m:02d}" if h else f"{m} min"
    partes = [t("{jogo}: sessão de {tempo}", jogo=s["jogo"].replace(".exe", ""), tempo=tempo)]
    if s.get("fps_med"):
        partes.append(t("{fps} FPS (1% low {low})", fps=f"{s['fps_med']:.0f}",
                        low=f"{s['fps_low']:.0f}" if s.get("fps_low") else "?"))
    if s["cpu_max"] is not None:
        partes.append(t("CPU máx. {v} °C", v=f"{s['cpu_max']:.0f}"))
    if s["gpu_med"] is not None:
        partes.append(t("GPU média {v} °C (máx. {m})", v=f"{s['gpu_med']:.0f}", m=f"{s['gpu_max']:.0f}"))
    partes.append(t("custou {valor}", valor=moeda(s["custo"])))
    return " • ".join(partes)


# ---------------------------------------------------------------- diagnostico
class Diagnostico:
    """Regras que traduzem os numeros em explicacoes e acoes."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.janela = deque(maxlen=150)  # ~5 min de amostras (a cada 2 s)
        self.fan_ja_girou = {}           # ventoinha -> ja passou de 300 RPM nesta execucao?

    def adicionar(self, a):
        self.janela.append(a)
        for nome, rpm in a["fans"].items():
            if rpm > 300:
                self.fan_ja_girou[nome] = True

    def _mediana(self, campo, segundos):
        limite = time.time() - segundos
        v = [a[campo] for a in self.janela if a["ts"] >= limite and a[campo] is not None]
        return (statistics.median(v), len(v)) if v else (None, 0)

    def avaliar(self, eh_admin=True):
        if len(self.janela) < 5:
            return [Achado("info", t("Analisando..."), t("Coletando as primeiras leituras."))]
        a = self.janela[-1]
        lc, lg = self.cfg["limite_cpu"], self.cfg["limite_gpu"]
        achados = []

        cpu_t, qtd = self._mediana("cpu_temp", 120)
        cpu_w, _ = self._mediana("cpu_w", 120)
        if cpu_t is not None and qtd >= 10:
            if cpu_t >= lc:
                txt = t("A CPU está em {temp} °C há pelo menos 2 minutos.", temp=f"{cpu_t:.0f}")
                if cpu_w is not None:
                    txt += " " + t("Ela consome só {w} W, então o problema não é excesso de carga.",
                                   w=f"{cpu_w:.0f}")
                achados.append(Achado(
                    "critico", t("CPU superaquecendo"),
                    txt + " " + t("Acima de ~90 °C ela reduz a própria velocidade (throttling) e o "
                                  "jogo perde desempenho."),
                    t("Limpe a poeira do cooler, verifique se ele está bem encaixado e troque a pasta "
                      "térmica. Se persistir, o cooler é fraco para esta CPU."), "cpu_quente"))
            elif cpu_t >= lc - 10 and cpu_w is not None and cpu_w < 70:
                achados.append(Achado(
                    "atencao", t("CPU mais quente do que deveria"),
                    t("{temp} °C consumindo {w} W. Com um resfriamento em bom estado, essa carga "
                      "costuma ficar abaixo de 75 °C.", temp=f"{cpu_t:.0f}", w=f"{cpu_w:.0f}"),
                    t("Vale limpar o cooler e checar a pasta térmica na próxima manutenção."),
                    "cpu_morna"))

        gpu_t, qtd = self._mediana("gpu_temp", 120)
        if gpu_t is not None and qtd >= 10 and gpu_t >= lg:
            achados.append(Achado(
                "atencao", t("Placa de vídeo quente"),
                t("A GPU está em {temp} °C (limite configurado: {lim} °C).", temp=f"{gpu_t:.0f}", lim=lg),
                t("Confira se as ventoinhas da placa giram, se há poeira e se o gabinete tem ar "
                  "entrando pela frente e saindo por trás."), "gpu_quente"))
        if a["gpu_hot"] and a["gpu_temp"] and (a["gpu_uso"] or 0) > 70:
            delta = a["gpu_hot"] - a["gpu_temp"]
            if delta >= 20:
                achados.append(Achado(
                    "atencao", t("Diferença alta no chip da GPU"),
                    t("O ponto mais quente da GPU (hot spot) está {d} °C acima da média do chip. "
                      "Acima de ~20 °C costuma indicar pasta térmica ressecada ou mal distribuída.",
                      d=f"{delta:.0f}"),
                    t("Se a placa tiver mais de 3 anos, considere trocar a pasta térmica dela."),
                    "gpu_delta"))

        for nome, rpm in a["fans"].items():
            if rpm >= 1:
                continue
            curto = nome.split(" ", 1)[-1]
            if self.fan_ja_girou.get(nome):
                achados.append(Achado(
                    "critico", t("Ventoinha parou ({nome})", nome=curto),
                    t("Ela estava girando e agora marca 0 RPM."),
                    t("Verifique se algo está travando a ventoinha ou se o cabo soltou."),
                    f"fan_parou_{nome}"))
            else:
                achados.append(Achado(
                    "info", t("{nome} sem rotação", nome=curto),
                    t("Esse conector da placa-mãe não mostra rotação. Normalmente significa que não "
                      "há ventoinha ligada nele."),
                    t("Se você tem uma ventoinha de gabinete ligada ali, ela não está girando."),
                    f"fan_zero_{nome}"))

        placa, qtd = self._mediana("placa_temp", 120)
        if placa is not None and qtd >= 10 and placa >= 75:
            achados.append(Achado(
                "atencao", t("Gabinete retendo calor"),
                t("Um sensor da placa-mãe marca {temp} °C. O ar quente da CPU e da GPU não está "
                  "saindo direito.", temp=f"{placa:.0f}"),
                t("Garanta uma ventoinha soprando para fora na traseira e limpe os filtros de poeira."),
                "placa_quente"))

        ram, qtd = self._mediana("ram", 120)
        if ram is not None and qtd >= 10 and ram >= 90:
            achados.append(Achado(
                "atencao", t("Memória RAM quase cheia"),
                t("{p}% da RAM em uso. O Windows passa a usar o disco, e tudo fica mais lento.",
                  p=f"{ram:.0f}"),
                t("Feche abas do navegador e programas que não está usando."), "ram"))

        if a["disco_pct"] >= 90:
            achados.append(Achado(
                "critico" if a["disco_pct"] >= 95 else "atencao", t("Disco do sistema quase cheio"),
                t("Restam só {gb} GB livres no disco do Windows.", gb=f"{a['disco_livre']:.0f}"),
                t("Use a Limpeza de Disco do Windows, esvazie Downloads e desinstale jogos parados."),
                "disco"))

        for d in a["ssds"]:
            alerta = d["alerta"] or 70
            critico = d["critico"] or 80
            if d["temp"] >= alerta:
                achados.append(Achado(
                    "critico" if d["temp"] >= critico else "atencao",
                    t("Disco quente ({nome})", nome=d["nome"]),
                    t("O disco está em {temp} °C (alerta do fabricante: {lim} °C). Discos quentes "
                      "ficam lentos e duram menos.", temp=f"{d['temp']:.0f}", lim=f"{alerta:.0f}"),
                    t("Melhore o fluxo de ar perto dele; SSDs NVMe se beneficiam de um dissipador."),
                    f"ssd_{d['nome']}"))

        if not eh_admin:
            achados.append(Achado("info", t("Diagnóstico incompleto"),
                                  t("Sem administrador, não dá para ler CPU, ventoinhas e placa-mãe."),
                                  t("Abra o monitor pelo atalho do Menu Iniciar."), "admin"))

        if not [x for x in achados if x.nivel in ("critico", "atencao")]:
            achados.insert(0, Achado("ok", t("Tudo certo com o seu PC"),
                                     t("Temperaturas, memória e disco estão em níveis normais."),
                                     chave="ok"))
        achados.sort(key=lambda x: NIVEIS[x.nivel])
        return achados


# ---------------------------------------------------------------- tendencia
class Tendencia:
    """Compara temperaturas com a MESMA carga em periodos diferentes.

    Agrupa as amostras por faixa de consumo (W) e compara a mediana de temperatura
    de cada faixa: assim um dia de jogo pesado nao e confundido com PC esquentando.
    """
    DIAS_JANELA = 7
    MIN_AMOSTRAS = 30   # por faixa, em cada periodo (~5 min de uso naquela carga)
    LIMIAR = 5.0        # graus a mais para alertar

    def __init__(self, hist):
        self.hist = hist

    def _medianas(self, campo_t, campo_w, ini, fim):
        faixas = {}
        for temp, w in self.hist.db.execute(
                f"SELECT {campo_t}, {campo_w} FROM amostras WHERE ts >= ? AND ts < ? "
                f"AND {campo_t} IS NOT NULL AND {campo_w} IS NOT NULL", (ini, fim)):
            if w >= 15:
                faixas.setdefault(int(w // 10) * 10, []).append(temp)
        return {f: (statistics.median(v), len(v)) for f, v in faixas.items()}

    def _por_faixa(self, campo_t, campo_w, ref, atual, minimo):
        a = self._medianas(campo_t, campo_w, *ref)
        b = self._medianas(campo_t, campo_w, *atual)
        linhas = []
        for faixa in sorted(a.keys() & b.keys()):
            (ma, na), (mb, nb) = a[faixa], b[faixa]
            if na >= minimo and nb >= minimo:
                linhas.append((faixa, ma, mb, min(na, nb)))
        return linhas

    @staticmethod
    def _media(linhas):
        peso = sum(q for *_, q in linhas)
        return sum((d - a) * q for _, a, d, q in linhas) / peso if peso else None

    def comparar(self, campo_t, campo_w, ref, atual):
        """Diferenca media (atual - referencia) nas faixas com dados suficientes."""
        linhas = self._por_faixa(campo_t, campo_w, ref, atual, self.MIN_AMOSTRAS)
        return self._media(linhas), sum(q for *_, q in linhas)

    def antes_depois(self, ts):
        """Item 5: [(componente, [(faixa_w, antes, depois, leituras)], diferenca_media)]."""
        dia = 86400
        antes = (ts - self.DIAS_JANELA * dia, ts)
        depois = (ts, min(time.time(), ts + self.DIAS_JANELA * dia))
        saida = []
        for nome, ct, cw in (("CPU", "cpu_temp", "cpu_w"), ("GPU", "gpu_temp", "gpu_w")):
            linhas = self._por_faixa(ct, cw, antes, depois, 10)
            if linhas:
                saida.append((nome, linhas, self._media(linhas)))
        return saida

    def avaliar(self):
        """Retorna (achados, texto_de_status)."""
        db = self.hist.db
        primeiro = db.execute("SELECT MIN(ts) FROM amostras WHERE cpu_w IS NOT NULL").fetchone()[0]
        agora = time.time()
        dia = 86400
        achados = []
        manut = self.hist.manutencoes()
        ultima = manut[-1][0] if manut else None

        # Antes x depois da ultima manutencao
        if ultima and agora - ultima >= dia / 2:
            antes = (ultima - self.DIAS_JANELA * dia, ultima)
            depois = (ultima, agora)
            for nome, ct, cw in (("CPU", "cpu_temp", "cpu_w"), ("GPU", "gpu_temp", "gpu_w")):
                dif, _ = self.comparar(ct, cw, antes, depois)
                if dif is not None and abs(dif) >= 2:
                    melhor = dif < 0
                    achados.append(Achado(
                        "ok" if melhor else "info",
                        t("Efeito da manutenção na {comp}: {dif} °C", comp=nome,
                          dif=("+" if dif > 0 else "") + f"{dif:.0f}"),
                        t("Com a mesma carga, a {comp} está {d} °C mais fria do que antes da "
                          "manutenção de {data}." if melhor else
                          "Com a mesma carga, a {comp} está {d} °C mais quente do que antes da "
                          "manutenção de {data}.", comp=nome, d=f"{abs(dif):.0f}",
                          data=idiomas.data(ultima)), chave=f"manut_{nome}"))

        # Tendencia: ultimos 7 dias x primeira semana desde a manutencao (ou do historico)
        base = ultima or primeiro
        if base is None:
            return achados, t("Coletando histórico (precisa rodar como administrador).")
        dias_dados = (agora - base) / dia
        precisa = 2 * self.DIAS_JANELA
        if dias_dados < precisa:
            return achados, t("Coletando histórico para detectar tendências: {d} de {total} dias.",
                              d=f"{dias_dados:.0f}", total=precisa)
        ref = (base, base + self.DIAS_JANELA * dia)
        atual = (agora - self.DIAS_JANELA * dia, agora)
        status = []
        for nome, ct, cw in (("CPU", "cpu_temp", "cpu_w"), ("GPU", "gpu_temp", "gpu_w")):
            dif, _ = self.comparar(ct, cw, ref, atual)
            if dif is None:
                status.append(t("{comp}: dados insuficientes com a mesma carga", comp=nome))
                continue
            status.append(f"{nome}: {'+' if dif > 0 else ''}{n(dif, 1)} °C")
            if dif >= self.LIMIAR:
                achados.append(Achado(
                    "atencao", t("{comp} esquentando com o tempo", comp=nome),
                    t("Com a mesma carga, a {comp} está {d} °C mais quente que em {data}. Isso costuma "
                      "ser poeira acumulando ou pasta térmica envelhecendo.", comp=nome,
                      d=f"{dif:.0f}", data=idiomas.data(ref[0], ano=False)),
                    t("Faça uma limpeza e, depois, clique em \"Fiz manutenção\" para comparar o "
                      "antes e depois."), f"tendencia_{nome}"))
        return achados, (t("Últimos 7 dias comparados com {data} (mesma carga):",
                           data=idiomas.data(ref[0], ano=False)) + " " + " • ".join(status))
