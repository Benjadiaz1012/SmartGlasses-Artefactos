"""Botones y LED de los lentes.

Un solo boton (GPIO17):
  1 pulsacion          -> fotografiar y responder con el modo actual
  2 pulsaciones rapidas -> hacer una pregunta por voz (microfono)
  3 pulsaciones rapidas -> repetir el ultimo audio
  4 pulsaciones rapidas -> activar/desactivar lectura automatica
  mantener 1.2 s        -> cambiar de modo (leer, billetes, describir)
LED (GPIO22): parpadea mientras se procesa.
"""

import threading
import time

BTN_READ_PIN = 17
LED_PIN = 22
HOLD_SECONDS = 1.2
AUTO_INTERVAL = 3.0  # segundos entre lecturas automaticas
CLICK_WINDOW = 0.35  # tiempo para detectar la segunda pulsacion

MODE_NAMES = {
    "leer": "leer texto",
    "billetes": "billetes",
    "describir": "describir",
}


class Controller:
    """Logica de los botones, separada del hardware para poder probarla."""

    def __init__(self, process, speak, play,
                 modes=("leer", "billetes", "describir"), ask=None):
        self.process = process      # process(mode) -> bytes de audio | None
        self.ask = ask              # ask() -> bytes de audio | None (pregunta por voz)
        self.speak = speak          # speak(texto)
        self.play = play            # play(bytes)
        self.modes = list(modes)
        self.index = 0
        self.last_audio = None
        self.led = None
        self.auto = False
        self.on_change = None  # callback(dict) para avisar al servidor
        self.local_change_at = 0.0  # ultimo cambio hecho con el boton
        self._lock = threading.Lock()

    @property
    def mode(self):
        return self.modes[self.index]

    def _busy_led(self, on):
        if self.led is None:
            return
        if on:
            self.led.blink(on_time=0.2, off_time=0.2)
        else:
            self.led.off()

    def _notify(self, changes):
        if self.on_change:
            try:
                self.on_change(changes)
            except Exception as error:  # noqa: BLE001
                print(f"[AVISO] No se pudo avisar al servidor: {error}")

    def on_read(self, auto=False):
        if not self._lock.acquire(blocking=False):
            return  # ya hay una lectura en curso
        try:
            if not auto:
                self._busy_led(True)
            audio = (
                self.process(self.mode, auto=True)
                if auto
                else self.process(self.mode)
            )
            if audio:
                self.last_audio = audio
        except Exception as error:  # noqa: BLE001 - nunca tumbar el servicio
            print(f"[ERROR] {error}")
            if not auto:
                try:
                    self.speak("Ocurrió un error. Intenta de nuevo.")
                except Exception:  # noqa: BLE001
                    pass
        finally:
            if not auto:
                self._busy_led(False)
            self._lock.release()

    def on_ask(self):
        if self.ask is None:
            return
        if not self._lock.acquire(blocking=False):
            return
        try:
            self._busy_led(True)
            audio = self.ask()
            if audio:
                self.last_audio = audio
        except Exception as error:  # noqa: BLE001
            print(f"[ERROR] {error}")
            try:
                self.speak("No pude hacer la pregunta. Intenta de nuevo.")
            except Exception:  # noqa: BLE001
                pass
        finally:
            self._busy_led(False)
            self._lock.release()

    def set_auto(self, enabled, announce=True):
        enabled = bool(enabled)
        if enabled == self.auto:
            return
        self.auto = enabled
        if announce:
            self.speak(
                "Lectura automática activada"
                if enabled
                else "Lectura automática desactivada"
            )

    def on_toggle_auto(self):
        if not self._lock.acquire(blocking=False):
            return
        try:
            self.set_auto(not self.auto)
            self._notify({"auto": self.auto})
        except Exception as error:  # noqa: BLE001
            print(f"[ERROR] {error}")
        finally:
            self._lock.release()

    def on_repeat(self):
        if not self._lock.acquire(blocking=False):
            return
        try:
            if self.last_audio:
                self.play(self.last_audio)
            else:
                self.speak("Todavía no hay nada para repetir.")
        except Exception as error:  # noqa: BLE001
            print(f"[ERROR] {error}")
        finally:
            self._lock.release()

    def on_next_mode(self):
        if not self._lock.acquire(blocking=False):
            return
        try:
            self.index = (self.index + 1) % len(self.modes)
            self.local_change_at = time.monotonic()
            # Primero se avisa al servidor: si no, la sincronizacion del panel
            # lee el modo viejo y lo devuelve, y se oye "modo billetes, modo texto"
            self._notify({"mode": self.mode})
            self.speak(f"Modo {MODE_NAMES.get(self.mode, self.mode)}")
        except Exception as error:  # noqa: BLE001
            print(f"[ERROR] {error}")
        finally:
            self._lock.release()


