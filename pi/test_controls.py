"""Pruebas de botones/LED con pines simulados (sin Raspberry Pi)."""
import io, sys, time, wave, types, subprocess
from unittest import mock

from gpiozero import Device
from gpiozero.pins.mock import MockFactory

Device.pin_factory = MockFactory()

import glasses
from controls import Controller, attach_hardware, BTN_READ_PIN, BTN_MODE_PIN, LED_PIN

def wav(seconds=1.0, rate=16000):
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(b"\x01\x00" * int(rate * seconds))
    return b.getvalue()

def dur(data):
    with wave.open(io.BytesIO(data)) as w:
        return w.getnframes() / w.getframerate()

def press(pin, secs):
    p = PINS[pin]
    p.drive_low(); time.sleep(secs); p.drive_high(); time.sleep(0.8)

calls = {"process": [], "speak": [], "play": []}
def process(mode):
    calls["process"].append(mode); time.sleep(0.3); return b"AUDIO-" + mode.encode()

ctrl = Controller(process, calls["speak"].append, calls["play"].append)
read_btn, mode_btn, led = attach_hardware(ctrl, hold_seconds=0.4)
PINS = {BTN_READ_PIN: read_btn.pin, BTN_MODE_PIN: mode_btn.pin}

# 1) boton 1 -> procesa en modo leer y LED parpadea mientras tanto
press(BTN_READ_PIN, 0.1)
assert calls["process"] == ["leer"], calls
# el LED debe estar apagado al terminar
time.sleep(0.5)
assert not ctrl.led.is_lit
# 2) pulsacion corta boton 2 -> repite ultimo audio
press(BTN_MODE_PIN, 0.1)
assert calls["play"] == [b"AUDIO-leer"], calls
# 3) pulsacion larga boton 2 -> cambia modo y NO repite
press(BTN_MODE_PIN, 0.7)
assert ctrl.mode == "billetes" and calls["speak"][-1] == "Modo billetes", calls
assert len(calls["play"]) == 1
# 4) boton 1 con nuevo modo
press(BTN_READ_PIN, 0.1)
assert calls["process"][-1] == "billetes"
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
print("TODAS LAS PRUEBAS OK")
