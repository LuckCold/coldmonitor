"""Botao "Apoiar": o ColdMonitor e gratis e aceita doacao por Pix, PayPal e Buy Me a Coffee.

Opcao vazia = nao aparece na janela. O Pix e gerado aqui mesmo (BR Code estatico do Banco
Central, o mesmo do "Pix copia e cola"): sem valor fixo, a pessoa escolhe quanto mandar no app
do banco. Nada e enviado pela internet: o QR Code e desenhado no PC.
"""

# Preencha para ativar cada forma de apoio.
PIX_CHAVE = "224048d0-524f-4e22-91e4-e476c04e3eb9"   # chave aleatoria
PIX_NOME = "LuckCold"     # nome do recebedor, ate 25 letras, sem acento (o banco mostra o nome real)
PIX_CIDADE = "SAO PAULO"  # cidade do recebedor, ate 15 letras, sem acento
PAYPAL_URL = ("https://www.paypal.com/donate/?business=P46ZST56ENYV4&no_recurring=0"
              "&item_name=Free+PC+temperature+monitor.+Your+support+keeps+it+free%21+%0A%0A"
              "Monitor+de+temperatura+gr%C3%A1tis.+Sua+doa%C3%A7%C3%A3o+mant%C3%A9m+ele+assim%21"
              "&currency_code=BRL")
BMC_URL = "https://buymeacoffee.com/luckcold"

VALORES_PIX = (5, 15, 30)  # botoes de valor sugerido (R$); "Outro valor" deixa a pessoa escolher
VALOR_PADRAO = 15

# Moedas que a pessoa pode escolher no PayPal (troca so o currency_code do link)
PAYPAL_MOEDAS = ("BRL", "USD", "EUR", "GBP")
_MOEDA_DO_SIMBOLO = {"R$": "BRL", "$": "USD", "US$": "USD", "€": "EUR", "£": "GBP"}


def paypal_url(moeda):
    """O link do PayPal com currency_code trocado (ou acrescentado)."""
    from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
    if not PAYPAL_URL:
        return ""
    if moeda not in PAYPAL_MOEDAS:
        return PAYPAL_URL
    p = urlsplit(PAYPAL_URL)
    q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if k != "currency_code"]
    q.append(("currency_code", moeda))
    return urlunsplit(p._replace(query=urlencode(q)))


def moeda_paypal_padrao(idioma, simbolo):
    """BRL/USD/EUR/GBP pelo simbolo de moeda do app; senao, pelo idioma."""
    m = _MOEDA_DO_SIMBOLO.get((simbolo or "").strip())
    return m if m in PAYPAL_MOEDAS else ("BRL" if idioma == "pt" else "USD")

# Meta com barra de progresso: arquivo publico no repositorio de dados, editado a mao.
META_URL = "https://raw.githubusercontent.com/LuckCold/coldmonitor-dados/main/apoio.json"
META_INTERVALO = 6 * 3600   # baixa de novo no maximo a cada 6 h (so quando a janela Apoiar abre)

# Convite no momento certo (faixa no topo da janela)
CONVITE_INTERVALO = 60 * 86400  # no maximo um convite a cada 60 dias
CONVITE_CARENCIA = 7 * 86400    # nada nos primeiros 7 dias de uso
CONVITE_DIAS_USO = 30           # marco: "voce usa o ColdMonitor ha 30 dias"
CONVITE_MANUT_C = 3             # marco: manutencao que esfriou a CPU/GPU em 3 °C ou mais

_SEM_ACENTO = str.maketrans("ÁÀÂÃÄÉÈÊËÍÌÎÏÓÒÔÕÖÚÙÛÜÇÑáàâãäéèêëíìîïóòôõöúùûüçñ",
                            "AAAAAEEEEIIIIOOOOOUUUUCNaaaaaeeeeiiiiooooouuuucn")


def _campo(id_, valor):
    return f"{id_}{len(valor):02d}{valor}"


def crc16(texto):
    """CRC16-CCITT-FALSE (polinomio 0x1021, inicio 0xFFFF), o que o BR Code usa."""
    crc = 0xFFFF
    for b in texto.encode("utf-8"):
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
            crc &= 0xFFFF
    return f"{crc:04X}"


