"""Preparacion de la foto antes del OCR.

La camara de los lentes ve una escena completa (fondo, pantalla, mesa) y el
texto ocupa solo una parte. Aqui se mide la calidad de la foto, se localiza el
bloque de texto, se recorta sobre la imagen original y se mejora el contraste.

Todos los umbrales son configurables por .env y se calibran con fotos reales.
"""
import os

import cv2
import numpy as np
from PIL import Image, ImageOps


# Ancho al que se normaliza la imagen para medir nitidez (comparable entre fotos)
SHARP_REF_WIDTH = 1536

# Altura de caracter objetivo (px) al agrandar un recorte con texto pequeno
TARGET_TEXT_HEIGHT = float(os.getenv("OCR_TARGET_TEXT_HEIGHT", "34"))
MAX_UPSCALE = float(os.getenv("OCR_MAX_UPSCALE", "3"))

# Margen alrededor del bloque de texto (fraccion del bloque)
CROP_MARGIN = float(os.getenv("OCR_CROP_MARGIN", "0.05"))


def _gray(image: Image.Image) -> np.ndarray:

    return np.asarray(
        ImageOps.exif_transpose(image).convert("L")
    )


def analyze(image: Image.Image) -> dict:
    """Medidas de calidad de la foto: brillo y nitidez del centro."""

    gray = _gray(image)
    h, w = gray.shape

    center = gray[h // 4: 3 * h // 4, w // 4: 3 * w // 4]

    # Normalizar resolucion para que el valor no dependa del tamano de la foto
    factor = SHARP_REF_WIDTH / w
    if factor < 1:
        center = cv2.resize(
            center,
            None,
            fx=factor,
            fy=factor,
            interpolation=cv2.INTER_AREA
        )

    sharpness = float(cv2.Laplacian(center, cv2.CV_64F).var())

    return {
        "brightness": round(float(gray.mean()), 1),
        "sharpness_center": round(sharpness, 1),
        "width": int(w),
        "height": int(h),
    }


def find_text_region(image: Image.Image):
    """Busca el bloque de texto. Devuelve (x0, y0, x1, y1, alto_de_linea)
    en pixeles de la imagen original, o None si no hay nada parecido."""

    gray = _gray(image)
    h, w = gray.shape

    scale = min(1.0, 1200 / max(h, w))

    small = (
        cv2.resize(gray, None, fx=scale, fy=scale,
                   interpolation=cv2.INTER_AREA)
        if scale < 1 else gray
    )

    sh, sw = small.shape

    blurred = cv2.GaussianBlur(small, (3, 3), 0)

    gradient = cv2.morphologyEx(
        blurred,
        cv2.MORPH_GRADIENT,
        cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    )

    _, edges = cv2.threshold(
        gradient, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU
    )

    # Quitar rectas largas (bordes de la hoja, mesa, marcos): no son texto y
    # pegan el bloque de texto al borde del papel
    long_h = cv2.morphologyEx(
        edges, cv2.MORPH_OPEN,
        cv2.getStructuringElement(cv2.MORPH_RECT, (max(15, sw // 6), 1))
    )
    long_v = cv2.morphologyEx(
        edges, cv2.MORPH_OPEN,
        cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(15, sh // 6)))
    )
    straight = cv2.dilate(
        cv2.bitwise_or(long_h, long_v),
        cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
    )
    edges = cv2.bitwise_and(edges, cv2.bitwise_not(straight))

    # Unir letras y palabras de una misma linea
    kernel_w = max(9, sw // 55)

    joined = cv2.morphologyEx(
        edges,
        cv2.MORPH_CLOSE,
        cv2.getStructuringElement(cv2.MORPH_RECT, (kernel_w, 3))
    )

    contours, _ = cv2.findContours(
        joined, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
    )

    lines = []

    for contour in contours:

        x, y, bw, bh = cv2.boundingRect(contour)

        if bw < sw * 0.04 or bh < 5 or bh > sh * 0.10:
            continue

        if bw / bh < 1.8:
            continue

        density = cv2.countNonZero(edges[y:y + bh, x:x + bw]) / (bw * bh)

        # Ni vacio ni macizo: el texto tiene una densidad de bordes intermedia
        if density < 0.12 or density > 0.85:
            continue

        lines.append((x, y, bw, bh))

    if not lines:
        return None

    # Quedarse con el grupo de lineas mas grande: las lineas de un mismo
    # bloque de texto estan cerca unas de otras; el fondo suele estar suelto
    heights = [bh for _, _, _, bh in lines]
    gap = 2.0 * float(np.median(heights))

    parent = list(range(len(lines)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, (xa, ya, wa, ha) in enumerate(lines):
        for j in range(i + 1, len(lines)):
            xb, yb, wb, hb = lines[j]

            near_x = xa - gap <= xb + wb and xb - gap <= xa + wa
            near_y = ya - gap <= yb + hb and yb - gap <= ya + ha

            if near_x and near_y:
                parent[find(i)] = find(j)

    groups = {}
    for i, item in enumerate(lines):
        groups.setdefault(find(i), []).append(item)

    def regularity(group):
        """Un bloque de texto tiene varias lineas de altura parecida."""

        hs = [bh for _, _, _, bh in group]
        median = float(np.median(hs))
        similar = sum(1 for v in hs if 0.6 * median <= v <= 1.6 * median)

        return (similar, sum(bw * bh for _, _, bw, bh in group))

    lines = max(groups.values(), key=regularity)

    x0 = min(x for x, _, _, _ in lines)
    y0 = min(y for _, y, _, _ in lines)
    x1 = max(x + bw for x, _, bw, _ in lines)
    y1 = max(y + bh for _, y, _, bh in lines)

    typical = float(np.median([bh for _, _, _, bh in lines]))

    # Al menos media linea de aire arriba y abajo (no cortar la primera linea)
    margin_x = max(int((x1 - x0) * CROP_MARGIN), int(typical)) + 4
    margin_y = max(int((y1 - y0) * CROP_MARGIN), int(typical)) + 4

    x0 = max(0, x0 - margin_x)
    y0 = max(0, y0 - margin_y)
    x1 = min(sw, x1 + margin_x)
    y1 = min(sh, y1 + margin_y)

    line_height = float(np.median([bh for _, _, _, bh in lines]))

    inv = 1 / scale

    return (
        int(x0 * inv),
        int(y0 * inv),
        int(x1 * inv),
        int(y1 * inv),
        line_height * inv,
    )


def enhance(gray: np.ndarray, line_height: float | None = None) -> Image.Image:
    """Contraste local (CLAHE) y, si el texto es pequeno, ampliacion."""

    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    out = clahe.apply(gray)

    if line_height and line_height > 0:

        # La altura de la caja de linea es ~1.4 veces la de una letra
        char_height = line_height / 1.4
        factor = TARGET_TEXT_HEIGHT / max(char_height, 1)

        if factor > 1.15:
            factor = min(factor, MAX_UPSCALE)
            out = cv2.resize(
                out, None, fx=factor, fy=factor,
                interpolation=cv2.INTER_CUBIC
            )

    return Image.fromarray(out)


def crop_variant(image: Image.Image):
    """Recorte del bloque de texto ya mejorado, o None si no se encontro.
    Devuelve (imagen, alto_de_linea_original)."""

    region = find_text_region(image)

    if region is None:
        return None

    x0, y0, x1, y1, line_height = region

    if (x1 - x0) < 40 or (y1 - y0) < 12:
        return None

    gray = _gray(image)[y0:y1, x0:x1]

    return enhance(gray, line_height), line_height
