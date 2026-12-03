"""Gera icone.ico e icone.png: floco de neve azul-gelo com pontas, sobre quadrado arredondado
em degrade azul (estilo "Gelo"). Desenhado em vetor (linhas), sem depender de fonte."""
import math
from pathlib import Path

from PIL import Image, ImageDraw

AQUI = Path(__file__).resolve().parent
S = 1024                      # desenha grande e reduz: bordas suaves em todos os tamanhos
U = S / 100                   # 1 unidade = 1% do icone (mesma grade do canvas de estilos)
TOPO, BASE = (0x1a, 0x4a, 0x86), (0x0b, 0x23, 0x47)
FLOCO = (0xbf, 0xea, 0xff, 255)


def ponto(x, y):
    return (S / 2 + x * U, S / 2 + y * U)


def linha(d, a, b, larg):
    d.line([a, b], fill=FLOCO, width=int(larg))
    r = larg / 2                                   # pontas arredondadas
    for x, y in (a, b):
        d.ellipse((x - r, y - r, x + r, y + r), fill=FLOCO)


def desenhar():
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    fundo = Image.new("RGBA", (S, S))
    fd = ImageDraw.Draw(fundo)
    for y in range(S):
        k = y / (S - 1)
        fd.line([(0, y), (S, y)], fill=tuple(int(TOPO[i] + (BASE[i] - TOPO[i]) * k) for i in range(3)) + (255,))
    mascara = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mascara).rounded_rectangle((4 * U, 4 * U, 96 * U, 96 * U), 22 * U, fill=255)
    img.paste(fundo, (0, 0), mascara)

    d = ImageDraw.Draw(img)
    larg = 6 * U
    for k in range(6):                             # 6 bracos, cada um com uma ponta em "V"
        ang = math.radians(-90 + 60 * k)
        c, s = math.cos(ang), math.sin(ang)

        def rot(px, py):                           # px ao longo do braco, py para o lado
            return ponto(px * c - py * s, px * s + py * c)

        linha(d, ponto(0, 0), rot(32, 0), larg)
        linha(d, rot(18, 0), rot(26, -8), larg * 0.85)
        linha(d, rot(18, 0), rot(26, 8), larg * 0.85)
    return img


if __name__ == "__main__":
    img = desenhar()
    img.save(AQUI / "icone.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    img.resize((256, 256), Image.LANCZOS).save(AQUI / "icone.png")
    print("icone.ico e icone.png gerados")
