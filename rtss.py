"""Overlay dentro do jogo pelo RivaTuner Statistics Server (RTSS), quando ele estiver aberto.

O RTSS desenha o texto dentro do proprio jogo (funciona em tela cheia exclusiva e em qualquer
API). Outros programas escrevem nele pela memoria compartilhada "RTSSSharedMemoryV2" -- e a
mesma via usada por HWiNFO, AIDA64 e MSI Afterburner. Nada e injetado no jogo pelo ColdMonitor.

Layout (RTSSSharedMemory.h do SDK do RTSS):
  cabecalho: dwSignature 'RTSS', dwVersion, dwAppEntrySize, dwAppArrOffset, dwAppArrSize,
             dwOSDEntrySize, dwOSDArrOffset, dwOSDArrSize, dwOSDFrame, dwBusy (v2.14+)
  entrada de OSD: szOSD[256], szOSDOwner[256], szOSDEx[4096] (v2.7+), buffer[262144] (v2.12+),
                  szOSDEx2[32768] (v2.20+, o unico lido pelo RTSS 7.3)
"""
import ctypes
import ctypes.wintypes as wt
import struct

NOME = "RTSSSharedMemoryV2"
DONO = b"ColdMonitor"
_ASSINATURA = 0x52545353  # 'RTSS'
_FILE_MAP_ALL_ACCESS = 0xF001F
# v2.20+: depois de szOSDEx[4096] vem buffer[262144] (graficos) e szOSDEx2[32768]
_OFS_EX2 = 256 + 256 + 4096 + 262144
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.OpenFileMappingW.restype = wt.HANDLE
_k32.OpenFileMappingW.argtypes = [wt.DWORD, wt.BOOL, wt.LPCWSTR]
_k32.MapViewOfFile.restype = ctypes.c_void_p
_k32.MapViewOfFile.argtypes = [wt.HANDLE, wt.DWORD, wt.DWORD, wt.DWORD, ctypes.c_size_t]
_k32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
_k32.CloseHandle.argtypes = [wt.HANDLE]

# caracteres que a fonte do RTSS (texto ANSI) nao tem
_TROCAS = {"│": "|", "↓": "D ", "↑": "U ", "❄": "*", "•": "·", "🔒": ""}


def com_cores(partes):
    """[(texto, '#rrggbb'), ...] -> texto com as tags de cor do RTSS (<C=RRGGBB>), para o
    overlay dentro do jogo ter as mesmas cores do overlay do ColdMonitor."""
    saida, atual = [], None
    for texto, cor in partes:
        if not texto:
            continue
        cor = (cor or "").lstrip("#").upper()
        if len(cor) == 6 and cor != atual:
            saida.append(f"<C={cor}>")
            atual = cor
        saida.append(texto)
    return ("".join(saida) + "<C>").strip() if saida else ""


def _texto_ansi(texto):
    for a, b in _TROCAS.items():
        texto = texto.replace(a, b)
    return texto.encode("cp1252", "replace")


