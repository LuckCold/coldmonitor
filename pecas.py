"""Inventario das pecas do PC (CPU, GPU, placa-mae, RAM, discos, sistema, monitores).

Coleta uma vez via WMI/Storage do Windows (PowerShell) e devolve um dict simples.
A analise (dicas) e a montagem do resumo tambem ficam aqui, sem interface.
"""
import json
import subprocess
from datetime import datetime

from idiomas import n, t

NO_WINDOW = 0x08000000

_SCRIPT = r"""
$ErrorActionPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
function D($d) { if ($d) { $d.ToString('yyyy-MM-dd') } }
$r = [ordered]@{}
$r.cpu = @(Get-CimInstance Win32_Processor | ForEach-Object { [ordered]@{
    nome = $_.Name.Trim(); nucleos = $_.NumberOfCores; threads = $_.NumberOfLogicalProcessors
    mhz = $_.MaxClockSpeed; soquete = $_.SocketDesignation } })
$r.gpu = @(Get-CimInstance Win32_VideoController | ForEach-Object { [ordered]@{
    nome = $_.Name; driver = $_.DriverVersion; driver_data = (D $_.DriverDate)
    larg = $_.CurrentHorizontalResolution; alt = $_.CurrentVerticalResolution
    hz = $_.CurrentRefreshRate; ram = $_.AdapterRAM } })
$p = Get-CimInstance Win32_BaseBoard
$b = Get-CimInstance Win32_BIOS
$r.placa = [ordered]@{ fabricante = $p.Manufacturer; modelo = $p.Product
    bios = $b.SMBIOSBIOSVersion; bios_data = (D $b.ReleaseDate) }
$r.ram = @(Get-CimInstance Win32_PhysicalMemory | ForEach-Object { [ordered]@{
    bytes = $_.Capacity; mhz = $_.Speed; mhz_atual = $_.ConfiguredClockSpeed
    fabricante = $_.Manufacturer; modelo = ($_.PartNumber -as [string]).Trim()
    slot = $_.DeviceLocator; banco = $_.BankLabel; tipo = $_.SMBIOSMemoryType } })
$r.slots = (Get-CimInstance Win32_PhysicalMemoryArray | Measure-Object MemoryDevices -Sum).Sum
$o = Get-CimInstance Win32_OperatingSystem
$r.so = [ordered]@{ nome = $o.Caption; versao = $o.Version; build = $o.BuildNumber
    arquitetura = $o.OSArchitecture; instalado = (D $o.InstallDate)
    exibicao = (Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion').DisplayVersion }
$r.discos = @(Get-PhysicalDisk | Sort-Object DeviceId | ForEach-Object {
    $c = $_ | Get-StorageReliabilityCounter
    [ordered]@{ nome = $_.FriendlyName.Trim(); midia = [string]$_.MediaType; barramento = [string]$_.BusType
        bytes = $_.Size; saude = [string]$_.HealthStatus; desgaste = $c.Wear; horas = $c.PowerOnHours
        temp = $c.Temperature; erros_leitura = $c.ReadErrorsUncorrected } })
$r.volumes = @(Get-Partition | Where-Object DriveLetter | ForEach-Object {
    $pd = Get-PhysicalDisk | Where-Object DeviceId -eq ([string]$_.DiskNumber)
    [ordered]@{ letra = [string]$_.DriveLetter; disco = $pd.FriendlyName; midia = [string]$pd.MediaType
        barramento = [string]$pd.BusType } })
$r.monitores = @(Get-CimInstance -Namespace root/wmi WmiMonitorID | ForEach-Object {
    ($_.UserFriendlyName | Where-Object { $_ -ne 0 } | ForEach-Object { [char]$_ }) -join '' } |
    Where-Object { $_ })
$r | ConvertTo-Json -Depth 4 -Compress
"""

# SMBIOSMemoryType -> nome
_TIPOS_RAM = {20: "DDR", 21: "DDR2", 24: "DDR3", 26: "DDR4", 34: "DDR5", 35: "LPDDR5"}


def coletar():
    """Roda o inventario (leva 2-5 s). Retorna dict, ou {"erro": "..."}."""
    try:
        saida = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", _SCRIPT],
            capture_output=True, timeout=60, creationflags=NO_WINDOW)
        dados = json.loads(saida.stdout.decode("utf-8-sig", errors="replace"))
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        return {"erro": str(e)}
    for chave in ("cpu", "gpu", "ram", "discos", "monitores", "volumes"):  # sempre listas
        v = dados.get(chave)
        dados[chave] = [] if v is None else v if isinstance(v, list) else [v]
    dados["coletado_em"] = datetime.now().timestamp()
    return dados


