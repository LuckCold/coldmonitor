"""Teste de estabilidade do processador (prototipo).

Como funciona:
- Um processo por nucleo logico, cada um preso ao seu nucleo, multiplica matrizes fixas
  (numpy/OpenBLAS: contas AVX/FMA, as que mais esquentam) e confere se o resultado sai
  SEMPRE igual. Numa CPU estavel ele nunca muda; um resultado diferente = erro de calculo
  (overclock, undervolt, tensao baixa, calor demais).
- Todos os processos usam as mesmas matrizes: o resultado de referencia tem que ser igual em
  todos os nucleos. Um nucleo que discorda dos outros tambem conta como erro.
- O controle (TesteCPU) recebe as leituras dos sensores do app, para o teste sozinho se a CPU
  passar do limite de seguranca, le os erros de hardware do Windows (WHEA) e da o veredito.

Os trabalhadores contam o progresso em arquivinhos JSON (o .exe do ColdMonitor nao tem console,
entao nao da para confiar em stdout).
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from statistics import median

import psutil

LIMITE_SEGURANCA = 95        # °C: para o teste na hora
LIMITE_GPU = 90              # °C da GPU (o normal sob carga e 65-83)
TAMANHOS = (640, 256)        # duas matrizes: uma pesada nas contas, outra mais nos caches
SEMENTE = 20261204
SEM_SENSOR_MAX = 20          # s sem temperatura da CPU: para (nao e seguro seguir as cegas)
CREATE_NO_WINDOW = 0x08000000
BELOW_NORMAL = 0x00004000    # deixa o mouse e a janela respondendo durante o teste


# ---------------------------------------------------------------- trabalhador (processo filho)
def _gravar_status(arq, dados):
    """Troca o arquivo de status de uma vez. No Windows a troca falha se o app estiver lendo o
    arquivo naquele instante: tenta de novo e, se continuar ocupado, pula (vem outro em 1 s)."""
    tmp = arq + ".tmp"
    with open(tmp, "w", encoding="ascii") as f:
        json.dump(dados, f)
    for tentativa in range(20):
        try:
            os.replace(tmp, arq)
            return
        except PermissionError:
            time.sleep(0.005 * (tentativa + 1))


# Modo jogo: as fases se repetem; cada papel trabalha uma fracao do tempo em cada fase
FASES_JOGO = (("menu", 15), ("carregando", 12), ("jogando", 60), ("pico", 6), ("jogando", 45),
              ("pico", 6), ("jogando", 30), ("carregando", 10))
CARGA_JOGO = {"menu": {"cpu": 0.10, "gpu": 0.30, "ram": 0.0},
              "carregando": {"cpu": 1.0, "gpu": 0.15, "ram": 1.0},
              "jogando": {"cpu": 0.6, "gpu": 1.0, "ram": 0.25},
              "pico": {"cpu": 1.0, "gpu": 1.0, "ram": 1.0}}


def fase_jogo(decorrido):
    ciclo = sum(d for _, d in FASES_JOGO)
    t = decorrido % ciclo
    for nome, dur in FASES_JOGO:
        if t < dur:
            return nome
        t -= dur
    return FASES_JOGO[0][0]


class Ritmo:
    """No modo jogo, depois de cada pedaco de trabalho, dorme o necessario para a carga da fase."""

    def __init__(self, papel, inicio):
        self.papel, self.inicio = papel, inicio

    @classmethod
    def do_ambiente(cls, papel):
        inicio = os.environ.get("COLDMONITOR_JOGO_INICIO")
        return cls(papel, float(inicio)) if inicio else None

    def fase(self):
        return fase_jogo(time.time() - self.inicio)

    def pausar(self, trabalhou_s):
        carga = CARGA_JOGO[self.fase()][self.papel]
        if carga >= 1:
            return
        time.sleep(0.25 if carga <= 0 else min(0.5, trabalhou_s * (1 - carga) / carga))


def trabalho(args):
    """Processo filho. Qualquer erro vira um arquivo na pasta do teste (o controle junta no log):
    erro<i>.txt = excecao do Python; falha<i>.txt = queda nativa (ex.: driver de video)."""
    indice, pasta = args[0], args[2]
    import faulthandler
    import traceback
    try:
        queda = open(os.path.join(pasta, f"falha{indice}.txt"), "w", encoding="utf-8")
        faulthandler.enable(queda)
    except OSError:
        pass
    try:
        _trabalho(args)
    except Exception as e:  # noqa: BLE001
        try:
            with open(os.path.join(pasta, f"erro{indice}.txt"), "w", encoding="utf-8") as f:
                f.write(traceback.format_exc())
            arq = os.path.join(pasta, f"t{indice}.json")
            try:
                with open(arq, encoding="ascii") as f:
                    st = json.load(f)
            except (OSError, ValueError):
                st = {"cpu": int(indice), "it": 0, "erros": 0, "ref": "?"}
            st["excecao"] = f"{type(e).__name__}: {e}"[:300]
            _gravar_status(arq, st)
        finally:
            sys.exit(3)


def _trabalho(args):
    """indice segundos pasta pid_pai [gpu | ram mb]."""
    if args[4:5] == ["gpu"]:
        return trabalho_gpu(int(args[0]), float(args[1]), args[2], int(args[3]))
    if args[4:5] == ["ram"]:
        return trabalho_ram(int(args[0]), float(args[1]), args[2], int(args[3]), int(args[5]))
    indice, segundos, pasta, pid_pai = int(args[0]), float(args[1]), args[2], int(args[3])
    os.environ["OPENBLAS_NUM_THREADS"] = "1"   # 1 thread por processo: cada um no seu nucleo
    os.environ["OMP_NUM_THREADS"] = "1"
    try:
        psutil.Process().cpu_affinity([indice])
    except (psutil.Error, ValueError, OSError):
        pass
    import numpy as np

    rnd = np.random.default_rng(SEMENTE)
    pares = [(rnd.standard_normal((n, n)), rnd.standard_normal((n, n))) for n in TAMANHOS]

    def calcular(a, b):
        return a @ b

    # referencia: calcula duas vezes e so aceita quando as duas batem (um erro logo no
    # comeco nao pode virar a "resposta certa")
    refs, erros = [], 0
    for a, b in pares:
        while True:
            r1, r2 = calcular(a, b), calcular(a, b)
            if np.array_equal(r1, r2):
                refs.append(r1)
                break
            erros += 1
    assinatura = hashlib.sha1(b"".join(r.tobytes() for r in refs)).hexdigest()

    arq = os.path.join(pasta, f"t{indice}.json")
    fim = time.time() + segundos
    iteracoes, proxima_escrita, proximo_pai = 0, 0.0, 0.0
    # so para testar o proprio teste: COLDMONITOR_SIMULAR_ERRO=<nucleo> estraga 1 resultado
    simular = os.environ.get("COLDMONITOR_SIMULAR_ERRO") == str(indice)
    ritmo = Ritmo.do_ambiente("cpu")
    excecao_simulada = os.environ.get("COLDMONITOR_SIMULAR_EXCECAO") == str(indice)
    while True:
        t0 = time.perf_counter()
        for (a, b), ref in zip(pares, refs):
            c = calcular(a, b)
            if simular and iteracoes == 50:
                c[7, 7] = np.nextafter(c[7, 7], np.inf)   # 1 bit diferente, como um erro real
            if not np.array_equal(c, ref):
                erros += 1
            iteracoes += 1
        if excecao_simulada and iteracoes >= 200:   # so para testar o log de erro do proprio teste
            raise RuntimeError("erro simulado no trabalhador")
        if ritmo:
            ritmo.pausar(time.perf_counter() - t0)
        agora = time.time()
        if agora >= proxima_escrita or agora >= fim:
            proxima_escrita = agora + 1
            _gravar_status(arq, {"cpu": indice, "it": iteracoes, "erros": erros, "ref": assinatura, "t": agora})
        if agora >= fim:
            return
        if agora >= proximo_pai:          # o ColdMonitor fechou ou travou: para junto
            proximo_pai = agora + 3
            if not psutil.pid_exists(pid_pai):
                return


SEGMENTO = 4 * 1024 * 1024      # palavras de 64 bits por pedaco (32 MB): os temporarios ficam pequenos
DOURADO = 0x9E3779B97F4A7C15    # mistura os bits do endereco (padrao "aleatorio" sem guardar nada)


def _padrao(np, tipo, idx, semente):
    """Valor esperado em cada palavra. idx: posicoes (uint64). Mesma conta na escrita e na conferencia."""
    if tipo == 0:                                   # o proprio endereco: pega erro de enderecamento
        return idx ^ np.uint64(semente)
    if tipo == 1:
        return ~(idx ^ np.uint64(semente))
    if tipo in (2, 3):                              # pseudoaleatorio, muda a cada volta
        x = (idx + np.uint64(semente)) * np.uint64(DOURADO)
        x ^= x >> np.uint64(29)
        return x if tipo == 2 else ~x
    if tipo == 4:                                   # xadrez: bits vizinhos opostos
        return np.where(idx & np.uint64(1), np.uint64(0x5555555555555555), np.uint64(0xAAAAAAAAAAAAAAAA))
    return np.uint64(1) << (idx & np.uint64(63))    # bit andando


PADROES = 6


def trabalho_ram(indice, segundos, pasta, pid_pai, mb):
    """Enche um bloco da RAM com um padrao, depois le tudo de volta e confere. O bloco inteiro e
    escrito antes de conferir: o dado fica parado na memoria um tempo, como no uso real."""
    import numpy as np
    arq = os.path.join(pasta, f"t{indice}.json")
    fim = time.time() + segundos
    palavras = max(SEGMENTO, mb * 1024 * 1024 // 8 // SEGMENTO * SEGMENTO)
    try:
        mem = np.empty(palavras, dtype=np.uint64)
        base = np.arange(SEGMENTO, dtype=np.uint64)
    except MemoryError:
        _gravar_status(arq, {"cpu": indice, "it": 0, "erros": 0, "ref": "ram", "mb": 0, "gb": 0,
                             "sem_memoria": True, "t": time.time()})
        return
    simular = os.environ.get("COLDMONITOR_SIMULAR_ERRO") == str(indice)
    estado = {"cpu": indice, "it": 0, "erros": 0, "ref": "ram", "mb": palavras * 8 // 2**20, "gb": 0.0,
              "t": time.time()}
    proximo = {"escrita": 0.0, "pai": 0.0, "t0": time.perf_counter()}
    gb_seg = SEGMENTO * 8 / 2**30
    ritmo = Ritmo.do_ambiente("ram")

    def checar():
        """Status a cada 1 s; False quando e hora de parar."""
        if ritmo:
            ritmo.pausar(time.perf_counter() - proximo["t0"])
            proximo["t0"] = time.perf_counter()
        agora = time.time()
        if agora >= proximo["escrita"]:
            proximo["escrita"] = agora + 1
            estado["t"] = agora
            _gravar_status(arq, estado)
        if agora >= fim:
            _gravar_status(arq, dict(estado, t=agora))
            return False
        if agora >= proximo["pai"]:
            proximo["pai"] = agora + 3
            if not psutil.pid_exists(pid_pai):
                return False
        return True

    volta = 0
    try:
        while True:
            for tipo in range(PADROES):
                semente = (SEMENTE * (volta + 1) + tipo * 7919 + indice * 104729) & 0xFFFFFFFF
                for ini in range(0, palavras, SEGMENTO):        # escreve o bloco todo
                    mem[ini:ini + SEGMENTO] = _padrao(np, tipo, base + np.uint64(ini), semente)
                    if not checar():
                        return
                if simular and volta == 0 and tipo == 0:
                    mem[12345] ^= np.uint64(1 << 17)            # 1 bit trocado, como um pente com defeito
                for ini in range(0, palavras, SEGMENTO):        # e so depois confere
                    esperado = _padrao(np, tipo, base + np.uint64(ini), semente)
                    pedaco = mem[ini:ini + SEGMENTO]
                    if not np.array_equal(pedaco, esperado):
                        estado["erros"] += int(np.count_nonzero(pedaco != esperado))
                    estado["gb"] = round(estado["gb"] + gb_seg, 3)
                    if not checar():
                        return
            volta += 1
            estado["it"] = volta
    except MemoryError:                                         # o Windows ficou sem memoria no meio
        _gravar_status(arq, dict(estado, sem_memoria=True, t=time.time()))


GPU_LADO = 1024                 # imagem 1024x1024 RGBA float32 (16 MB por leitura)
GPU_ALVO_MS = 60                # cada quadro leva ~60 ms: carga cheia sem o Windows achar que o driver travou
GPU_ALVO_JOGO_MS = 25           # modo jogo: ~40 quadros/s, com a conferencia de cada um
GPU_SEMENTES = (0.11, 0.37, 0.63, 0.89)


def _fluidez(quadros):
    """FPS medio, 1% low e o FPS do comeco x do fim (para ver se cai com o calor)."""
    ms = [q[1] for q in quadros]
    pior = sorted(ms)[int(len(ms) * 0.99) - 1] if len(ms) >= 100 else max(ms)
    n = max(10, len(ms) // 5)
    return {"fps_med": round(1000 / (sum(ms) / len(ms)), 1), "fps_1low": round(1000 / pior, 1),
            "fps_inicio": round(1000 / (sum(ms[:n]) / n), 1), "fps_fim": round(1000 / (sum(ms[-n:]) / n), 1)}
GPU_SHADER = b"""#version 120
uniform int iters;
uniform float semente;
void main() {
    vec2 p = gl_FragCoord.xy / 1024.0;
    vec4 v = vec4(p, semente, 0.5);
    for (int i = 0; i < iters; i++) {
        v = fract(v * vec4(1.6180339, 1.4142135, 1.7320508, 1.2599210) + v.yzwx * 0.371
                  + vec4(0.1234, 0.5678, 0.9012, 0.3456));
        v += sin(v.wxyz * 6.2831853) * 0.25;
    }
    gl_FragColor = v;
}
"""


class _GL:
    """OpenGL direto pelo opengl32.dll do Windows (sem pacote extra): janela escondida + contexto."""
    api = "OpenGL"

    def __init__(self):
        import ctypes
        from ctypes import wintypes as W
        self.c = c = ctypes
        u32, g32, gl = c.windll.user32, c.windll.gdi32, c.windll.opengl32
        self.gl = gl
        u32.CreateWindowExW.restype = W.HWND
        u32.CreateWindowExW.argtypes = [W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, c.c_int, c.c_int, c.c_int,
                                        c.c_int, W.HWND, W.HMENU, W.HINSTANCE, W.LPVOID]
        u32.GetDC.restype, u32.GetDC.argtypes = W.HDC, [W.HWND]
        self.hwnd = u32.CreateWindowExW(0, "STATIC", "ColdMonitor GPU", 0x80000000, 0, 0, 16, 16,
                                        None, None, None, None)
        hdc = u32.GetDC(self.hwnd)

        class PFD(c.Structure):
            _fields_ = [("nSize", W.WORD), ("nVersion", W.WORD), ("dwFlags", W.DWORD), ("iPixelType", c.c_ubyte),
                        ("cColorBits", c.c_ubyte)] + [(f"r{i}", c.c_ubyte) for i in range(13)] + [
                ("cDepthBits", c.c_ubyte), ("cStencilBits", c.c_ubyte), ("cAuxBuffers", c.c_ubyte),
                ("iLayerType", c.c_ubyte), ("bReserved", c.c_ubyte), ("dwLayerMask", W.DWORD),
                ("dwVisibleMask", W.DWORD), ("dwDamageMask", W.DWORD)]
        pfd = PFD(nSize=c.sizeof(PFD), nVersion=1, dwFlags=0x4 | 0x20 | 0x1, iPixelType=0, cColorBits=32)
        g32.ChoosePixelFormat.argtypes = [W.HDC, c.POINTER(PFD)]
        g32.SetPixelFormat.argtypes = [W.HDC, c.c_int, c.POINTER(PFD)]
        fmt = g32.ChoosePixelFormat(hdc, c.byref(pfd))
        if not fmt or not g32.SetPixelFormat(hdc, fmt, c.byref(pfd)):
            raise RuntimeError("pixel format")
        gl.wglCreateContext.restype, gl.wglCreateContext.argtypes = c.c_void_p, [W.HDC]
        gl.wglMakeCurrent.argtypes = [W.HDC, c.c_void_p]
        ctx = gl.wglCreateContext(hdc)
        if not ctx or not gl.wglMakeCurrent(hdc, ctx):
            raise RuntimeError("contexto OpenGL")
        gl.glGetString.restype = c.c_char_p
        self.renderer = (gl.glGetString(0x1F01) or b"?").decode("ascii", "replace").strip()
        gl.wglGetProcAddress.restype, gl.wglGetProcAddress.argtypes = c.c_void_p, [c.c_char_p]
        F = c.WINFUNCTYPE
        U, I, P = c.c_uint, c.c_int, c.c_void_p

        def ext(nome, res, *args):
            end = gl.wglGetProcAddress(nome.encode())
            if not end or end in (1, 2, 3, -1):
                raise RuntimeError("OpenGL sem " + nome)
            return F(res, *args)(end)
        self.createShader = ext("glCreateShader", U, U)
        self.shaderSource = ext("glShaderSource", None, U, I, c.POINTER(c.c_char_p), P)
        self.compileShader = ext("glCompileShader", None, U)
        self.getShaderiv = ext("glGetShaderiv", None, U, U, c.POINTER(I))
        self.createProgram = ext("glCreateProgram", U)
        self.attachShader = ext("glAttachShader", None, U, U)
        self.linkProgram = ext("glLinkProgram", None, U)
        self.getProgramiv = ext("glGetProgramiv", None, U, U, c.POINTER(I))
        self.useProgram = ext("glUseProgram", None, U)
        self.getUniformLocation = ext("glGetUniformLocation", I, U, c.c_char_p)
        self.uniform1i = ext("glUniform1i", None, I, I)
        self.uniform1f = ext("glUniform1f", None, I, c.c_float)
        self.genFramebuffers = ext("glGenFramebuffers", None, I, c.POINTER(U))
        self.bindFramebuffer = ext("glBindFramebuffer", None, U, U)
        self.framebufferTexture2D = ext("glFramebufferTexture2D", None, U, U, U, U, I)
        self.checkFramebufferStatus = ext("glCheckFramebufferStatus", U, U)
        gl.glRectf.argtypes = [c.c_float] * 4
        gl.glReadPixels.argtypes = [I, I, I, I, U, U, P]
        gl.glTexImage2D.argtypes = [U, I, I, I, I, I, U, U, P]

    def preparar(self, lado):
        c, gl = self.c, self.gl
        sh = self.createShader(0x8B30)
        fonte = c.c_char_p(GPU_SHADER)
        self.shaderSource(sh, 1, c.byref(fonte), None)
        self.compileShader(sh)
        ok = c.c_int()
        self.getShaderiv(sh, 0x8B81, c.byref(ok))
        if not ok.value:
            raise RuntimeError("shader nao compilou")
        prog = self.createProgram()
        self.attachShader(prog, sh)
        self.linkProgram(prog)
        self.getProgramiv(prog, 0x8B82, c.byref(ok))
        if not ok.value:
            raise RuntimeError("shader nao ligou")
        self.useProgram(prog)
        self.u_iters = self.getUniformLocation(prog, b"iters")
        self.u_semente = self.getUniformLocation(prog, b"semente")
        tex = c.c_uint()
        gl.glGenTextures(1, c.byref(tex))
        gl.glBindTexture(0x0DE1, tex)
        gl.glTexParameteri(0x0DE1, 0x2801, 0x2600)
        gl.glTexParameteri(0x0DE1, 0x2800, 0x2600)
        gl.glTexImage2D(0x0DE1, 0, 0x8814, lado, lado, 0, 0x1908, 0x1406, None)   # RGBA32F
        fbo = c.c_uint()
        self.genFramebuffers(1, c.byref(fbo))
        self.bindFramebuffer(0x8D40, fbo)
        self.framebufferTexture2D(0x8D40, 0x8CE0, 0x0DE1, tex.value, 0)
        if self.checkFramebufferStatus(0x8D40) != 0x8CD5:
            raise RuntimeError("framebuffer float nao suportado")
        gl.glViewport(0, 0, lado, lado)
        self.lado = lado

    def desenhar(self, iters, semente):
        self.uniform1i(self.u_iters, iters)
        self.uniform1f(self.u_semente, semente)
        self.gl.glRectf(-1.0, -1.0, 1.0, 1.0)

    def ler(self, destino):
        self.gl.glReadPixels(0, 0, self.lado, self.lado, 0x1908, 0x1406, destino.ctypes.data)

    def terminar(self):
        self.gl.glFinish()


GPU_HLSL = b"""
cbuffer Parametros : register(b0) { uint iters; float semente; uint lado; uint livre; };
RWStructuredBuffer<float4> saida : register(u0);
[numthreads(16, 16, 1)]
void main(uint3 id : SV_DispatchThreadID) {
    float2 p = (float2(id.xy) + 0.5) / 1024.0;
    float4 v = float4(p, semente, 0.5);
    [loop] for (uint i = 0; i < iters; i++) {
        v = frac(v * float4(1.6180339, 1.4142135, 1.7320508, 1.2599210) + v.yzwx * 0.371
                 + float4(0.1234, 0.5678, 0.9012, 0.3456));
        v += sin(v.wxyz * 6.2831853) * 0.25;
    }
    saida[id.y * lado + id.x] = v;
}
"""


class _D3D11:
    """DirectX 11 (compute shader) pela COM do Windows, sem pacote extra. Pede a placa de ALTO
    DESEMPENHO ao Windows: em notebook com duas placas, testa a dedicada e nao a integrada."""
    api = "DirectX 11"

    def __init__(self):
        import ctypes
        self.c = c = ctypes
        HR = c.c_long

        class GUID(c.Structure):
            _fields_ = [("a", c.c_uint32), ("b", c.c_uint16), ("c", c.c_uint16), ("d", c.c_ubyte * 8)]

        def guid(txt):
            import uuid
            u = uuid.UUID(txt)
            g = GUID()
            c.memmove(c.byref(g), u.bytes_le, 16)
            return g
        self._guid = guid

        def chk(hr, onde):
            if hr < 0:
                raise RuntimeError(f"{onde} falhou (0x{hr & 0xFFFFFFFF:08X})")
        self._chk = chk

        dxgi = c.WinDLL("dxgi.dll")
        fab = c.c_void_p()
        dxgi.CreateDXGIFactory1.restype = HR
        chk(dxgi.CreateDXGIFactory1(c.byref(guid("770aae78-f26f-4dba-a829-253c83d1b387")), c.byref(fab)),
            "CreateDXGIFactory1")
        self._vivos = [fab]
        adaptador = c.c_void_p()
        fab6 = c.c_void_p()
        hr = self._m(fab, 0, HR, c.c_void_p, c.c_void_p)(c.byref(guid("c1b6694f-ff09-44a9-b03c-77900a0a1d17")),
                                                         c.byref(fab6))
        if hr >= 0 and fab6:            # Windows 10 1803+: escolhe a placa de alto desempenho
            self._vivos.append(fab6)
            chk(self._m(fab6, 29, HR, c.c_uint, c.c_uint, c.c_void_p, c.c_void_p)(
                0, 2, c.byref(guid("29038f61-3839-4626-91fd-086879011a05")), c.byref(adaptador)),
                "EnumAdapterByGpuPreference")
        else:                           # mais antigo: a primeira placa da lista
            chk(self._m(fab, 12, HR, c.c_uint, c.c_void_p)(0, c.byref(adaptador)), "EnumAdapters1")
        self._vivos.append(adaptador)

        class DESC1(c.Structure):
            _fields_ = [("Description", c.c_wchar * 128), ("VendorId", c.c_uint), ("DeviceId", c.c_uint),
                        ("SubSysId", c.c_uint), ("Revision", c.c_uint), ("DedicatedVideoMemory", c.c_size_t),
                        ("DedicatedSystemMemory", c.c_size_t), ("SharedSystemMemory", c.c_size_t),
                        ("LuidLow", c.c_uint32), ("LuidHigh", c.c_int32), ("Flags", c.c_uint)]
        desc = DESC1()
        chk(self._m(adaptador, 10, HR, c.c_void_p)(c.byref(desc)), "GetDesc1")
        self.renderer = desc.Description.strip()
        if desc.Flags & 2:              # DXGI_ADAPTER_FLAG_SOFTWARE
            raise RuntimeError("so ha o adaptador de software (" + self.renderer + ")")

        d3d = c.WinDLL("d3d11.dll")
        d3d.D3D11CreateDevice.restype = HR
        d3d.D3D11CreateDevice.argtypes = [c.c_void_p, c.c_int, c.c_void_p, c.c_uint, c.c_void_p, c.c_uint,
                                          c.c_uint, c.c_void_p, c.c_void_p, c.c_void_p]
        niveis = (c.c_uint * 1)(0xB000)                 # D3D_FEATURE_LEVEL_11_0 (compute shader 5.0)
        self.dev, self.ctx, nivel = c.c_void_p(), c.c_void_p(), c.c_uint()
        chk(d3d.D3D11CreateDevice(adaptador, 0, None, 0, niveis, 1, 7, c.byref(self.dev), c.byref(nivel),
                                  c.byref(self.ctx)), "D3D11CreateDevice")
        self._vivos += [self.dev, self.ctx]

    def _m(self, obj, indice, res, *args):
        """Metodo COM numero `indice` da tabela virtual de `obj`."""
        c = self.c
        vtbl = c.cast(obj, c.POINTER(c.POINTER(c.c_void_p)))[0]
        fn = c.WINFUNCTYPE(res, c.c_void_p, *args)(vtbl[indice])
        return lambda *a: fn(obj, *a)

    def preparar(self, lado):
        c, HR, chk, m = self.c, self.c.c_long, self._chk, self._m
        comp = c.WinDLL("d3dcompiler_47.dll")
        comp.D3DCompile.restype = HR
        comp.D3DCompile.argtypes = [c.c_char_p, c.c_size_t, c.c_char_p, c.c_void_p, c.c_void_p, c.c_char_p,
                                    c.c_char_p, c.c_uint, c.c_uint, c.c_void_p, c.c_void_p]
        blob, erros = c.c_void_p(), c.c_void_p()
        hr = comp.D3DCompile(GPU_HLSL, len(GPU_HLSL), b"coldmonitor", None, None, b"main", b"cs_5_0",
                             1 << 15, 0, c.byref(blob), c.byref(erros))
        if hr < 0:
            msg = ""
            if erros:
                msg = c.string_at(m(erros, 3, c.c_void_p)(), m(erros, 4, c.c_size_t)()).decode("ascii", "replace")
            raise RuntimeError("shader DirectX nao compilou " + msg[:120])
        self.cs = c.c_void_p()
        chk(m(self.dev, 18, HR, c.c_void_p, c.c_size_t, c.c_void_p, c.c_void_p)(
            m(blob, 3, c.c_void_p)(), m(blob, 4, c.c_size_t)(), None, c.byref(self.cs)), "CreateComputeShader")

        class BDESC(c.Structure):
            _fields_ = [(k, c.c_uint) for k in ("ByteWidth", "Usage", "BindFlags", "CPUAccessFlags", "MiscFlags",
                                               "StructureByteStride")]
        criar = m(self.dev, 3, HR, c.c_void_p, c.c_void_p, c.c_void_p)
        tam = lado * lado * 16
        self.buf, self.staging, self.cb, self.uav = c.c_void_p(), c.c_void_p(), c.c_void_p(), c.c_void_p()
        chk(criar(c.byref(BDESC(tam, 0, 0x80, 0, 0x40, 16)), None, c.byref(self.buf)), "CreateBuffer")
        chk(criar(c.byref(BDESC(tam, 3, 0, 0x20000, 0, 0)), None, c.byref(self.staging)), "CreateBuffer staging")
        chk(criar(c.byref(BDESC(16, 0, 0x4, 0, 0, 0)), None, c.byref(self.cb)), "CreateBuffer constantes")
        chk(m(self.dev, 8, HR, c.c_void_p, c.c_void_p, c.c_void_p)(self.buf, None, c.byref(self.uav)),
            "CreateUnorderedAccessView")
        self._vivos += [blob, self.cs, self.buf, self.staging, self.cb, self.uav]
        ctx = self.ctx
        m(ctx, 69, None, c.c_void_p, c.c_void_p, c.c_uint)(self.cs, None, 0)
        uavs = (c.c_void_p * 1)(self.uav)
        m(ctx, 68, None, c.c_uint, c.c_uint, c.c_void_p, c.c_void_p)(0, 1, uavs, None)
        cbs = (c.c_void_p * 1)(self.cb)
        m(ctx, 71, None, c.c_uint, c.c_uint, c.c_void_p)(0, 1, cbs)
        self._atualizar = m(ctx, 48, None, c.c_void_p, c.c_uint, c.c_void_p, c.c_void_p, c.c_uint, c.c_uint)
        self._dispatch = m(ctx, 41, None, c.c_uint, c.c_uint, c.c_uint)
        self._copiar = m(ctx, 47, None, c.c_void_p, c.c_void_p)

        class MAPEADO(c.Structure):
            _fields_ = [("pData", c.c_void_p), ("RowPitch", c.c_uint), ("DepthPitch", c.c_uint)]
        self._mapeado = MAPEADO()
        self._map = m(ctx, 14, HR, c.c_void_p, c.c_uint, c.c_uint, c.c_uint, c.c_void_p)
        self._unmap = m(ctx, 15, None, c.c_void_p, c.c_uint)
        self._params = (c.c_uint32 * 4)()
        self.lado, self.tam = lado, tam
        import numpy as np
        self._lixo = np.empty((lado, lado, 4), dtype=np.float32)

    def desenhar(self, iters, semente):
        c = self.c
        self._params[0] = iters
        self._params[1] = c.cast(c.pointer(c.c_float(semente)), c.POINTER(c.c_uint32))[0]
        self._params[2] = self.lado
        self._atualizar(self.cb, 0, None, self._params, 0, 0)
        self._dispatch(self.lado // 16, self.lado // 16, 1)

    def ler(self, destino):
        self._copiar(self.staging, self.buf)
        self._chk(self._map(self.staging, 0, 1, 0, self.c.byref(self._mapeado)), "Map")   # espera a GPU
        self.c.memmove(destino.ctypes.data, self._mapeado.pData, self.tam)
        self._unmap(self.staging, 0)

    def terminar(self):
        self.ler(self._lixo)


def _abrir_gpu():
    """DirectX 11 na placa de alto desempenho; se nao der (placa/driver antigo, area de trabalho
    remota, maquina virtual...), OpenGL. COLDMONITOR_GPU_API=opengl forca o OpenGL (para testes)."""
    falhas = []
    tentativas = (_D3D11, _GL)
    if os.environ.get("COLDMONITOR_GPU_API", "").lower() == "opengl":
        tentativas = (_GL,)
    for classe in tentativas:
        try:
            g = classe()
            if re.search(r"GDI Generic|Basic Render|llvmpipe|Software", g.renderer, re.I):
                raise RuntimeError("sem placa de video (" + g.renderer + ")")
            g.preparar(GPU_LADO)
            return g, falhas
        except Exception as e:  # noqa: BLE001 - qualquer falha: tenta o proximo
            falhas.append(f"{classe.api}: {e}"[:160])
    raise RuntimeError("; ".join(falhas))


def trabalho_gpu(indice, segundos, pasta, pid_pai):
    """Desenha um shader pesado sem parar e confere cada quadro com a imagem de referencia: um pixel
    diferente = erro de calculo da GPU (overclock, VRAM, tensao, calor)."""
    import numpy as np
    arq = os.path.join(pasta, f"t{indice}.json")
    try:
        g, falhas = _abrir_gpu()
        nome = g.renderer.split("/")[0]
    except Exception as e:  # noqa: BLE001 - nem DirectX nem OpenGL: "o teste nao comecou"
        _gravar_status(arq, {"cpu": indice, "it": 0, "erros": 0, "ref": "gpu", "erro_inicio": str(e)[:300],
                             "t": time.time()})
        return
    ritmo = Ritmo.do_ambiente("gpu")
    alvo = GPU_ALVO_JOGO_MS if ritmo else GPU_ALVO_MS     # no jogo, quadros mais curtos (mais "FPS")
    # aquece ~2 s antes de medir: parada, a placa esta em clock baixo e a medida sairia lenta demais
    # (calibraria uma carga leve que depois, com a placa acelerada, mal faria ela trabalhar)
    aquecer = time.perf_counter() + 2
    while time.perf_counter() < aquecer:
        g.desenhar(2048, GPU_SEMENTES[0])
        g.terminar()
    # calibra: dobra as iteracoes ate um quadro levar ~alvo
    iters = 32
    while iters < 1 << 16:
        t0 = time.perf_counter()
        g.desenhar(iters, GPU_SEMENTES[0])
        g.terminar()
        ms = (time.perf_counter() - t0) * 1000
        if ms >= alvo / 2:
            iters = max(32, int(iters * alvo / ms))
            break
        iters *= 2
    buf = np.empty((GPU_LADO, GPU_LADO, 4), dtype=np.float32)
    refs, erros = [], 0
    for s in GPU_SEMENTES:          # referencia: desenha duas vezes e so aceita se as duas batem
        while True:
            g.desenhar(iters, s)
            g.ler(buf)
            r1 = buf.copy()
            g.desenhar(iters, s)
            g.ler(buf)
            if np.array_equal(r1, buf):
                refs.append(r1)
                break
            erros += 1
    simular = os.environ.get("COLDMONITOR_SIMULAR_ERRO") == str(indice)
    estado = {"cpu": indice, "it": 0, "erros": erros, "ref": "gpu", "pixels": 0, "gpu": nome, "api": g.api,
              "iters": iters, "t": time.time()}
    if falhas:
        estado["reserva"] = falhas[0]       # por que o DirectX nao foi usado (fica no status, para suporte)
    fim = time.time() + segundos
    proxima, proximo_pai = 0.0, 0.0
    quadros = []        # modo jogo: (instante, ms do quadro) nas fases "jogando" e "pico"
    while True:
        k = estado["it"] % len(refs)
        t0 = time.perf_counter()
        g.desenhar(iters, GPU_SEMENTES[k])
        g.ler(buf)
        ms = (time.perf_counter() - t0) * 1000
        if simular and estado["it"] == 30:
            buf[100, 200, 1] = np.nextafter(buf[100, 200, 1], np.float32(2))   # 1 pixel errado
        if not np.array_equal(buf, refs[k]):
            estado["erros"] += 1
            estado["pixels"] += int(np.count_nonzero((buf != refs[k]).any(axis=2)))
        estado["it"] += 1
        agora = time.time()
        if ritmo:
            if ritmo.fase() in ("jogando", "pico"):
                quadros.append((agora, ms))
            ritmo.pausar(ms / 1000)
        if agora >= proxima or agora >= fim:
            proxima = agora + 1
            estado["t"] = agora
            if len(quadros) >= 20:
                estado.update(_fluidez(quadros))
            _gravar_status(arq, estado)
        if agora >= fim:
            return
        if agora >= proximo_pai:
            proximo_pai = agora + 3
            if not psutil.pid_exists(pid_pai):
                return


def plano_ram(reserva_mb=1536, por_processo_mb=90):
    """(processos, mb_cada) para testar a RAM livre sem empurrar o Windows para o arquivo de paginacao.
    None se sobrar pouco."""
    livre = psutil.virtual_memory().available / 2**20
    n = max(2, min(8, psutil.cpu_count(logical=False) or 4))
    testavel = livre * 0.9 - reserva_mb - n * por_processo_mb
    if testavel < 512:
        return None
    return n, int(testavel // n)


# ---------------------------------------------------------------- erros de hardware do Windows
def erros_whea(desde):
    """Eventos do WHEA-Logger (log Sistema) desde `desde` (epoch). Retorna (corrigidos, graves)
    ou None se nao deu para ler. Corrigidos (aviso) ja indicam instabilidade."""
    quando = datetime.fromtimestamp(desde, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    consulta = ("*[System[Provider[@Name='Microsoft-Windows-WHEA-Logger'] and "
                f"TimeCreated[@SystemTime>='{quando}']]]")
    try:
        r = subprocess.run(["wevtutil", "qe", "System", f"/q:{consulta}", "/f:xml", "/c:500"],
                           capture_output=True, text=True, timeout=20, creationflags=CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    niveis = re.findall(r"<Level>(\d+)</Level>", r.stdout)
    graves = sum(1 for nv in niveis if nv in ("1", "2"))
    return len(niveis) - graves, graves


# ---------------------------------------------------------------- controle (processo do app)
def _comando_trabalhador():
    if getattr(sys, "frozen", False):
        return [sys.executable, "--estresse-trabalho"]
    exe = sys.executable
    if exe.lower().endswith("pythonw.exe"):  # pelo codigo: python.exe sem janela, com CREATE_NO_WINDOW
        alt = exe[:-len("pythonw.exe")] + "python.exe"
        exe = alt if os.path.exists(alt) else exe
    return [exe, os.path.abspath(__file__), "trabalho"]


def na_bateria():
    try:
        b = psutil.sensors_battery()
    except (OSError, AttributeError, RuntimeError):
        return False
    return bool(b) and b.power_plugged is False


MARCADOR = "teste_em_andamento.json"   # na pasta do app: se sobrar, o teste nao terminou direito


def _escrever_json(caminho, dados):
    tmp = str(caminho) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=1)
    os.replace(tmp, caminho)


def verificar_interrompido(pasta_registro):
    """Chamado quando o app abre. Se ficou o marcador de um teste, o PC desligou/reiniciou (boot
    depois do inicio do teste) ou o ColdMonitor fechou de repente. Retorna o marcador (com
    'reiniciou') e apaga o arquivo; None se esta tudo certo."""
    arq = os.path.join(str(pasta_registro), MARCADOR)
    try:
        with open(arq, encoding="utf-8") as f:
            m = json.load(f)
    except (OSError, ValueError):
        return None
    try:
        os.remove(arq)
    except OSError:
        pass
    try:
        m["reiniciou"] = psutil.boot_time() > m.get("inicio", 0)
    except Exception:  # noqa: BLE001
        m["reiniciou"] = False
    return m


class TesteCPU:
    """Um teste por vez (tipo cpu, ram, gpu ou jogo). O app chama amostra() a cada leitura dos
    sensores e estado() para a tela; no fim, veredito() e salvar_log()."""

    def __init__(self, segundos, limite=LIMITE_SEGURANCA, tipo="cpu", pasta_registro=None,
                 limite_gpu=LIMITE_GPU):
        self.segundos, self.limite, self.tipo = segundos, limite, tipo
        self.limite_gpu = limite_gpu
        self.pasta_registro = pasta_registro
        self.inicio = None
        self.fim = None
        # concluido, usuario, temperatura, sem_sensor, falha, erro_inicio, memoria, erro_interno
        self.motivo = None
        self.peca_quente = None     # "cpu" ou "gpu" quando parou por temperatura
        self.procs = []
        self.papeis = {}            # indice -> "cpu" / "ram" / "gpu"
        self.pasta = None
        self.serie = []             # (t, temp, clock, watts, uso, temp_gpu, watts_gpu)
        self.whea = None            # (corrigidos, graves)
        self.whea_texto = ""
        self._sem_sensor_desde = None
        self._marcado_em = 0
        self._trava = threading.Lock()

    # --- ciclo de vida
    def _plano(self, nucleos):
        """[(indice, papel, argumentos extras)]"""
        logicos = psutil.cpu_count(logical=True) or 1
        if self.tipo == "gpu":
            return [(0, "gpu", ["gpu"])]
        if self.tipo == "ram":
            plano = plano_ram()
            if not plano:
                raise ValueError("pouca memoria livre")
            return [(i, "ram", ["ram", str(plano[1])]) for i in range(plano[0])]
        if self.tipo == "jogo":
            # jogo de verdade usa uns 4-8 nucleos: um por nucleo fisico (pula os "irmaos" do SMT)
            passo = 2 if logicos >= 8 else 1
            cpus = list(range(0, logicos, passo))[:max(4, min(8, logicos // 2))]
            itens = [(i, "cpu", []) for i in cpus] + [(100, "gpu", ["gpu"])]
            plano = plano_ram()
            mb = min(2048, plano[0] * plano[1]) if plano else 0
            if mb >= 256:
                itens.append((200, "ram", ["ram", str(mb)]))
            return itens
        return [(i, "cpu", []) for i in (nucleos or range(logicos))]

    def iniciar(self, nucleos=None):
        """CPU: um processo por nucleo. RAM: plano_ram() decide quantos e quanto cada um testa
        (ValueError se a memoria livre for pouca). GPU: um processo. Jogo: as tres coisas juntas."""
        plano = self._plano(nucleos)
        self.pasta = tempfile.mkdtemp(prefix="coldmonitor-teste-")
        self.inicio = time.time()
        cmd = _comando_trabalhador()
        env = dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
        if self.tipo == "jogo":
            env["COLDMONITOR_JOGO_INICIO"] = repr(self.inicio)
        self._marcar(primeiro=True)
        for i, papel, extra in plano:
            p = subprocess.Popen(cmd + [str(i), str(self.segundos), self.pasta, str(os.getpid())] + extra,
                                 env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL,
                                 # no jogo, quem alimenta a GPU tem prioridade normal, como o
                                 # "render thread" de um jogo (senao a CPU cheia trava a placa)
                                 creationflags=CREATE_NO_WINDOW | (0 if self.tipo == "jogo" and papel == "gpu"
                                                                   else BELOW_NORMAL))
            self.procs.append((i, p))
            self.papeis[i] = papel

    def _marcar(self, primeiro=False):
        """Marcador do teste em andamento, atualizado a cada 5 s com as ultimas leituras: se o PC
        desligar, o log do proximo inicio diz ate onde o teste foi e como estavam as temperaturas."""
        if not self.pasta_registro or (not primeiro and time.time() - self._marcado_em < 5):
            return
        self._marcado_em = time.time()
        ult = self.serie[-1] if self.serie else None
        try:
            _escrever_json(os.path.join(str(self.pasta_registro), MARCADOR), {
                "tipo": self.tipo, "inicio": self.inicio, "segundos": self.segundos, "agora": time.time(),
                "fase": fase_jogo(time.time() - self.inicio) if self.tipo == "jogo" else None,
                "ultima_leitura": ult, "temp_max": self._max(1), "temp_gpu_max": self._max(5),
                "watts_max": self._watts_max()})
        except OSError:
            pass

    def _desmarcar(self):
        if self.pasta_registro:
            try:
                os.remove(os.path.join(str(self.pasta_registro), MARCADOR))
            except OSError:
                pass

    def parar(self, motivo="usuario"):
        with self._trava:
            if self.fim is not None:
                return
            self.fim, self.motivo = time.time(), motivo
        for _, p in self.procs:
            if p.poll() is None:
                try:
                    p.kill()
                except OSError:
                    pass
        # WHEA no fim, fora da thread da tela (o wevtutil leva ~1 s)
        threading.Thread(target=self._ler_whea, daemon=True).start()

    def _ler_whea(self):
        whea = erros_whea(self.inicio - 5) or (0, 0)
        if sum(whea):
            self.whea_texto = texto_whea(self.inicio - 5)
        self.whea = whea

    @property
    def rodando(self):
        return self.inicio is not None and self.fim is None

    # --- leituras
    def amostra(self, temp, clock=None, watts=None, uso=None, temp_gpu=None, watts_gpu=None):
        """Chamado pelo app a cada leitura. No teste de GPU, `temp` e a da GPU. No jogo, `temp` e a
        da CPU e `temp_gpu` a da placa. Retorna o motivo se acabou de parar."""
        if not self.rodando:
            return None
        agora = time.time()
        self.serie.append((agora - self.inicio, temp, clock, watts, uso, temp_gpu, watts_gpu))
        self._marcar()
        faltando = temp is None or (self.tipo == "jogo" and temp_gpu is None)
        if faltando:
            self._sem_sensor_desde = self._sem_sensor_desde or agora
            if agora - self._sem_sensor_desde > SEM_SENSOR_MAX:
                self.parar("sem_sensor")
                return self.motivo
        else:
            self._sem_sensor_desde = None
        if temp is not None and temp >= self.limite:
            self.peca_quente = "gpu" if self.tipo == "gpu" else "cpu"
            self.parar("temperatura")
            return self.motivo
        if self.tipo == "jogo" and temp_gpu is not None and temp_gpu >= self.limite_gpu:
            self.peca_quente = "gpu"
            self.parar("temperatura")
            return self.motivo
        if agora - self.inicio >= self.segundos:
            self.parar("concluido")
            return self.motivo
        ts = self._trabalhadores()
        if self.tipo in ("ram", "jogo"):
            # outro programa abriu e a memoria livre acabou: parar antes do Windows usar o disco
            # (um trabalhador que ficou sem memoria tambem cai aqui, e nao conta como defeito)
            sem = any(x.get("sem_memoria") for x in ts)
            if sem or psutil.virtual_memory().available < 300 * 2**20:
                self.parar("memoria")
                return self.motivo
        # trabalhador que morreu antes da hora (sem ser parado):
        # - erro do Python no proprio teste (bug do ColdMonitor) -> erro_interno, nao culpa a peca
        # - nunca deu sinal -> o teste nem comecou (problema tecnico)
        # - ja estava trabalhando e caiu (queda nativa / driver) -> falha = instavel
        mortos = [i for i, p in self.procs if p.poll() is not None]
        if mortos and agora - self.inicio < self.segundos - 2:
            if any(x.get("excecao") and "MemoryError" not in x["excecao"] for x in ts):
                self.parar("erro_interno")
            else:
                com_sinal = {x["cpu"] for x in ts if not x.get("erro_inicio") and not x.get("excecao")}
                self.parar("falha" if any(i in com_sinal for i in mortos) else "erro_inicio")
            return self.motivo
        return None

    def _trabalhadores(self):
        dados = []
        for i, _ in self.procs:
            try:
                with open(os.path.join(self.pasta, f"t{i}.json"), encoding="ascii") as f:
                    x = json.load(f)
                x["papel"] = self.papeis.get(i, "cpu")
                dados.append(x)
            except (OSError, ValueError):
                pass
        return dados

    def _max(self, campo):
        v = [s[campo] for s in self.serie if s[campo] is not None]
        return max(v) if v else None

    def _watts_max(self):
        v = [(s[3] or 0) + (s[6] or 0) for s in self.serie if s[3] or s[6]]
        return max(v) if v else None

    def estado(self):
        """Resumo para a tela e para o veredito."""
        ts = self._trabalhadores()
        cpus = [x for x in ts if x["papel"] == "cpu"]
        refs = [x["ref"] for x in cpus]       # todos os nucleos tem que chegar no mesmo resultado
        maioria = max(set(refs), key=refs.count) if refs else None
        erros = {p: sum(x["erros"] for x in ts if x["papel"] == p) for p in ("cpu", "ram", "gpu")}
        erros["cpu"] += sum(1 for x in cpus if x["ref"] != maioria)
        nucleos_erro = sorted({x["cpu"] for x in cpus if x["erros"] or x["ref"] != maioria})
        temps = [s[1] for s in self.serie if s[1] is not None]
        temps_g = [s[5] for s in self.serie if s[5] is not None]
        ult = self.serie[-1] if self.serie else None
        gpu = next((x for x in ts if x["papel"] == "gpu"), {})
        fim = self.fim or time.time()
        decorrido = (fim - self.inicio) if self.inicio else 0
        return {
            "decorrido": decorrido,
            "total": self.segundos,
            "iteracoes": sum(x["it"] for x in (cpus if self.tipo == "jogo" else ts)),
            "erros": sum(erros.values()),
            "erros_por_peca": erros,
            "nucleos_erro": nucleos_erro,
            "nucleos": len(self.procs),
            "trabalhando": len(ts),
            "temp": temps[-1] if temps else None,
            "temp_max": max(temps) if temps else None,
            "temp_gpu": temps_g[-1] if temps_g else None,
            "temp_gpu_max": max(temps_g) if temps_g else None,
            "watts": ((ult[3] or 0) + (ult[6] or 0)) if ult and (ult[3] or ult[6]) else None,
            "watts_max": self._watts_max(),
            "fase": fase_jogo(decorrido) if self.tipo == "jogo" else None,
            "rodando": self.rodando,
            "motivo": self.motivo,
            "peca_quente": self.peca_quente,
            "whea": self.whea,
            "gb": sum(x.get("gb", 0) for x in ts),            # RAM: GB conferidos ate agora
            "mb_total": sum(x.get("mb", 0) for x in ts),      # RAM: tamanho do pedaco testado
            "pixels": sum(x.get("pixels", 0) for x in ts),    # GPU: pixels errados
            "quadros": gpu.get("it", 0),
            "fps_med": gpu.get("fps_med"), "fps_1low": gpu.get("fps_1low"),
            "fps_inicio": gpu.get("fps_inicio"), "fps_fim": gpu.get("fps_fim"),
            "gpu_nome": gpu.get("gpu"),
            "gpu_api": gpu.get("api"),
            "erro_msg": next((x["erro_inicio"] for x in ts if x.get("erro_inicio")), None),
            "excecao": next((x["excecao"] for x in ts if x.get("excecao")), None),
        }

    def throttling(self):
        """Queda da frequencia entre o comeco (30-90 s) e o fim do teste, em %. None se pouco dado."""
        base = [s[2] for s in self.serie if 30 <= s[0] <= 90 and s[2]]
        dur = self.serie[-1][0] if self.serie else 0
        final = [s[2] for s in self.serie if s[0] >= dur - 60 and s[2]]
        if len(base) < 3 or len(final) < 3 or dur < 150:
            return None
        b, f = median(base), median(final)
        return max(0.0, (b - f) / b * 100) if b else None

    def veredito(self, limite_cpu, limite_gpu=83):
        """(chave, detalhes). chave: erro_inicio, erro_teste, instavel, interrompido, sem_sensor,
        quente_demais, sem_memoria, estavel_quente, estavel."""
        e = self.estado()
        queda = self.throttling() if self.tipo == "cpu" else None
        queda_fps = None
        if e["fps_inicio"] and e["fps_fim"] and e["decorrido"] >= 300:
            queda_fps = max(0.0, (e["fps_inicio"] - e["fps_fim"]) / e["fps_inicio"] * 100)
        d = dict(e, queda=queda, queda_fps=queda_fps)
        if self.motivo == "erro_inicio":
            return "erro_inicio", d
        corrigidos, graves = e["whea"] or (0, 0)
        if e["erros"] or graves or corrigidos or self.motivo == "falha":
            return "instavel", d
        if self.motivo == "erro_interno":
            return "erro_teste", d
        if self.motivo == "usuario":
            return "interrompido", d
        if self.motivo == "sem_sensor":
            return "sem_sensor", d
        if self.motivo == "temperatura":
            return "quente_demais", d
        if self.motivo == "memoria":
            return "sem_memoria", d
        quente = (e["temp_max"] or 0) >= limite_cpu or (queda or 0) >= 10
        if self.tipo == "jogo":
            quente = quente or (e["temp_gpu_max"] or 0) >= limite_gpu or (queda_fps or 0) >= 15
        return ("estavel_quente" if quente else "estavel"), d

    # --- log
    def salvar_log(self, pasta_logs, chave, d):
        """Grava o log completo do teste (antes do limpar(): le os arquivos dos trabalhadores)."""
        partes = [f"Veredito: {chave}", f"Motivo do fim: {self.motivo}",
                  _secao("Resumo", json.dumps(d, ensure_ascii=False, indent=1, default=str))]
        for i, _ in self.procs:
            for nome in (f"t{i}.json", f"erro{i}.txt", f"falha{i}.txt"):
                try:
                    with open(os.path.join(self.pasta, nome), encoding="utf-8", errors="replace") as f:
                        txt = f.read().strip()
                except OSError:
                    continue
                if txt:
                    partes.append(_secao(f"Trabalhador {i} ({self.papeis.get(i)}) - {nome}", txt))
        codigos = {i: p.poll() for i, p in self.procs}
        partes.append(_secao("Codigo de saida dos processos (1 = parado pelo teste, 3 = erro do Python, outro = queda)",
                             json.dumps(codigos)))
        if self.whea_texto:
            partes.append(_secao("Erros de hardware do Windows (WHEA)", self.whea_texto))
        linhas = ["t_s;temp;clock_mhz;watts;uso;temp_gpu;watts_gpu"]
        passo = max(1, len(self.serie) // 400)
        for s in self.serie[::passo]:
            linhas.append(";".join("" if v is None else f"{v:.1f}" for v in s))
        partes.append(_secao("Leituras dos sensores", "\n".join(linhas)))
        return gravar_log(pasta_logs, self.tipo, self.inicio, self.segundos, partes)

    def limpar(self):
        for _, p in self.procs:
            if p.poll() is None:
                try:
                    p.kill()
                except OSError:
                    pass
        self._desmarcar()
        if self.pasta:
            for nome in os.listdir(self.pasta):
                try:
                    os.remove(os.path.join(self.pasta, nome))
                except OSError:
                    pass
            try:
                os.rmdir(self.pasta)
            except OSError:
                pass


def _secao(titulo, texto):
    return f"\n===== {titulo} =====\n{texto}"


def texto_whea(desde, maximo=20):
    """Texto dos eventos WHEA (para o log): qual componente e que tipo de erro."""
    quando = datetime.fromtimestamp(desde, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    consulta = ("*[System[Provider[@Name='Microsoft-Windows-WHEA-Logger'] and "
                f"TimeCreated[@SystemTime>='{quando}']]]")
    try:
        r = subprocess.run(["wevtutil", "qe", "System", f"/q:{consulta}", "/f:text", f"/c:{maximo}"],
                           capture_output=True, text=True, timeout=20, creationflags=CREATE_NO_WINDOW,
                           errors="replace")
        return r.stdout.strip()[:20000]
    except (OSError, subprocess.SubprocessError):
        return ""


def _sistema():
    import platform
    vm = psutil.virtual_memory()
    return (f"Windows {platform.version()} ({platform.machine()})\n"
            f"Processador: {platform.processor()} - {psutil.cpu_count(logical=False)} nucleos / "
            f"{psutil.cpu_count(logical=True)} threads\n"
            f"RAM: {vm.total / 2**30:.1f} GB (livre agora: {vm.available / 2**30:.1f} GB)\n"
            f"Python {platform.python_version()}, {'exe' if getattr(sys, 'frozen', False) else 'codigo'}")


def gravar_log(pasta_logs, tipo, inicio, segundos, partes, guardar=50):
    """Grava teste-AAAA-MM-DD_HHMMSS-tipo.log e apaga os mais antigos (fica com `guardar`)."""
    os.makedirs(str(pasta_logs), exist_ok=True)
    quando = datetime.fromtimestamp(inicio or time.time())
    caminho = os.path.join(str(pasta_logs), f"teste-{quando:%Y-%m-%d_%H%M%S}-{tipo}.log")
    cabecalho = [f"ColdMonitor - log do teste de estabilidade ({tipo})",
                 f"Inicio: {quando:%d/%m/%Y %H:%M:%S}   Duracao planejada: {segundos / 60:.0f} min",
                 _secao("Sistema", _sistema())]
    with open(caminho, "w", encoding="utf-8") as f:
        f.write("\n".join(cabecalho + partes) + "\n")
    antigos = sorted(n for n in os.listdir(str(pasta_logs)) if n.startswith("teste-") and n.endswith(".log"))
    for nome in antigos[:-guardar]:
        try:
            os.remove(os.path.join(str(pasta_logs), nome))
        except OSError:
            pass
    return caminho


def log_excecao(pasta_logs, tipo, contexto, tb, inicio=None, segundos=0):
    """Erro no codigo do app durante o teste (nao nos trabalhadores)."""
    return gravar_log(pasta_logs, tipo, inicio, segundos, [_secao(f"Erro no ColdMonitor: {contexto}", tb)])


def log_interrompido(pasta_logs, m):
    """Log de um teste que nao terminou (PC desligou/reiniciou ou o app fechou de repente)."""
    o_que = ("O PC desligou ou reiniciou durante o teste" if m.get("reiniciou")
             else "O ColdMonitor fechou de repente durante o teste (o PC continuou ligado)")
    dur = (m.get("agora") or m.get("inicio", 0)) - m.get("inicio", 0)
    texto = (f"{o_que}.\nUltimo registro: {dur / 60:.1f} min depois do inicio"
             + (f", fase {m['fase']}" if m.get("fase") else "") + ".\n"
             + json.dumps(m, ensure_ascii=False, indent=1, default=str))
    return gravar_log(pasta_logs, m.get("tipo", "?"), m.get("inicio"), m.get("segundos", 0),
                      [_secao("Teste interrompido", texto)])


if __name__ == "__main__" and sys.argv[1:2] == ["trabalho"]:
    trabalho(sys.argv[2:])
