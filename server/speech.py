"""Texto que se le dice al usuario: limpieza para la voz y avisos de guia."""
import os
import re


# Umbrales de guia (sin calibrar con la camara real: ajustar con .env)
GUIDE_DARK = float(os.getenv("GUIDE_DARK", "60"))
GUIDE_BLUR = float(os.getenv("GUIDE_BLUR", "30"))
GUIDE_SMALL_TEXT_PX = float(os.getenv("GUIDE_SMALL_TEXT_PX", "22"))


# Palabras de 1 o 2 letras que si existen en espanol (el resto es ruido del OCR)
_SHORT_OK = {
    "a", "y", "o", "e", "u", "de", "la", "el", "en", "un", "se", "no", "si",
    "sí", "es", "al", "lo", "le", "me", "mi", "su", "tu", "ya", "te", "ni",
    "su", "da", "va", "ve", "ha", "he", "fe", "yo", "tú", "él", "mí", "ir",
}


def _is_word(token: str) -> bool:

    return bool(
        re.match(r"^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]{3,}[.,;:!?]?$", token)
        and re.search(r"[aeiouáéíóúüAEIOUÁÉÍÓÚÜ]", token)
        and not re.search(r"[bcdfghjklmnñpqrstvwxyz]{5,}", token, re.I)
    )


def _trim_noise_edges(tokens: list, run: int = 3) -> list:
    """Quita basura al inicio y al final. El texto de verdad empieza en una
    palabra que parece palabra y que tiene cerca (en 3 piezas) otra mas; las
    palabras cortas legitimas (yo, ya, de, la) no cuentan como basura."""

    if len(tokens) < 2 * run:
        return tokens

    strict = [_is_word(t) or t.isdigit() for t in tokens]

    def good(flags, i):
        return flags[i] and sum(flags[i:i + run]) >= 2

    def first_good(flags):
        for i in range(len(flags) - run + 1):
            if good(flags, i):
                return i
        return None

    start = first_good(strict)

    if start is None:
        return tokens

    from_right = first_good(strict[::-1])

    end = len(tokens) - (from_right or 0)

    return tokens[start:end]


def enough_text(text: str, conf: float) -> bool:
    """True si hay texto de verdad: 2 o mas palabras, o una sola palabra
    larga (un letrero) leida con mucha seguridad. Evita leer basura."""

    tokens = [
        t.strip(".,;:!?'\"“”‘’()[]") for t in text.split()
    ]
    tokens = [t for t in tokens if t]

    real = [t for t in tokens if _is_word(t)]
    numbers = [t for t in tokens if t.isdigit()]

    if len(real) >= 2:
        return True

    # Un letrero de una sola palabra larga, leido con mucha seguridad
    if len(real) == 1 and len(real[0]) >= 4 and conf >= 0.85:
        return True

    # Una palabra larga (nombre de producto) con confianza aceptable
    if len(real) == 1 and len(real[0]) >= 6 and conf >= 0.6:
        return True

    # Un precio o numero suelto: pocas piezas y muy seguro
    return not real and bool(numbers) and len(tokens) <= 3 and conf >= 0.9


def clean_for_speech(text: str) -> str:
    """Quita basura del OCR y deja el texto agradable para la voz."""

    text = text.replace("­", "")

    # Palabras cortadas por guion al final de renglon: "pes- cado" -> "pescado"
    text = re.sub(r"(\w)- ([a-záéíóúüñ])", r"\1\2", text)

    # Simbolos que la voz leeria mal
    text = re.sub(r"\$\s?(\d+(?:[.,]\d+)?)", r"\1 dólares", text)
    text = text.replace("%", " por ciento")
    text = text.replace("&", " y ")

    tokens = []

    for token in text.split():

        # Descartar trozos sin una sola letra o numero (| _ ~ — ...)
        if not re.search(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ0-9]", token):
            continue

        token = token.strip("|_~^*#<>{}[]\\")
        bare = re.sub(r"[^\wáéíóúüñÁÉÍÓÚÜÑ]", "", token)

        # Fragmentos de 1-2 letras que no son palabras ni numeros: ruido
        if len(bare) <= 2 and not bare.isdigit() and bare.lower() not in _SHORT_OK:
            continue

        tokens.append(token)

    tokens = _trim_noise_edges([t for t in tokens if t])

    text = " ".join(tokens)

    text = re.sub(r"\s+([,.;:!?])", r"\1", text)

    if text and text[-1] not in ".!?":
        text += "."

    return text


def guidance(analysis: dict, has_text: bool) -> str:
    """Que decirle al usuario cuando no se pudo leer, segun la causa."""

    if analysis["brightness"] < GUIDE_DARK:
        return "Hay muy poca luz. Busca más luz e intenta de nuevo."

    if analysis["sharpness_center"] < GUIDE_BLUR:
        return (
            "La imagen está borrosa. Aleja un poco el texto, "
            "unos veinticinco centímetros, y mantén quieta la cabeza."
        )

    text_height = analysis.get("text_height")

    if text_height and text_height < GUIDE_SMALL_TEXT_PX:
        return "El texto se ve muy pequeño. Acércalo un poco e intenta de nuevo."

    if has_text:
        return "La lectura puede ser incorrecta."

    return (
        "No encontré texto. Centra la hoja frente a los lentes, "
        "a unos veinticinco centímetros."
    )