_SAUDE = {"Healthy": "Saudável", "Warning": "Alerta", "Unhealthy": "Com defeito"}


def _saude(s):
    return t(_SAUDE.get(s, s or "?"))


def _data(iso):
    """'2024-03-21' -> data no formato do idioma."""
    try:
        import idiomas
        return idiomas.data(datetime.strptime(iso, "%Y-%m-%d").timestamp())
    except (TypeError, ValueError):
        return "?"


def _gb(b, casas=0):
    """Capacidade de disco: '240 GB', '1 TB', '2 TB'."""
    gb = (b or 0) / 1e9
    if gb < 950:
        return f"{gb:.0f} GB"
    tb = gb / 1000
    return f"{tb:.0f} TB" if abs(tb - round(tb)) < 0.06 else f"{n(tb, 1)} TB"  # 1,02 -> "1 TB"; 1,5 -> "1,5 TB"


def _fab(f):
    return "" if not f or f.lower() in ("unknown", "undefined", "0000") else f


def _gib(b):
    return f"{(b or 0) / 2**30:.0f}"


def _gpus(d):
    """GPUs reais (sem adaptadores virtuais/remotos)."""
    ignorar = ("microsoft basic", "remote", "virtual", "parsec", "meta", "citrix")
    return [g for g in d["gpu"] if g.get("nome") and not any(i in g["nome"].lower() for i in ignorar)]


def tipo_ram(d):
    tipos = {_TIPOS_RAM.get(m.get("tipo")) for m in d["ram"]} - {None}
    return "/".join(sorted(tipos)) or "RAM"


def linhas(d, vram_mb=None):
    """[(grupo, [(item, detalhe), ...]), ...] para a tabela da aba."""
    g = []
    for c in d["cpu"]:
        g.append((t("Processador"), [
            (t("Modelo"), c["nome"]),
            (t("Núcleos / threads"), f"{c['nucleos']} / {c['threads']}"),
            (t("Frequência base"), f"{n(c['mhz'] / 1000, 2)} GHz" if c.get("mhz") else "--"),
            (t("Soquete"), c.get("soquete") or "--")]))
    for i, gp in enumerate(_gpus(d)):
        itens = [(t("Modelo"), gp["nome"])]
        if i == 0 and vram_mb:
            itens.append((t("Memória de vídeo"), f"{vram_mb / 1024:.0f} GB"))
        itens.append((t("Driver"), f"{gp.get('driver') or '--'}  ({_data(gp.get('driver_data'))})"))
        g.append((t("Placa de vídeo"), itens))
    p = d.get("placa") or {}
    g.append((t("Placa-mãe"), [
        (t("Fabricante"), p.get("fabricante") or "--"), (t("Modelo"), p.get("modelo") or "--"),
        (t("BIOS"), f"{p.get('bios') or '--'}  ({_data(p.get('bios_data'))})")]))
    total = sum(m.get("bytes") or 0 for m in d["ram"])
    itens = [(t("Total"), t("{gb} GB {tipo} em {n} de {s} slots", gb=_gib(total), tipo=tipo_ram(d),
                            n=len(d["ram"]), s=d.get("slots") or "?"))]
    for m in d["ram"]:
        vel = f"{m.get('mhz_atual') or '?'} MHz"
        if m.get("mhz") and m.get("mhz_atual") and m["mhz_atual"] < m["mhz"]:
            vel += "  " + t("(suporta {mhz} MHz)", mhz=m["mhz"])
        marca = f"{_fab(m.get('fabricante'))} {m.get('modelo') or ''}".strip()
        itens.append((m.get("slot") or "--",
                      f"{_gib(m.get('bytes'))} GB  •  {vel}" + (f"  •  {marca}" if marca else "")))
    g.append((t("Memória RAM"), itens))
    itens = []
    for k in d["discos"]:
        tipo = "NVMe" if k.get("barramento") == "NVMe" else (k.get("midia") or "?")
        partes = [f"{_gb(k.get('bytes'))} {tipo}", t("saúde: {s}", s=_saude(k.get("saude")))]
        if k.get("desgaste") is not None:
            partes.append(t("desgaste {p}%", p=k["desgaste"]))
        if k.get("horas"):
            partes.append(t("{h} h ligado", h=f"{k['horas']:,}".replace(",", ".")))
        itens.append((k["nome"], "  •  ".join(partes)))
    g.append((t("Discos"), itens or [("--", "--")]))
    so = d.get("so") or {}
    itens = [(t("Windows"), f"{so.get('nome', '--')} {so.get('exibicao') or ''} (build {so.get('build', '?')})".strip()),
             (t("Instalado em"), _data(so.get("instalado")))]
    gp = (_gpus(d) or [{}])[0]
    if gp.get("larg"):
        itens.append((t("Tela principal"), f"{gp['larg']}x{gp['alt']} @ {gp.get('hz') or '?'} Hz"))
    if d["monitores"]:
        itens.append((t("Monitores"), ", ".join(d["monitores"])))
    g.append((t("Sistema"), itens))
    return g


