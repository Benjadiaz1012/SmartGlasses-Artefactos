"""Prueba de /tts con voz simulada."""
import os, sys, types, base64
os.environ["API_TOKEN"] = "t"
fake = types.ModuleType("tts")
fake.generate_audio = lambda text: b"RIFF" + text.encode()
fake.audio_to_base64 = lambda a: base64.b64encode(a).decode()
sys.modules["tts"] = fake
from fastapi.testclient import TestClient
import app as appmod

c = TestClient(appmod.app)
h = {"X-Token": "t"}
r = c.post("/tts", headers=h, data={"text": "Modo billetes"})
assert r.status_code == 200 and base64.b64decode(r.json()["audio"]) == b"RIFFModo billetes"
assert c.post("/tts", headers=h, data={"text": " "}).status_code == 400
assert c.post("/tts", data={"text": "hola"}).status_code in (401, 403)
print("VOZ CLARA /tts: TODAS LAS PRUEBAS OK")