def attach_hardware(controller, hold_seconds=HOLD_SECONDS, click_window=CLICK_WINDOW):
    """Conecta Controller con el boton y el LED reales (o simulados)."""
    from gpiozero import LED, Button

    button = Button(BTN_READ_PIN, hold_time=hold_seconds, bounce_time=0.05)
    controller.led = LED(LED_PIN)

    state = {"held": False, "clicks": 0, "timer": None}
    guard = threading.Lock()

    def dispatch():
        with guard:
            clicks = state["clicks"]
            state["clicks"] = 0
            state["timer"] = None
        if clicks == 1:
            controller.on_read()
        elif clicks == 2:
            controller.on_ask()
        elif clicks == 3:
            controller.on_repeat()
        elif clicks >= 4:
            controller.on_toggle_auto()

    def held():
        with guard:
            state["held"] = True
            state["clicks"] = 0
            if state["timer"]:
                state["timer"].cancel()
                state["timer"] = None
        threading.Thread(target=controller.on_next_mode, daemon=True).start()

    def released():
        with guard:
            if state["held"]:
                state["held"] = False
                return
            state["clicks"] += 1
            if state["timer"]:
                state["timer"].cancel()
            state["timer"] = threading.Timer(click_window, dispatch)
            state["timer"].daemon = True
            state["timer"].start()

    button.when_held = held
    button.when_released = released

    return button, controller.led


class RemoteSync:
    """Consulta el servidor cada pocos segundos y aplica lo que pida el panel."""

    def __init__(self, controller, fetch, push, set_volume, interval=3.0):
        self.controller = controller
        self.fetch = fetch
        self.push = push
        self.set_volume = set_volume
        self.interval = interval
        self.volume = None
        self._warned = False
        controller.on_change = push

    def step(self):
        try:
            cfg = self.fetch()
        except Exception as error:  # noqa: BLE001 - la red puede caerse
            if not self._warned:
                print(f"[AVISO] Sin conexion con el servidor: {error}")
                self._warned = True
            return
        self._warned = False
        ctl = self.controller

        mode = cfg.get("mode")
        recently_local = (
            time.monotonic() - getattr(ctl, "local_change_at", 0.0) < 10.0
        )
        if mode in ctl.modes and mode != ctl.mode and not recently_local:
            ctl.index = ctl.modes.index(mode)
            ctl.speak(f"Modo {MODE_NAMES.get(mode, mode)}")

        ctl.set_auto(cfg.get("auto", False))

        volume = cfg.get("volume")
        if volume is not None and volume != self.volume:
            self.volume = volume
            try:
                self.set_volume(volume)
            except Exception as error:  # noqa: BLE001
                print(f"[AVISO] No se pudo ajustar el volumen: {error}")

        if cfg.get("capture_now"):
            threading.Thread(target=ctl.on_read, daemon=True).start()

    def loop(self):
        while True:
            self.step()
            time.sleep(self.interval)


def auto_loop(controller, interval):
    """Lee automaticamente cada 'interval' segundos si esta activado."""
    while True:
        time.sleep(interval)
        if controller.auto and controller.mode == "leer":
            controller.on_read(auto=True)


def run(controller, remote=None, auto_interval=AUTO_INTERVAL):
    """Bucle principal para el servicio de systemd."""
    from signal import pause

    # Hay que conservar la referencia: gpiozero cierra el boton y el LED
    # cuando el recolector de basura los descarta
    controller.hardware = attach_hardware(controller)
    if remote:
        threading.Thread(target=remote.loop, daemon=True).start()
    threading.Thread(
        target=auto_loop, args=(controller, auto_interval), daemon=True
    ).start()
    controller.speak("Lentes listos")
    print("[LISTO] 1 pulsacion: foto. 2: preguntar. 3: repetir. 4: automatico. Mantener: modo.")
    pause()
