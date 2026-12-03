"""Floco de neve do ColdMonitor, desenhado em estagios de "derretimento".

nivel 0 = tudo frio (floco nitido, azul-gelo)
nivel 1 = alguma temperatura perto do limite (floco pingando)
nivel 2 = alguma temperatura passou do limite (floco derretendo numa poca d'agua)

As imagens sao desenhadas em 4x e reduzidas (borda suave) e ficam em cache.
"""
import math
from functools import lru_cache

from PIL import Image, ImageDraw

QUADROS = 6          # quadros da animacao (niveis 1 e 2)
_GELO = (191, 233, 255)
_AGUA = (120, 190, 255)


def _floco(d, cx, cy, raio, cor, largura, encolhe=1.0, caido=0.0):
    """6 bracos com 2 pares de galhos. caido > 0 entorta os bracos de baixo (derretendo)."""
    for i in range(6):
        ang = math.radians(90 + 60 * i)
        r = raio * encolhe
        # bracos inferiores "escorrem" para baixo quando derretendo
        baixo = max(0.0, -math.sin(ang))  # 0..1 para os bracos de baixo (y cresce para baixo)
        fx, fy = math.cos(ang), -math.sin(ang)
        ex, ey = cx + fx * r, cy + fy * r + caido * baixo * raio * 0.35
        d.line([(cx, cy), (ex, ey)], fill=cor, width=largura)
        for pos, tam in ((0.45, 0.32), (0.72, 0.24)):
            bx, by = cx + (ex - cx) * pos, cy + (ey - cy) * pos
            for lado in (-1, 1):
                a2 = ang + lado * math.radians(45)
                d.line([(bx, by), (bx + math.cos(a2) * r * tam, by - math.sin(a2) * r * tam
                         + caido * baixo * raio * 0.15)], fill=cor, width=max(1, largura - 1))
    d.ellipse([cx - largura, cy - largura, cx + largura, cy + largura], fill=cor)


def _gota(d, x, y, tam, cor):
    d.ellipse([x - tam, y - tam * 0.4, x + tam, y + tam * 1.6], fill=cor)
    d.polygon([(x - tam * 0.75, y), (x + tam * 0.75, y), (x, y - tam * 1.8)], fill=cor)


@lru_cache(maxsize=64)
def imagem(px, nivel=0, quadro=0):
    """PIL RGBA px x px do floco no nivel/quadro pedido."""
    s = px * 4
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    larg = max(3, s // 14)
    q = quadro % QUADROS
    if nivel <= 0:
        _floco(d, s / 2, s / 2, s * 0.44, _GELO + (255,), larg)
    elif nivel == 1:
        # pingando: floco quase inteiro, uma gota descendo em ciclo
        # floco um pouco menor e mais alto, para a gota grande caber embaixo
        _floco(d, s / 2, s * 0.38, s * 0.34, (225, 242, 255, 255), larg, caido=0.5)
        y = s * (0.74 + 0.03 * q)
        _gota(d, s * 0.5, y, s * 0.115, (90, 175, 255, int(255 * (1 - q / (QUADROS + 3)))))
    else:
        # derretendo: floco menor, alaranjado de calor, poca crescendo e pulsando
        pulso = 0.5 + 0.5 * math.sin(q / QUADROS * 2 * math.pi)
        quente = (255, int(170 + 40 * pulso), int(120 + 60 * pulso), 255)
        _floco(d, s / 2, s * 0.36, s * 0.30, quente, larg, encolhe=0.92, caido=1.0)
        poca_l = s * (0.30 + 0.06 * pulso)
        d.ellipse([s / 2 - poca_l, s * 0.80, s / 2 + poca_l, s * 0.94], fill=_AGUA + (230,))
        for dx, fase in ((-0.16, 0), (0.14, 3)):
            qq = (q + fase) % QUADROS
            _gota(d, s * (0.5 + dx), s * (0.58 + 0.035 * qq), s * 0.045, _AGUA + (220,))
    return img.resize((px, px), Image.LANCZOS)
