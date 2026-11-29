"""Prueba panel, config y modos con VLM, sin piper ni Ollama reales."""
import base64, io, os, sys, types, wave
from unittest.mock import patch

import requests

os.environ["API_TOKEN"] = "token-de-prueba"
# Voz simulada: no hace falta piper ni el modelo .onnx
def _wav():
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(b"\0\0" * 1600)
    return b.getvalue()
fake_tts = types.ModuleType("tts")
fake_tts.generate_audio = lambda text: _wav()
fake_tts.audio_to_base64 = lambda a: base64.b64encode(a).decode()
sys.modules["tts"] = fake_tts

# Ollama simulado en el límite HTTP, sin abrir sockets.
seen = {}
OLLAMA_URL = "http://ollama-prueba"

def fake_post(url, *, json, timeout):
    if url != OLLAMA_URL + "/api/chat":
        raise requests.ConnectionError("Ollama no disponible")
    message = json["messages"][0]
    seen.update(
        model=json["model"],
        has_image=bool(message.get("images")),
        prompt=message["content"],
        think=json.get("think"),
        keep=json.get("keep_alive"),
        tokens=json["options"]["num_predict"],
        context=json["options"].get("num_ctx"),
    )
    response = requests.Response()
    response.status_code = 200
    response._content = b'{"message":{"content":"**Un billete de cinco dolares.**"}}'
    return response

from fastapi.testclient import TestClient
from PIL import Image
H = {"X-Token": "token-de-prueba"}

def photo():
    b = io.BytesIO(); Image.new("RGB", (300, 200), "white").save(b, "JPEG"); return b.getvalue()

# 1) sin VLM configurado -> no disponible
import vlm; vlm.VLM_URL = ""
import app as appmod
c = TestClient(appmod.app)
r = c.post("/process", headers=H, files={"file": ("a.jpg", photo(), "image/jpeg")}, data={"mode": "billetes"}).json()
assert r["hint"] == "not_available", r
# 2) con VLM simulado
vlm.VLM_URL = OLLAMA_URL
vlm.VLM_MODEL = "gemma-prueba"
vlm.VLM_NUM_CTX = "2048"
http = patch("vlm.requests.post", side_effect=fake_post)
http.start()
r = c.post("/process", headers=H, files={"file": ("a.jpg", photo(), "image/jpeg")}, data={"mode": "billetes"}).json()
assert r["hint"] == "ok" and r["text"] == "Un billete de cinco dolares." and r["audio"], r
assert seen["model"] == "gemma-prueba" and seen["has_image"] and "billetes" in seen["prompt"]
assert seen["think"] is False and seen["keep"] and seen["tokens"] == vlm.VLM_MAX_TOKENS and seen["context"] == 2048, seen
# 3) VLM caido -> error hablado, no 500
vlm.VLM_URL = "http://127.0.0.1:1"
r = c.post("/process", headers=H, files={"file": ("a.jpg", photo(), "image/jpeg")}, data={"mode": "describir"})
assert r.status_code == 200 and r.json()["hint"] == "vlm_error", r.text
# 4) panel publico, sin secretos
p = c.get("/panel"); assert p.status_code == 200 and "token-de-prueba" not in p.text and "Lentes inteligentes" in p.text
# 5) config exige token
assert c.get("/config").status_code == 401 and c.get("/state").status_code == 401
assert c.post("/config", json={"mode": "leer"}).status_code == 401
# 6) cambios validos e invalidos
assert c.post("/config", headers=H, json={"mode": "billetes", "auto": True, "volume": 40}).json() == {"mode": "billetes", "auto": True, "volume": 40}
assert c.post("/config", headers=H, json={"mode": "volar"}).status_code == 400
assert c.post("/config", headers=H, json={"volume": 500}).status_code == 400
assert c.post("/config", headers=H, json={"volume": "x"}).status_code == 400
# 7) 'leer ahora' se consume una sola vez
assert c.get("/state", headers=H).json()["glasses_online"] is False
c.post("/config", headers=H, json={"capture_now": True})
assert c.get("/state", headers=H).json()["capture_pending"] is True
a = c.get("/config", headers=H).json(); b = c.get("/config", headers=H).json()
assert a["capture_now"] is True and b["capture_now"] is False and a["mode"] == "billetes"
# 8) la ultima lectura y el estado de los lentes llegan al panel
s = c.get("/state", headers=H).json()
assert s["glasses_online"] is True and s["last"]["hint"] == "vlm_error", s
# 9) ultima foto para el panel: exige token y sirve un JPEG
assert c.get("/last-image").status_code == 401
img = c.get("/last-image", headers=H)
assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg"
assert Image.open(io.BytesIO(img.content)).size == (300, 200)
big = io.BytesIO(); Image.new("RGB", (3000, 2000), "gray").save(big, "JPEG")
c.post("/process", headers=H, files={"file": ("b.jpg", big.getvalue(), "image/jpeg")}, data={"mode": "leer"})
assert max(Image.open(io.BytesIO(c.get("/last-image", headers=H).content)).size) <= 1024
# 10) limpieza de razonamiento interno del modelo
assert vlm.clean_answer("<|channel>thought\nrazonando<channel|>Un billete de cinco.") == "Un billete de cinco."
assert vlm.clean_answer("<think>x</think> Hola") == "Hola"
assert vlm.clean_answer("  Solo respuesta  ") == "Solo respuesta"
# precarga del modelo: no manda imagen y responde
vlm.VLM_URL = OLLAMA_URL
assert vlm.warmup() is True
assert seen["has_image"] is False and seen["context"] == 2048
http.stop()
print("SERVIDOR: TODAS LAS PRUEBAS OK")