def dicas(d):
    """Achados sobre as pecas: [(nivel, titulo, texto)]. nivel: critico/atencao/info/ok."""
    saida = []
    ram = d["ram"]
    if ram:
        lentos = [m for m in ram if m.get("mhz") and m.get("mhz_atual") and m["mhz_atual"] < m["mhz"] - 50]
        if lentos:
            m = lentos[0]
            saida.append(("atencao", t("RAM abaixo da velocidade que suporta"),
                          t("Sua memória está rodando a {atual} MHz, mas suporta {max} MHz. Ative o "
                            "perfil XMP (Intel) ou DOCP/EXPO (AMD) na BIOS: é desempenho de graça, "
                            "principalmente em jogos.", atual=m["mhz_atual"], max=m["mhz"])))
        if len(ram) == 1:
            saida.append(("info", t("Memória em single channel"),
                          t("Há só 1 pente de RAM. Com 2 pentes iguais (dual channel) a memória fica "
                            "quase 2x mais rápida, o que ajuda bastante em jogos.")))
    for k in d["discos"]:
        if k.get("saude") and k["saude"] != "Healthy":
            saida.append(("critico", t("Disco com problema: {nome}", nome=k["nome"]),
                          t("O Windows marca a saúde deste disco como \"{s}\". Faça backup dos seus "
                            "arquivos o quanto antes.", s=_saude(k["saude"]))))
        elif (k.get("desgaste") or 0) >= 80:
            saida.append(("atencao", t("SSD perto do fim da vida útil: {nome}", nome=k["nome"]),
                          t("O desgaste estimado está em {p}%. Mantenha backup e planeje a troca.",
                            p=k["desgaste"])))
    bios = (d.get("placa") or {}).get("bios_data")
    if bios:
        try:
            anos = (datetime.now() - datetime.strptime(bios, "%Y-%m-%d")).days / 365
            if anos >= 2:
                saida.append(("info", t("BIOS antiga ({anos} anos)", anos=f"{anos:.0f}"),
                              t("Atualizar a BIOS pelo site do fabricante da placa-mãe costuma "
                                "melhorar estabilidade e compatibilidade. Faça com calma e sem "
                                "desligar o PC no meio.")))
        except ValueError:
            pass
    if not [x for x in saida if x[0] in ("critico", "atencao")]:
        saida.insert(0, ("ok", t("Peças sem problemas aparentes"),
                         t("Discos saudáveis e memória na velocidade certa.")))
    return saida


def resumo(d, manuais, vram_mb=None):
    """Texto para colar em forum/Discord/anuncio."""
    l = ["ColdMonitor — " + t("Meu PC")]
    for c in d["cpu"]:
        l.append(f"CPU: {c['nome']} ({c['nucleos']}C/{c['threads']}T)")
    for i, g in enumerate(_gpus(d)):
        l.append(f"GPU: {g['nome']}" + (f" {vram_mb / 1024:.0f} GB" if i == 0 and vram_mb else ""))
    p = d.get("placa") or {}
    l.append(f"{t('Placa-mãe')}: {p.get('fabricante', '')} {p.get('modelo', '')}".strip())
    if d["ram"]:
        total = sum(m.get("bytes") or 0 for m in d["ram"])
        mods = f"{len(d['ram'])}x{_gib(d['ram'][0].get('bytes'))} GB"
        mhz = d["ram"][0].get("mhz_atual") or d["ram"][0].get("mhz")
        l.append(f"RAM: {_gib(total)} GB ({mods}) {tipo_ram(d)} {mhz} MHz")
    for k in d["discos"]:
        tipo = "NVMe" if k.get("barramento") == "NVMe" else (k.get("midia") or "")
        l.append(f"{t('Disco')}: {k['nome']} ({_gb(k.get('bytes'))} {tipo})")
    for chave, rotulo in (("fonte", "Fonte"), ("cooler", "Cooler"), ("gabinete", "Gabinete")):
        if manuais.get(chave):
            l.append(f"{t(rotulo)}: {manuais[chave]}")
    so = d.get("so") or {}
    if so.get("nome"):
        l.append(f"{t('Sistema')}: {so['nome']} {so.get('exibicao') or ''}".strip())
    return "\n".join(l)