def _limpo(texto, maximo):
    return texto.translate(_SEM_ACENTO).strip()[:maximo]


def pix_copia_e_cola(chave=None, nome=None, cidade=None, valor=None, txid="***"):
    """BR Code estatico (Manual de Padroes para Iniciacao do Pix, BCB). valor=None: a pessoa escolhe."""
    chave = (PIX_CHAVE if chave is None else chave).strip()
    nome = _limpo(PIX_NOME if nome is None else nome, 25)
    cidade = _limpo(PIX_CIDADE if cidade is None else cidade, 15)
    if not (chave and nome and cidade):
        return ""
    conta = _campo("00", "br.gov.bcb.pix") + _campo("01", chave)
    texto = (_campo("00", "01") + _campo("26", conta) + _campo("52", "0000") + _campo("53", "986")
             + (_campo("54", f"{valor:.2f}") if valor else "") + _campo("58", "BR")
             + _campo("59", nome) + _campo("60", cidade) + _campo("62", _campo("05", txid)) + "6304")
    return texto + crc16(texto)


def qr_imagem(texto, tamanho=180):
    """QR Code preto no branco (o banco precisa do contraste), como imagem PIL."""
    import qrcode
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=2, box_size=4)
    qr.add_data(texto)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white").get_image().convert("RGB")
    from PIL import Image
    return img.resize((tamanho, tamanho), Image.NEAREST)


def validar_meta(d):
    """apoio.json: {"formato": 1, "meta": {"pt": ..., "en": ..., "es": ...}, "objetivo": n,
    "arrecadado": n}. Retorna o dict ou levanta ValueError."""
    if not isinstance(d, dict) or d.get("formato") != 1:
        raise ValueError("formato")
    meta, obj, arr = d.get("meta"), d.get("objetivo"), d.get("arrecadado")
    if not isinstance(meta, dict) or not isinstance(meta.get("pt"), str) or not meta["pt"].strip():
        raise ValueError("meta")
    if not all(isinstance(v, str) for v in meta.values()):
        raise ValueError("meta")
    if isinstance(obj, bool) or not isinstance(obj, (int, float)) or obj <= 0:
        raise ValueError("objetivo")
    if isinstance(arr, bool) or not isinstance(arr, (int, float)) or arr < 0:
        raise ValueError("arrecadado")
    return d


def baixar_meta(timeout=8):
    import json
    import urllib.request
    req = urllib.request.Request(META_URL, headers={"User-Agent": "ColdMonitor"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return validar_meta(json.loads(r.read(20_000).decode("utf-8")))


def texto_meta(d, idioma):
    """(texto da meta no idioma, porcentagem 0-100) ou None se o dict for invalido."""
    try:
        validar_meta(d)
    except ValueError:
        return None
    texto = (d["meta"].get(idioma) or d["meta"]["pt"]).strip()[:120]
    return texto, max(0, min(100, round(100 * d["arrecadado"] / d["objetivo"])))


def convite(cfg, agora, dias_uso, melhora_manut, em_jogo):
    """Decide se mostra o convite agora. melhora_manut = (ts, comp, graus) ou None.
    Retorna ("manut", comp, graus) | ("uso", dias) | None. Nao grava nada."""
    if not opcoes() or cfg.get("apoio_nunca") or em_jogo:
        return None
    if agora - cfg.get("apoio_pedido_em", 0) < CONVITE_INTERVALO:
        return None
    if dias_uso * 86400 < CONVITE_CARENCIA:
        return None
    if melhora_manut and cfg.get("apoio_manut_ts") != melhora_manut[0] and melhora_manut[2] >= CONVITE_MANUT_C:
        return ("manut", melhora_manut[1], melhora_manut[2])
    if dias_uso >= CONVITE_DIAS_USO and not cfg.get("apoio_marco_uso"):
        return ("uso", int(dias_uso))
    return None


def opcoes():
    """Formas de apoio preenchidas, na ordem: ("pix"|"paypal"|"bmc", dado)."""
    saida = []
    if pix_copia_e_cola():
        saida.append(("pix", pix_copia_e_cola()))
    if PAYPAL_URL.startswith("https://"):
        saida.append(("paypal", PAYPAL_URL))
    if BMC_URL.startswith("https://"):
        saida.append(("bmc", BMC_URL))
    return saida
