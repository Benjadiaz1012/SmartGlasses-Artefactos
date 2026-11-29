"""Botones y LED de los lentes.

Un solo boton (GPIO17):
  1 pulsacion          -> leer con el modo actual
  2 pulsaciones rapidas -> repetir el ultimo audio
  mantener 1.2 s        -> cambiar de modo
LED (GPIO22): parpadea mientras se procesa.
"""

import threading

BTN_READ_PIN = 17
LED_PIN = 22
HOLD_SECONDS = 1.2
CLICK_WINDOW = 0.35  # tiempo para detectar la segunda pulsacion

MODE_NAMES = {
    "leer": "leer texto",
    "billetes": "billetes",
    "describir": "describir",
}


class Controller:
    """Logica de los botones, separada del hardware para poder probarla."""

    def __init__(self, process, speak, play, modes=("leer", "billetes", "describir")):
        self.process = process      # process(mode) -> bytes de audio | None
        self.speak = speak          # speak(texto)
        self.play = play            # play(bytes)
        self.modes = list(modes)
        self.index = 0
        self.last_audio = None
        self.led = None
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

    def on_read(self):
        if not self._lock.acquire(blocking=False):
            return  # ya hay una lectura en curso
        try:
            self._busy_led(True)
            audio = self.process(self.mode)
            if audio:
                self.last_audio = audio
        except Exception as error:  # noqa: BLE001 - nunca tumbar el servicio
            print(f"[ERROR] {error}")
            try:
                self.speak("Ocurrió un error. Intenta de nuevo.")
            except Exception:  # noqa: BLE001
                pass
        finally:
            self._busy_led(False)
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
            controller.on_repeat()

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


def run(controller):
    """Bucle principal para el servicio de systemd."""
    from signal import pause

    attach_hardware(controller)
    controller.speak("Lentes listos")
    print("[LISTO] 1 pulsacion: leer. 2: repetir. Mantener: cambiar de modo.")
    pause()
