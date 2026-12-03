"""Idiomas do ColdMonitor: portugues (base), ingles e espanhol.

Uso: t("Texto em portugues {x}", x=1). O texto em portugues e a chave; se nao houver
traducao, o proprio portugues aparece (nunca quebra a interface).
"""
import ctypes
from datetime import datetime

from traducoes import EN, ES

IDIOMAS = {"pt": "Português (Brasil)", "en": "English", "es": "Español"}
_TABELAS = {"pt": {}, "en": EN, "es": ES}
_MOEDA_PADRAO = {"pt": "R$", "en": "$", "es": "$"}
# Nomes de idioma que o instalador (Inno Setup) grava em idioma.txt
_DO_INSTALADOR = {"brazilianportuguese": "pt", "english": "en", "spanish": "es"}

_atual = "pt"
_moeda = "R$"


def idioma_do_windows():
    """'pt', 'es' ou 'en', pelo idioma da interface do Windows."""
    try:
        lid = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF  # idioma primario
        return {0x16: "pt", 0x0A: "es"}.get(lid, "en")
    except (AttributeError, OSError):
        return "pt"


def definir(codigo="auto", moeda="", arquivo_instalador=None):
    global _atual
    if codigo == "auto":
        codigo = None
        if arquivo_instalador is not None:
            try:
                nome = arquivo_instalador.read_text(encoding="utf-8").strip().lower()
                codigo = _DO_INSTALADOR.get(nome)
            except OSError:
                pass
        codigo = codigo or idioma_do_windows()
    _atual = codigo if codigo in IDIOMAS else "pt"
    definir_moeda(moeda)


def definir_moeda(simbolo):
    global _moeda
    _moeda = simbolo or _MOEDA_PADRAO[_atual]


def atual():
    return _atual


def simbolo_moeda():
    return _moeda


def t(texto, **valores):
    traduzido = _TABELAS[_atual].get(texto, texto)
    return traduzido.format(**valores) if valores else traduzido


def n(valor, casas=1):
    """Numero com o separador decimal do idioma (45,3 em pt/es; 45.3 em en).
    casas=None: formato curto (0.9 -> '0,9')."""
    s = f"{valor:g}" if casas is None else f"{valor:.{casas}f}"
    return s if _atual == "en" else s.replace(".", ",")


def moeda(valor):
    return f"{_moeda} {n(valor, 2)}"


def data(ts, ano=True):
    d = datetime.fromtimestamp(ts)
    if _atual == "en":
        return d.strftime("%m/%d/%Y" if ano else "%m/%d")
    return d.strftime("%d/%m/%Y" if ano else "%d/%m")


def data_hora(ts):
    d = datetime.fromtimestamp(ts)
    return d.strftime("%m/%d %I:%M %p" if _atual == "en" else "%d/%m %H:%M")
