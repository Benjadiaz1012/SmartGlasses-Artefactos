"""Lectura inteligente: prueba varias versiones de la foto y se queda con la
que mas texto coherente recupera.

Orden: recorte del bloque de texto (psm 6) -> foto completa (psm 3) ->
recorte girado. Se detiene en cuanto una version es suficientemente buena.
Opcionalmente consulta un segundo motor si ninguna lo fue.
"""
import os
import re
import time

from PIL import Image, ImageOps

import ocr
import preprocess


# Puntaje (palabras plausibles x confianza) para dejar de probar variantes
GOOD_SCORE = float(os.getenv("SMART_GOOD_SCORE", "6"))

# Confianza minima por palabra al puntuar variantes
SMART_MIN_WORD_CONF = float(os.getenv("SMART_MIN_WORD_CONF", "50"))

# Motor de respaldo si ninguna variante llega a GOOD_SCORE ("" = apagado)
OCR_FALLBACK_ENGINE = os.getenv("OCR_FALLBACK_ENGINE", "").strip().lower()

_WORD = re.compile(r"^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]{3,}[.,;:!?]?$")
_VOWEL = re.compile(r"[aeiouáéíóúüAEIOUÁÉÍÓÚÜ]")
_CONSONANTS = re.compile(r"[bcdfghjklmnñpqrstvwxyzBCDFGHJKLMNÑPQRSTVWXYZ]{5,}")


def plausible_words(text: str) -> int:
    """Palabras que parecen palabras: 3 o mas letras, con vocal y sin
    rachas largas de consonantes (filtra la basura tipica del OCR)."""

    count = 0

    for token in text.split():

        if (
            _WORD.match(token)
            and _VOWEL.search(token)
            and not _CONSONANTS.search(token)
        ):
            count += 1

    return count


def quality(result: dict) -> float:
    """Fraccion de las piezas reconocidas que parecen palabras."""

    tokens = len(result["text"].split())

    return plausible_words(result["text"]) / tokens if tokens else 0.0


def score(result: dict) -> float:

    return plausible_words(result["text"]) * result["conf"] * quality(result)


# Motor principal: con fotos reales de la camara EasyOCR lee mucho mas que
# Tesseract. Si no esta instalado se usa solo Tesseract.
SMART_PRIMARY = os.getenv("SMART_PRIMARY", "easyocr").strip().lower()

# Confianza minima (0-100) por palabra de EasyOCR; descarta el texto de fondo
EASY_MIN_WORD_CONF = float(os.getenv("EASY_MIN_WORD_CONF", "30"))


def easyocr_available() -> bool:

    if SMART_PRIMARY != "easyocr":
        return False

    try:
        import easyocr  # noqa: F401
        return True
    except ImportError:
        return False


def _run(image: Image.Image, psm: str, engine=None) -> dict:

    return ocr.extract_text(
        image,
        psm=psm,
        min_word_conf=SMART_MIN_WORD_CONF,
        engine=engine
    )


def _run_easy(image: Image.Image, enhanced: bool) -> dict:

    return ocr.extract_text(
        image,
        engine="easyocr",
        min_word_conf=EASY_MIN_WORD_CONF,
        easy_enhance=enhanced,
        easy_options=(
            {"text_threshold": 0.5, "low_text": 0.3} if enhanced else None
        )
    )


def read(image: Image.Image) -> dict:
    """Devuelve el resultado de extract_text mas 'variant', 'score',
    'analysis' y 'tried'."""

    start = time.monotonic()

    analysis = preprocess.analyze(image)
    analysis["text_height"] = None

    best = None
    best_variant = ""
    tried = []

    def consider(name, result):

        nonlocal best, best_variant

        value = score(result)
        tried.append((name, round(value, 2)))

        if best is None or value > score(best):
            best, best_variant = result, name

        # Solo cuenta como "suficiente" si ademas casi todo es texto real
        return value if quality(result) >= 0.75 else 0.0

    if easyocr_available():

        for name, enhanced in (("easy", False), ("easy_contraste", True)):

            try:
                value = consider(name, _run_easy(image, enhanced))
            except Exception:
                tried.append((f"{name}_error", 0))
                continue

            if value >= GOOD_SCORE:
                return _finish(best, best_variant, analysis, tried, start)

    crop = preprocess.crop_variant(image)

    if crop is not None:

        crop_image, line_height = crop
        analysis["text_height"] = round(line_height, 1)

        if consider("recorte_psm6", _run(crop_image, "6")) >= GOOD_SCORE:
            return _finish(best, best_variant, analysis, tried, start)

    if consider("completa_psm3", _run(image, "3")) >= GOOD_SCORE:
        return _finish(best, best_variant, analysis, tried, start)

    # Texto girado: probar el recorte (o la foto reducida) a 90, 180 y 270
    base = crop[0] if crop is not None else ImageOps.exif_transpose(image)

    if base.width * base.height > 2_500_000:
        base = base.copy()
        base.thumbnail((2000, 2000))

    for degrees in (180, 90, 270):

        if consider(
            f"giro{degrees}_psm6",
            _run(base.rotate(degrees, expand=True), "6")
        ) >= GOOD_SCORE:
            break

    if score(best) < GOOD_SCORE and OCR_FALLBACK_ENGINE:

        try:
            consider(
                f"{OCR_FALLBACK_ENGINE}_completa",
                _run(image, "3", engine=OCR_FALLBACK_ENGINE)
            )
        except Exception:
            tried.append((f"{OCR_FALLBACK_ENGINE}_error", 0))

    return _finish(best, best_variant, analysis, tried, start)


def _finish(best, variant, analysis, tried, start):

    result = dict(best)
    result["variant"] = variant
    result["score"] = round(score(best), 2)
    result["analysis"] = analysis
    result["tried"] = tried
    result["seconds"] = round(time.monotonic() - start, 2)

    return result
