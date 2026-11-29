"""Pruebas de botones/LED con pines simulados (sin Raspberry Pi)."""
import io, sys, time, wave, types, subprocess
from unittest import mock

from gpiozero import Device
from gpiozero.pins.mock import MockFactory

Device.pin_factory = MockFactory()

import glasses
_capture_real = glasses.capture
from controls import Controller, attach_hardware, BTN_READ_PIN

def wav(seconds=1.0, rate=16000):
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(b"\x01\x00" * int(rate * seconds))
    return b.getvalue()

def dur(data):
    with wave.open(io.BytesIO(data)) as w:
        return w.getnframes() / w.getframerate()

def press(pin, secs, settle=0.8):
    p = PINS[pin]
    p.drive_low(); time.sleep(secs); p.drive_high(); time.sleep(settle)

calls = {"process": [], "speak": [], "play": []}
def process(mode):
    calls["process"].append(mode); time.sleep(0.3); return b"AUDIO-" + mode.encode()

asked = []
ctrl = Controller(process, calls["speak"].append, calls["play"].append,
                  ask=lambda: asked.append(1) or b"RESP")
button, led = attach_hardware(ctrl, hold_seconds=0.4, click_window=0.3)
PINS = {BTN_READ_PIN: button.pin}

# 1) una pulsacion -> lee en modo "leer"; LED apagado al terminar
press(BTN_READ_PIN, 0.1)
time.sleep(0.8)
assert calls["process"] == ["leer"], calls
assert not ctrl.led.is_lit
# 2) doble pulsacion -> pregunta por voz y NO lee otra vez
press(BTN_READ_PIN, 0.08, settle=0.05)
press(BTN_READ_PIN, 0.08)
time.sleep(0.6)
assert asked == [1] and calls["process"] == ["leer"], (asked, calls)
# 2b) triple pulsacion -> repite el ultimo audio (la respuesta de la pregunta)
press(BTN_READ_PIN, 0.06, settle=0.05)
press(BTN_READ_PIN, 0.06, settle=0.05)
press(BTN_READ_PIN, 0.06)
time.sleep(0.6)
assert calls["play"] == [b"RESP"], calls
assert asked == [1] and calls["process"] == ["leer"], (asked, calls)
# 3) mantener -> cambia de modo y no lee ni repite
press(BTN_READ_PIN, 0.8)
assert ctrl.mode == "billetes" and calls["speak"][-1] == "Modo billetes", calls
assert len(calls["play"]) == 1 and len(calls["process"]) == 1 and asked == [1], calls
# 4) una pulsacion con el nuevo modo
press(BTN_READ_PIN, 0.1)
time.sleep(0.8)
assert calls["process"][-1] == "billetes", calls
# 5) repetir sin audio previo
c2 = Controller(process, calls["speak"].append, calls["play"].append)
c2.on_repeat()
assert calls["speak"][-1].startswith("Todavía no hay")
# 6) doble pulsacion durante procesamiento: solo una captura
calls["process"].clear()
import threading
ts = [threading.Thread(target=ctrl.on_read) for _ in range(3)]
[t.start() for t in ts]; [t.join() for t in ts]
assert len(calls["process"]) == 1, calls
# 7) error en process no tumba el servicio y avisa
def boom(mode): raise RuntimeError("x")
c3 = Controller(boom, calls["speak"].append, calls["play"].append); c3.on_read()
assert "error" in calls["speak"][-1].lower()
assert c3._lock.acquire(blocking=False)  # lock liberado

# 8) silencio inicial del WAV
padded = glasses.pad_wav_start(wav(1.0), 0.5)
assert abs(dur(padded) - 1.5) < 0.01
assert glasses.pad_wav_start(b"no-es-wav", 0.5) == b"no-es-wav"

# 9) captura: reintenta sin autoenfoque si la primera falla
seen = []
def fake_run(cmd, **kw):
    seen.append(cmd)
    if "--autofocus-mode" in cmd:
        raise subprocess.CalledProcessError(1, cmd)
glasses.subprocess.run = fake_run
glasses.capture(glasses.Path("/tmp/x.jpg"))
assert len(seen) == 2 and "--autofocus-mode" not in seen[1]

