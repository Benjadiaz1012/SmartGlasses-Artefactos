"""Pruebas del motor OCR intercambiable."""
from PIL import Image
import ocr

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
from PIL import ImageDraw, ImageFont
ImageDraw.Draw(im).text((20, 30), "Hola mundo", fill="black", font=ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 48))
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
