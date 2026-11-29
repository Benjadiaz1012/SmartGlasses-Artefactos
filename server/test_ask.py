"""Prueba de /ask con voz a texto y modelo simulados."""
import os, io, sys, types, base64
os.environ["API_TOKEN"] = "t"
fake_tts = types.ModuleType("tts")
fake_tts.generate_audio = lambda text: b"RIFFfake"
fake_tts.audio_to_base64 = lambda a: base64.b64encode(a).decode()
sys.modules["tts"] = fake_tts
from fastapi.testclient import TestClient
from PIL import Image
import app as appmod
from state import state
import stt, vlm, ask_api

calls = {}
stt.transcribe = lambda data: "cuanto dinero hay"
vlm.available = lambda: True
def fake_ask(q, image=None, context=""):
    calls.update(q=q, image=image is not None, context=context)
    return "Hay un billete de 5 dolares."
ask_api.answer_question = fake_ask

c = TestClient(appmod.app)
h = {"X-Token": "t"}

# Sin lectura previa
r = c.post("/ask", headers=h, files={"audio": ("a.wav", b"xx", "audio/wav")})
assert r.status_code == 200 and r.json()["hint"] == "ok", r.text
assert calls["image"] is False

# Con una lectura previa
buf = io.BytesIO(); Image.new("RGB", (50, 50)).save(buf, "JPEG")
state.record("leer", "Hola mundo", 0.9, "ok", buf.getvalue())
r = c.post("/ask", headers=h, files={"audio": ("a.wav", b"xx", "audio/wav")})
j = r.json()
assert j["question"] == "cuanto dinero hay" and j["audio"]
assert calls["image"] is True and calls["context"] == "Hola mundo", calls

# Una pregunta no borra el contexto de la lectura
r = c.post("/ask", headers=h, data={"question": "y que mas"})
assert calls["context"] == "Hola mundo" and calls["q"] == "y que mas"

# Audio sin voz
stt.transcribe = lambda data: ""
r = c.post("/ask", headers=h, files={"audio": ("a.wav", b"xx", "audio/wav")})
assert r.json()["hint"] == "no_speech"

# Sin token
assert c.post("/ask", data={"question": "x"}).status_code in (401, 403)
print("PREGUNTAS /ask: TODAS LAS PRUEBAS OK")