# 10) cuatro pulsaciones rapidas -> activa/desactiva lectura automatica y avisa al servidor
changes = []
ctrl.on_change = changes.append
press(BTN_READ_PIN, 0.06, settle=0.05)
press(BTN_READ_PIN, 0.06, settle=0.05)
press(BTN_READ_PIN, 0.06, settle=0.05)
press(BTN_READ_PIN, 0.06)
time.sleep(0.6)
assert ctrl.auto is True and changes == [{"auto": True}], (ctrl.auto, changes)
assert calls["speak"][-1] == "Lectura automática activada", calls["speak"][-3:]

# 11) lectura automatica: llama con auto=True, sin LED ni mensajes de error
seen_auto = []
def proc_auto(mode, auto=False):
    seen_auto.append(auto)
    if len(seen_auto) == 2:
        raise RuntimeError("fallo")
    return b"A"
ca = Controller(proc_auto, calls["speak"].append, calls["play"].append)
n_speak = len(calls["speak"])
ca.on_read(auto=True); ca.on_read(auto=True)
assert seen_auto == [True, True] and len(calls["speak"]) == n_speak  # el error es silencioso
assert ca.last_audio == b"A"

# 12) sincronizacion con el panel
from controls import RemoteSync
cfgs = [{"mode": "describir", "auto": True, "volume": 40, "capture_now": True}]
vols, spoken, reads = [], [], []
cs = Controller(lambda mode, auto=False: reads.append(mode) or b"x", spoken.append, lambda a: None)
rs = RemoteSync(cs, fetch=lambda: cfgs[0], push=lambda c: None, set_volume=vols.append)
rs.step(); time.sleep(0.3)
assert cs.mode == "describir" and cs.auto is True and vols == [40] and reads == ["describir"], (cs.mode, cs.auto, vols, reads)
assert "Modo describir" in spoken and "Lectura automática activada" in spoken
rs.step(); time.sleep(0.2)
assert vols == [40]                      # no repite el mismo volumen
cfgs[0] = {"mode": "describir", "auto": False, "volume": 40}
rs.step(); assert cs.auto is False
def caido(): raise OSError("sin red")
RemoteSync(cs, fetch=caido, push=lambda c: None, set_volume=vols.append).step()   # no revienta

# 13) process_once en automatico: silencioso y sin repetir
import base64 as b64
spoken_local, played = [], []
glasses.capture = lambda p: None
glasses.calculate_sharpness = lambda p: 100.0
glasses.speak_local = spoken_local.append
glasses.play_audio = played.append
audio_b64 = b64.b64encode(wav(0.2)).decode()
resp = {"mode": "leer", "text": "Tome una tableta cada ocho horas", "conf": 0.9, "hint": "ok", "audio": audio_b64}
glasses.ask_server = lambda p, m: dict(resp)
glasses._last_text = ""
assert glasses.process_once("leer", auto=True) is not None and len(played) == 1
assert glasses.process_once("leer", auto=True) is None and len(played) == 1   # mismo texto
resp["text"] = "Tome una tableta cada ocho horas."                              # casi igual
assert glasses.process_once("leer", auto=True) is None
resp["text"] = "Horario de atencion de lunes a viernes"
assert glasses.process_once("leer", auto=True) is not None and len(played) == 2  # texto nuevo
resp["hint"] = "no_text"; resp["text"] = ""
assert glasses.process_once("leer", auto=True) is None and len(played) == 2
import requests
def caido_srv(p, m): raise requests.ConnectionError("x")
glasses.ask_server = caido_srv
assert glasses.process_once("leer", auto=True) is None and spoken_local == []   # silencioso
glasses.calculate_sharpness = lambda p: 1.0
assert glasses.process_once("leer", auto=True) is None and spoken_local == []   # borroso: silencioso
assert glasses.process_once("leer", auto=False) is None and spoken_local        # manual si avisa

