import os
import threading

import numpy as np
import pytesseract
from PIL import Image, ImageOps
from pytesseract import Output


# Ajustes configurables por .env (se calibran con tools/eval_ocr.py)
OCR_PSM = os.getenv("OCR_PSM", "3")
OCR_MIN_WORD_CONF = float(os.getenv("OCR_MIN_WORD_CONF", "0"))

# Motor: "tesseract" (por defecto) o "easyocr" (pip install easyocr)
OCR_ENGINE = os.getenv("OCR_ENGINE", "tesseract").strip().lower()

# Lado maximo de la imagen para EasyOCR (limita el tiempo de proceso)
EASYOCR_MAX_SIDE = int(os.getenv("EASYOCR_MAX_SIDE", "1600"))

_easy_reader = None
_easy_lock = threading.Lock()


def _get_easy_reader():
    """Carga EasyOCR una sola vez (espanol e ingles; GPU si hay)."""

    global _easy_reader

    with _easy_lock:

        if _easy_reader is None:

            import easyocr

            try:
                import torch
                gpu = torch.cuda.is_available()
            except ImportError:
                gpu = False

            _easy_reader = easyocr.Reader(
                ["es", "en"],
                gpu=gpu,
                verbose=False
            )

        return _easy_reader


def group_lines(detections):
    """Ordena detecciones de EasyOCR en renglones de arriba a abajo
    y de izquierda a derecha. detections: (caja, texto, confianza)."""

    items = []

    for box, text, conf in detections:

        ys = [p[1] for p in box]
        xs = [p[0] for p in box]

        items.append({
            "text": text.strip(),
            "conf": float(conf),
            "x": min(xs),
            "yc": (min(ys) + max(ys)) / 2,
            "h": max(ys) - min(ys),
        })

    items.sort(key=lambda i: i["yc"])

    lines = []

    for item in items:

        if lines and abs(item["yc"] - lines[-1][0]["yc"]) < 0.6 * max(
            item["h"], lines[-1][0]["h"]
        ):
            lines[-1].append(item)

        else:
            lines.append([item])

    ordered = []

    for line in lines:
        ordered.extend(sorted(line, key=lambda i: i["x"]))

    return ordered


def _extract_easyocr(
    image: Image.Image,
    min_word_conf: float,
    enhance: bool = False,
    options: dict | None = None
) -> dict:
    """enhance: contraste local (CLAHE) antes de leer.
    options: parametros del detector de EasyOCR (text_threshold, low_text)."""

    rgb = image.convert("RGB")
    rgb.thumbnail((EASYOCR_MAX_SIDE, EASYOCR_MAX_SIDE))

    array = np.asarray(rgb)

    if enhance:
        import cv2

        lab = cv2.cvtColor(array, cv2.COLOR_RGB2LAB)
        lab[:, :, 0] = cv2.createCLAHE(
            clipLimit=2.0, tileGridSize=(8, 8)
        ).apply(lab[:, :, 0])
        array = cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)

    reader = _get_easy_reader()

    with _easy_lock:
        detections = reader.readtext(array, **(options or {}))

    kept = [
        item
        for item in group_lines(detections)
        if item["text"] and item["conf"] * 100 >= min_word_conf
    ]

    words = sum(len(item["text"].split()) for item in kept)

    average = (
        sum(item["conf"] for item in kept) / len(kept)
        if kept else 0
    )

    return {
        "text": " ".join(item["text"] for item in kept),
        "conf": round(average, 4),
        "words": words
    }


def extract_text(
    image: Image.Image,
    psm: str | None = None,
    min_word_conf: float | None = None,
    engine: str | None = None,
    easy_enhance: bool = False,
    easy_options: dict | None = None
) -> dict:
    """Reconoce texto. psm, min_word_conf y engine se pueden forzar
    (evaluacion)."""

    engine = (engine or OCR_ENGINE).lower()

    psm = str(psm if psm is not None else OCR_PSM)
    min_word_conf = (
        OCR_MIN_WORD_CONF
        if min_word_conf is None
        else min_word_conf
    )

    if engine == "easyocr":
        return _extract_easyocr(
            image, max(0, min_word_conf), easy_enhance, easy_options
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