class RTSS:
    def __init__(self):
        self._entrada = None  # endereco da nossa entrada de OSD (para limpar ao sair)
        self._ultimo = None

    def _abrir(self):
        h = _k32.OpenFileMappingW(_FILE_MAP_ALL_ACCESS, False, NOME)
        if not h:
            return None, None
        base = _k32.MapViewOfFile(h, _FILE_MAP_ALL_ACCESS, 0, 0, 0)
        if not base:
            _k32.CloseHandle(h)
            return None, None
        return h, base

    @staticmethod
    def _fechar(h, base):
        _k32.UnmapViewOfFile(base)
        _k32.CloseHandle(h)

    @staticmethod
    def _cabecalho(base):
        return struct.unpack_from("<10I", ctypes.string_at(base, 40))

    def disponivel(self):
        """True se o RTSS esta aberto (com versao compativel)."""
        h, base = self._abrir()
        if not h:
            return False
        try:
            assinatura, versao = self._cabecalho(base)[:2]
            return assinatura == _ASSINATURA and versao >= 0x00020000
        finally:
            self._fechar(h, base)

    def escrever(self, texto):
        """Mostra o texto no OSD do RTSS. Retorna True se conseguiu."""
        dados = _texto_ansi(texto)
        if dados == self._ultimo and self._entrada:
            return True
        h, base = self._abrir()
        if not h:
            self._entrada = None
            return False
        try:
            (assinatura, versao, _, _, _, tam_entrada, ofs_osd, qtd_osd, quadro, ocupado) = self._cabecalho(base)
            if assinatura != _ASSINATURA or versao < 0x00020000:
                return False
            usa_trava = versao >= 0x0002000E
            if usa_trava:
                if ocupado & 1:
                    return False  # outro programa escrevendo agora: tenta no proximo ciclo
                ctypes.c_uint32.from_address(base + 36).value = ocupado | 1
            try:
                entrada = None
                for passo in (0, 1):  # 1o: a entrada que ja e nossa; 2o: uma livre
                    for i in range(1, qtd_osd):  # a entrada 0 e do proprio RTSS
                        e = base + ofs_osd + i * tam_entrada
                        dono = ctypes.string_at(e + 256, 256).split(b"\0", 1)[0]
                        if (passo == 0 and dono == DONO) or (passo == 1 and not dono):
                            entrada = e
                            break
                    if entrada:
                        break
                if not entrada:
                    return False  # todas as entradas ocupadas por outros programas
                if ctypes.string_at(entrada + 256, 1) == b"\0":
                    ctypes.memmove(entrada + 256, DONO + b"\0", len(DONO) + 1)
                if versao >= 0x00020014 and tam_entrada >= _OFS_EX2 + 32768:
                    campo, tam = entrada + _OFS_EX2, 32768  # RTSS 7.3+: so le o szOSDEx2
                elif versao >= 0x00020007:
                    campo, tam = entrada + 512, 4096
                else:
                    campo, tam = entrada, 256
                bruto = dados[:tam - 1] + b"\0"
                ctypes.memmove(campo, bruto, len(bruto))
                ctypes.c_uint32.from_address(base + 32).value = (quadro + 1) & 0xFFFFFFFF
                self._entrada, self._ultimo = True, dados
                return True
            finally:
                if usa_trava:
                    ctypes.c_uint32.from_address(base + 36).value = 0
        finally:
            self._fechar(h, base)

    def limpar(self):
        """Tira o texto do ColdMonitor do RTSS e libera a entrada."""
        if not self._entrada:
            return
        self._entrada, self._ultimo = None, None
        h, base = self._abrir()
        if not h:
            return
        try:
            assinatura, versao, _, _, _, tam_entrada, ofs_osd, qtd_osd, quadro, _ = self._cabecalho(base)
            if assinatura != _ASSINATURA:
                return
            for i in range(1, qtd_osd):
                e = base + ofs_osd + i * tam_entrada
                if ctypes.string_at(e + 256, 256).split(b"\0", 1)[0] == DONO:
                    ctypes.memset(e, 0, 512 + (4096 if versao >= 0x00020007 else 0))
                    if tam_entrada >= _OFS_EX2 + 32768:
                        ctypes.memset(e + _OFS_EX2, 0, 32768)
                    ctypes.c_uint32.from_address(base + 32).value = (quadro + 1) & 0xFFFFFFFF
        finally:
            self._fechar(h, base)


def tela_cheia_exclusiva():
    """True se um programa Direct3D esta em tela cheia exclusiva (o overlay em janela nao
    aparece por cima). QUNS_RUNNING_D3D_FULL_SCREEN = 3."""
    estado = ctypes.c_int()
    try:
        if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(estado)) == 0:
            return estado.value == 3
    except OSError:
        pass
    return False
