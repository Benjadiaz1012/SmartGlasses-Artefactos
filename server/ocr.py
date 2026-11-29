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
                gpu = torch.cuda.is_available() and os.getenv("EASY_GPU", "1") == "1"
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
    y de izquierda a derecha. detections: (caja, texto, confianza).

    Dos cajas son del mismo renglon si estan a la misma altura Y una al lado
    de la otra. Dos renglones apilados cuyas cajas se pisan un poco en
    vertical (comun en letra grande) tienen mucho solapamiento horizontal y
    se mantienen separados."""

    items = []

    for box, text, conf in detections:

        ys = [p[1] for p in box]
        xs = [p[0] for p in box]

        items.append({
            "text": text.strip(),
            "conf": float(conf),
            "x": min(xs),
            "x1": max(xs),
            "yc": (min(ys) + max(ys)) / 2,
            "h": max(ys) - min(ys),
        })

    items.sort(key=lambda i: i["yc"])

    def side_by_side(a, b):

        overlap = min(a["x1"], b["x1"]) - max(a["x"], b["x"])
        narrow = min(a["x1"] - a["x"], b["x1"] - b["x"])

        return overlap < 0.3 * max(narrow, 1)

    lines = []

    for item in items:

        if (
            lines
            and abs(item["yc"] - lines[-1][0]["yc"]) < 0.6 * max(
                item["h"], lines[-1][0]["h"]
            )
            and all(side_by_side(item, other) for other in lines[-1])
        ):
            lines[-1].append(item)

        else:
            lines.append([item])

    ordered = []

    for line in lines:
        ordered.extend(sorted(line, key=lambda i: i["x"]))

    return ordered


# Quedarse solo con el bloque de texto principal (descarta letreros, camisetas
# y otros textos sueltos de la escena). "0" para leer todo.
EASY_MAIN_BLOCK = os.getenv("EASY_MAIN_BLOCK", "1") == "1"

# Distancia maxima entre cajas del mismo bloque, en alturas de linea
EASY_BLOCK_GAP = float(os.getenv("EASY_BLOCK_GAP", "3.0"))

# Ademas del bloque principal se conservan los bloques cuyo peso sea al menos
# esta fraccion del principal (parrafos separados de una misma pagina)
EASY_BLOCK_KEEP = float(os.getenv("EASY_BLOCK_KEEP", "0.35"))


def _auto_gamma(array: np.ndarray) -> np.ndarray:
    """Aclara las fotos oscuras (exposicion corta) hacia un brillo medio."""

    import cv2

    mean = float(array.mean())

    if mean >= 90 or mean < 5:
        return array

    gamma = np.log(0.45) / np.log(mean / 255.0)
    gamma = min(max(gamma, 0.35), 1.0)

    table = (np.linspace(0, 1, 256) ** gamma * 255).astype("uint8")

    return cv2.LUT(array, table)


def select_main_block(detections, width: int, height: int):
    """De las detecciones (caja, texto, confianza) deja las del grupo mas
    importante: el de mayor area x confianza, con preferencia por el centro
    de la foto. Las cajas cercanas (hasta EASY_BLOCK_GAP alturas) forman un
    grupo."""

    if len(detections) < 3:
        return detections

    boxes = []

    for box, _, conf in detections:
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        boxes.append((min(xs), min(ys), max(xs), max(ys), float(conf)))

    gap = EASY_BLOCK_GAP * float(np.median([b[3] - b[1] for b in boxes]))

    parent = list(range(len(boxes)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, a in enumerate(boxes):
        for j in range(i + 1, len(boxes)):
            b = boxes[j]

            if (
                a[0] - gap <= b[2] and b[0] - gap <= a[2]
                and a[1] - gap <= b[3] and b[1] - gap <= a[3]
            ):
                parent[find(i)] = find(j)

    groups = {}

    for i in range(len(boxes)):
        groups.setdefault(find(i), []).append(i)

    def weight(indexes):

        area = sum(
            (boxes[i][2] - boxes[i][0]) * (boxes[i][3] - boxes[i][1])
            * boxes[i][4]
            for i in indexes
        )

        cx = np.mean([(boxes[i][0] + boxes[i][2]) / 2 for i in indexes])
        cy = np.mean([(boxes[i][1] + boxes[i][3]) / 2 for i in indexes])

        dist = float(np.hypot(cx / width - 0.5, cy / height - 0.5))

        return area * (1.0 - 0.6 * min(dist / 0.7, 1.0))

    weights = {root: weight(indexes) for root, indexes in groups.items()}
    top = max(weights.values())

    keep = sorted(
        i
        for root, indexes in groups.items()
        if weights[root] >= EASY_BLOCK_KEEP * top
        for i in indexes
    )

    return [detections[i] for i in keep]


# Detectar sobre una copia reducida (rapido) pero reconocer cada linea sobre
# la foto a resolucion completa: mas detalle en letras pequenas.
EASY_FULLRES = os.getenv("EASY_FULLRES", "1") == "1"


def _detect_and_recognize(reader, small: np.ndarray, full: np.ndarray, options):
    """Detecta cajas en `small` y lee cada una sobre `full` (misma escena a
    mayor resolucion). Devuelve [(caja, texto, confianza)] en coordenadas de
    `small`."""

    import cv2

    options = options or {}

    horizontal, free = reader.detect(small, **options)
    horizontal, free = horizontal[0], free[0]

    if not horizontal and not free:
        return []

    fx = full.shape[1] / small.shape[1]
    fy = full.shape[0] / small.shape[0]

    h_scaled = [
        [int(x0 * fx), int(x1 * fx), int(y0 * fy), int(y1 * fy)]
        for x0, x1, y0, y1 in horizontal
    ]
    f_scaled = [
        [[int(px * fx), int(py * fy)] for px, py in polygon]
        for polygon in free
    ]

    gray = cv2.cvtColor(full, cv2.COLOR_RGB2GRAY)

    results = reader.recognize(gray, h_scaled, f_scaled)

    # De coordenadas de la foto completa a las de la copia reducida
    scaled = []

    for box, text, conf in results:
        scaled.append((
            [[px / fx, py / fy] for px, py in box],
            text,
            conf,
        ))

    return scaled


def _extract_easyocr(
    image: Image.Image,
    min_word_conf: float,
    enhance: bool = False,
    options: dict | None = None
) -> dict:
    """enhance: contraste local (CLAHE) antes de leer.
    options: parametros del detector de EasyOCR (text_threshold, low_text)."""

    rgb = image.convert("RGB")
    full = _auto_gamma(np.asarray(rgb))

    small_img = rgb.copy()
    small_img.thumbnail((EASYOCR_MAX_SIDE, EASYOCR_MAX_SIDE))
    array = _auto_gamma(np.asarray(small_img))

    if enhance:
        import cv2

        def clahe(arr):
            lab = cv2.cvtColor(arr, cv2.COLOR_RGB2LAB)
            lab[:, :, 0] = cv2.createCLAHE(
                clipLimit=2.0, tileGridSize=(8, 8)
            ).apply(lab[:, :, 0])
            return cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)

        array = clahe(array)
        full = clahe(full)

    reader = _get_easy_reader()

    detections = None

    with _easy_lock:

        if EASY_FULLRES and full.shape[1] > array.shape[1]:

            try:
                detections = _detect_and_recognize(
                    reader, array, full, options
                )
            except Exception:
                detections = None

        if detections is None:
            detections = reader.readtext(array, **(options or {}))

    if EASY_MAIN_BLOCK:
        height_px, width_px = array.shape[:2]
        detections = select_main_block(detections, width_px, height_px)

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
