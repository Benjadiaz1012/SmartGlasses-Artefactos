"""Pruebas de la preparacion de imagen, la lectura inteligente y los avisos.

Las escenas se generan aqui (fondo con ruido y una hoja con texto): son una
linea base, no sustituyen a fotos reales de la camara.
"""
import base64, io, os, random, sys, types, wave

os.environ["API_TOKEN"] = "token-de-prueba"
os.environ["SMART_PRIMARY"] = "tesseract"   # pruebas rapidas: EasyOCR se prueba aparte

def _wav():
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(b"\0\0" * 1600)
    return b.getvalue()

fake_tts = types.ModuleType("tts")
spoken = {}
def _gen(text):
    spoken["last"] = text
    return _wav()
fake_tts.generate_audio = _gen
fake_tts.audio_to_base64 = lambda a: base64.b64encode(a).decode()
sys.modules["tts"] = fake_tts

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from fastapi.testclient import TestClient

import preprocess, smart_ocr, speech
from app import app

from pathlib import Path

def _find_font() -> str | None:
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
    ]
    for path in candidates:
        if Path(path).is_file():
            return path
    return None

FONT = _find_font()

def _load_font(size: int):
    if FONT:
        return ImageFont.truetype(FONT, size)
    return ImageFont.load_default()

LINES = ["Tome una tableta cada ocho horas", "despues de los alimentos.",
         "Mantengase fuera del alcance", "de los ninos. Consulte a su medico."]


def scene(size=34, blur=0, angle=0, bright=1.0, seed=1, text=True):
    rnd = random.Random(seed)
    W, H = 2304, 1296
    bg = np.random.RandomState(seed).randint(90, 170, (H // 48, W // 48)).astype("uint8")
    img = Image.fromarray(bg).resize((W, H), Image.BICUBIC).convert("RGB")
    d = ImageDraw.Draw(img)
    for _ in range(25):
        x, y = rnd.randrange(W), rnd.randrange(H)
        d.rectangle([x, y, x + rnd.randrange(60, 300), y + rnd.randrange(20, 200)], outline=(20, 20, 20), width=3)
    if text:
        paper = Image.new("RGB", (900, 520), (238, 238, 232))
        pd = ImageDraw.Draw(paper)
        f = _load_font(size)
        y = 50
        for ln in LINES:
            pd.text((40, y), ln, fill=(25, 25, 25), font=f)
            y += int(size * 1.6)
        paper = paper.rotate(angle, expand=True, fillcolor=(120, 120, 120))
        img.paste(paper, (700, 350))
    if blur:
        img = img.filter(ImageFilter.GaussianBlur(blur))
    return Image.fromarray((np.asarray(img).astype(float) * bright).clip(0, 255).astype("uint8"))


def has_text(result):
    """Recupera al menos 6 de las 8 palabras clave del texto de la hoja."""
    t = result["text"].lower()
    keys = ["tableta", "ocho", "horas", "alimentos", "mantengase", "alcance", "ninos", "medico"]
    return sum(k in t for k in keys) >= 6

# 1) la lectura inteligente recupera el texto en escenas con fondo
for kw in ({}, {"blur": 0.8, "size": 26, "angle": -4}, {"bright": 0.25}):
    r = smart_ocr.read(scene(**kw))
    assert has_text(r), (kw, r["text"][:80], r["tried"])
    assert r["analysis"]["width"] == 2304

# 2) el texto de abajo hacia arriba tambien se lee (giro de 180)
r = smart_ocr.read(scene().rotate(180))
assert has_text(r), (r["text"][:80], r["tried"])

# 3) medidas de calidad
a_ok = preprocess.analyze(scene())
a_dark = preprocess.analyze(scene(bright=0.15))
a_blur = preprocess.analyze(scene(blur=6))
assert a_dark["brightness"] < speech.GUIDE_DARK < a_ok["brightness"], (a_dark, a_ok)
assert a_blur["sharpness_center"] < a_ok["sharpness_center"] / 4, (a_blur, a_ok)

# 4) limpieza para la voz
assert speech.clean_for_speech("Ñ ale e e a Tome una tableta cada ocho horas ~ | despues de los alimen- tos. Cuesta $5 & 10%") == \
    "Tome una tableta cada ocho horas despues de los alimentos. Cuesta 5 dólares y 10 por ciento."
assert speech.clean_for_speech("Hola mundo") == "Hola mundo."
assert speech.clean_for_speech("| ~ _ — .") == ""

# 4b) basura con numeros sueltos no cuenta como texto
assert not speech.enough_text("7 4 a7 aes Yo e ES 2 y Ne", 0.63)
assert speech.enough_text("Mantengase fuera del alcance", 0.5)
assert speech.enough_text("SALIDA", 0.9) and not speech.enough_text("SALIDA", 0.5)
assert speech.enough_text("12 50", 0.95)
assert speech.enough_text("Tetralisal' 300.", 0.65)
assert not speech.enough_text("ASA 7", 0.65)

# 5) avisos segun la causa
g = speech.guidance
assert "poca luz" in g({"brightness": 20, "sharpness_center": 500, "text_height": 50}, False)
assert "borrosa" in g({"brightness": 120, "sharpness_center": 5, "text_height": 50}, False)
assert "pequeño" in g({"brightness": 120, "sharpness_center": 500, "text_height": 8}, False)
assert "No encontré texto" in g({"brightness": 120, "sharpness_center": 500, "text_height": None}, False)

# 6) por la API: lectura correcta, y aviso hablado cuando no hay texto
client = TestClient(app)
H = {"X-Token": "token-de-prueba"}

def post(img):
    b = io.BytesIO(); img.save(b, "JPEG", quality=90)
    return client.post("/process", headers=H, files={"file": ("f.jpg", b.getvalue(), "image/jpeg")}, data={"mode": "leer"}).json()

j = post(scene())
assert j["hint"] in ("ok", "low_conf") and "tableta" in spoken["last"].lower(), (j["hint"], spoken)
assert j["info"]["variant"] and j["info"]["seconds"] > 0

j = post(scene(text=False, bright=0.15))
assert j["hint"] == "no_text" and "poca luz" in spoken["last"], (j["hint"], spoken)

j = post(scene(text=False, blur=7))
assert j["hint"] == "no_text" and "borrosa" in spoken["last"], (j["hint"], spoken)

# 6b) con EasyOCR como motor principal: lee el texto de la hoja
smart_ocr.SMART_PRIMARY = "easyocr"
if smart_ocr.easyocr_available():
    r = smart_ocr.read(scene(size=48))
    assert r["variant"].startswith("easy") and r["text"], r
    assert sum(k in r["text"].lower() for k in ["tome", "tableta", "horas", "alimentos"]) >= 2, r["text"]
smart_ocr.SMART_PRIMARY = "tesseract"

# 7) cada foto recibida se guarda junto con su resultado
import tempfile, json as _json, app as _app
from pathlib import Path as _P
with tempfile.TemporaryDirectory() as d:
    _app.SAVE_PHOTOS_DIR = d
    post(scene())
    fotos = sorted(_P(d).glob("foto_*.jpg"))
    assert len(fotos) == 1, fotos
    meta = _json.loads(fotos[0].with_suffix(".json").read_text(encoding="utf-8"))
    assert meta["hint"] in ("ok", "low_conf") and "tableta" in meta["text"].lower(), meta
    assert fotos[0].stat().st_size > 1000

print("LECTURA INTELIGENTE Y AVISOS: TODAS LAS PRUEBAS OK")
