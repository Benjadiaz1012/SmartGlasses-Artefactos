import os

import pytesseract
from PIL import Image, ImageOps
from pytesseract import Output


# Ajustes configurables por .env (se calibran con tools/eval_ocr.py)
OCR_PSM = os.getenv("OCR_PSM", "3")
OCR_MIN_WORD_CONF = float(os.getenv("OCR_MIN_WORD_CONF", "0"))


def extract_text(
    image: Image.Image,
    psm: str | None = None,
    min_word_conf: float | None = None
) -> dict:
    """Reconoce texto. psm y min_word_conf se pueden forzar (evaluacion)."""

    psm = str(psm if psm is not None else OCR_PSM)
    min_word_conf = (
        OCR_MIN_WORD_CONF
        if min_word_conf is None
        else min_word_conf
    )

    # Convertir la imagen a escala de grises
    image = ImageOps.grayscale(image)

    # Mejorar el contraste
    image = ImageOps.autocontrast(image)

    # Ejecutar el reconocimiento de texto
    data = pytesseract.image_to_data(
        image,
        lang="spa+eng",
        config=f"--oem 3 --psm {psm}",
        output_type=Output.DICT,
        timeout=20
    )

    words = []
    confidences = []

    # Recorrer las palabras reconocidas; las de confianza muy baja
    # suelen ser basura y no se deben leer en voz alta
    for i in range(len(data["text"])):

        word = data["text"][i].strip()
        confidence = float(data["conf"][i])

        if word and confidence >= max(0, min_word_conf):
            words.append(word)
            confidences.append(confidence)

    # Unir las palabras reconocidas
    text = " ".join(words)

    # Calcular confianza promedio
    average_confidence = (
        sum(confidences) / len(confidences)
        if confidences else 0
    )

    return {
        "text": text,
        "conf": round(average_confidence / 100, 4),
        "words": len(words)
    }