# 14) giro y enfoque manual en la captura
glasses.capture = _capture_real
seen2 = []
glasses.subprocess.run = lambda cmd, **kw: seen2.append(cmd)
glasses.CAPTURE_ROTATION = "180"; glasses.FOCUS_MODE = "manual"; glasses.LENS_POSITION = "4.0"
glasses.capture(glasses.Path("/tmp/y.jpg"))
cmd = seen2[0]
assert cmd[cmd.index("--rotation") + 1] == "180"
assert cmd[cmd.index("--autofocus-mode") + 1] == "manual" and cmd[cmd.index("--lens-position") + 1] == "4.0"
assert "--autofocus-on-capture" not in cmd
glasses.CAPTURE_ROTATION = "0"; glasses.FOCUS_MODE = "auto"; seen2.clear()
glasses.capture(glasses.Path("/tmp/y.jpg"))
assert "--rotation" not in seen2[0] and "--autofocus-on-capture" in seen2[0]
# 14b) exposicion fija opcional contra el desenfoque por movimiento
seen2.clear()
glasses.SHUTTER_US = "8000"; glasses.GAIN = "8"; glasses.CAPTURE_TIMEOUT_MS = "1000"
glasses.capture(glasses.Path("/tmp/y.jpg"))
cmd = seen2[0]
assert cmd[cmd.index("--shutter") + 1] == "8000" and cmd[cmd.index("--gain") + 1] == "8"
assert cmd[cmd.index("-t") + 1] == "1000"
glasses.SHUTTER_US = ""; glasses.GAIN = ""; glasses.CAPTURE_TIMEOUT_MS = "2500"; seen2.clear()
glasses.capture(glasses.Path("/tmp/y.jpg"))
assert "--shutter" not in seen2[0] and "--gain" not in seen2[0]
# 14c) exposicion automatica de tiempos cortos y brillo
seen2.clear()
glasses.EXPOSURE_MODE = "sport"; glasses.EV = "1"
glasses.capture(glasses.Path("/tmp/y.jpg"))
cmd = seen2[0]
assert cmd[cmd.index("--exposure") + 1] == "sport" and cmd[cmd.index("--ev") + 1] == "1"
assert "--shutter" not in cmd
glasses.EXPOSURE_MODE = ""; glasses.EV = ""
# 15) giro de 90 grados horario con Pillow
from PIL import Image as _I
im = _I.new("RGB", (200, 100), "white"); im.paste((255, 0, 0), (0, 0, 30, 30))
im.save("/tmp/rot.jpg", quality=100)
glasses.rotate_file(glasses.Path("/tmp/rot.jpg"), 90)
r = _I.open("/tmp/rot.jpg"); assert r.size == (100, 200), r.size
px = r.getpixel((85, 15)); assert px[0] > 200 and px[1] < 80, px   # esquina roja: arriba-izq pasa a arriba-der
glasses.rotate_file(glasses.Path("/tmp/rot.jpg"), 270)
assert _I.open("/tmp/rot.jpg").size == (200, 100)
# 16) PHOTO_DIR guarda la foto original, incluso si sale borrosa
import tempfile
d = tempfile.mkdtemp()
def fake_capture(p):
    p.write_bytes(b"JPEGDATA")
glasses.capture = fake_capture
glasses.calculate_sharpness = lambda p: 1.0   # borrosa
glasses.PHOTO_DIR = d
glasses.process_once("leer")
saved = list(glasses.Path(d).glob("foto_*.jpg"))
assert len(saved) == 1 and saved[0].read_bytes() == b"JPEGDATA", saved
glasses.PHOTO_DIR = ""
print("TODAS LAS PRUEBAS OK")

# Pregunta por voz con el boton
asked = []
cq = Controller(lambda mode, auto=False: b"x", lambda t: None, lambda a: None,
                ask=lambda: asked.append(1) or b"resp")
cq.on_ask()
assert asked == [1] and cq.last_audio == b"resp"
cn = Controller(lambda mode, auto=False: b"x", lambda t: None, lambda a: None)
cn.on_ask()  # sin micrófono configurado: no falla
print("PREGUNTA CON BOTON: OK")

# El cambio de modo con el boton no se deshace por la sincronizacion del panel
from controls import RemoteSync
modes_spoken = []
cm = Controller(lambda mode, auto=False: b"x", modes_spoken.append, lambda a: None)
pushed = []
rsm = RemoteSync(cm, fetch=lambda: {"mode": "leer"}, push=pushed.append, set_volume=lambda v: None)
cm.on_next_mode()
rsm.step()  # el servidor todavia dice "leer": no debe revertir
assert cm.mode == "billetes" and modes_spoken == ["Modo billetes"], (cm.mode, modes_spoken)
assert pushed == [{"mode": "billetes"}], pushed
print("MODO NO SE REVIERTE: OK")
