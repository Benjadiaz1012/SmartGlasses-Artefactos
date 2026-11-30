"""Pruebas del motor OCR intercambiable."""
from PIL import Image
import ocr
from PIL import ImageDraw, ImageFont
from pathlib import Path

# 1) agrupacion en renglones: orden de lectura correcto aunque lleguen desordenados
box = lambda x, y, w=80, h=20: [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]
dets = [
    (box(200, 102), "mundo", 0.9),
    (box(10, 100), "Hola", 0.9),
    (box(10, 200), "segunda", 0.8),
    (box(150, 203), "linea", 0.8),
]
orden = [i["text"] for i in ocr.group_lines(dets)]
assert orden == ["Hola", "mundo", "segunda", "linea"], orden

# 2) tesseract sigue igual por defecto
im = Image.new("RGB", (400, 120), "white")

font_path = next(
    (p for p in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "C:/Windows/Fonts/arial.ttf",
    ) if Path(p).is_file()),
    None,
)
font = ImageFont.truetype(font_path, 48) if font_path else ImageFont.load_default()
ImageDraw.Draw(im).text((20, 30), "Hola mundo", fill="black", font=font)
r = ocr.extract_text(im)
assert "Hola" in r["text"] and r["words"] >= 2, r

# 3) easyocr: misma interfaz de salida
r2 = ocr.extract_text(im, engine="easyocr")
assert set(r2) == {"text", "conf", "words"} and "Hola" in r2["text"], r2
assert 0 <= r2["conf"] <= 1
# 4) filtro de confianza de easyocr
r3 = ocr.extract_text(im, engine="easyocr", min_word_conf=99.9)
assert r3["text"] == "" and r3["words"] == 0, r3
print("MOTORES OCR: TODAS LAS PRUEBAS OK", "| easyocr:", repr(r2["text"]))

# 4b) renglones apilados cuyas cajas se pisan en vertical no se mezclan
dets = [
    (box(718, 700, 296, 48), "una taza de cafe", 0.8),
    (box(735, 660, 266, 62), "Compartamos", 0.8),
]
orden = [i["text"] for i in ocr.group_lines(dets)]
assert orden == ["Compartamos", "una taza de cafe"], orden

# 5) bloque principal: el texto suelto lejos del bloque se descarta
box = lambda x, y, w=300, h=40: [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]
dets = [
    (box(300, 400), "ERGONOMIC", 0.8),
    (box(300, 450), "MOUSE", 0.8),
    (box(320, 500), "Rokytop", 0.7),
    (box(1400, 900, 120, 40), "Christmas", 0.9),
    (box(1450, 950, 100, 30), "Cookies", 0.9),
]
main = ocr.select_main_block(dets, 1600, 1000)
assert [d[1] for d in main] == ["ERGONOMIC", "MOUSE", "Rokytop"], [d[1] for d in main]
assert len(ocr.select_main_block(dets[:2], 1600, 1000)) == 2
# dos parrafos separados de la misma pagina se conservan
dets2 = [(box(300, 100), "Titulo", 0.9), (box(300, 140), "primer", 0.9), (box(300, 180), "parrafo", 0.9),
         (box(300, 700), "segundo", 0.9), (box(300, 740), "parrafo", 0.9), (box(300, 780), "largo", 0.9)]
assert len(ocr.select_main_block(dets2, 1600, 1000)) == 6

# 6) fotos oscuras se aclaran; las normales no cambian
import numpy as np
dark = np.full((50, 50, 3), 30, dtype="uint8")
assert ocr._auto_gamma(dark).mean() > 70
bright = np.full((50, 50, 3), 140, dtype="uint8")
assert (ocr._auto_gamma(bright) == bright).all()
print("BLOQUE PRINCIPAL Y GAMMA: OK")
