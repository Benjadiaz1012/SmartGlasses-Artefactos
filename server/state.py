"""Estado compartido entre los lentes y el panel web (en memoria)."""
import threading
import time

MODES = ("leer", "billetes", "describir")


class State:
    def __init__(self):
        self._lock = threading.Lock()
        self.config = {"mode": "leer", "auto": False, "volume": 70}
        self._capture_requested = False
        self.last = None
        self.last_image = None  # solo en memoria, nunca se guarda en disco
        self.glasses_seen = 0.0

    def get_config(self):
        with self._lock:
            return dict(self.config)

    def update_config(self, changes: dict):
        with self._lock:
            if "mode" in changes:
                if changes["mode"] not in MODES:
                    raise ValueError("Modo no reconocido")
                self.config["mode"] = changes["mode"]
            if "auto" in changes:
                self.config["auto"] = bool(changes["auto"])
            if "volume" in changes:
                volume = int(changes["volume"])
                if not 0 <= volume <= 100:
                    raise ValueError("El volumen debe estar entre 0 y 100")
                self.config["volume"] = volume
            if changes.get("capture_now"):
                self._capture_requested = True
            return dict(self.config)

    def poll_for_glasses(self):
        """Lo consulta la Pi: devuelve la config y consume 'leer ahora'."""
        with self._lock:
            self.glasses_seen = time.time()
            data = dict(self.config)
            data["capture_now"] = self._capture_requested
            self._capture_requested = False
            return data

    def record(self, mode, text, conf, hint, image_jpeg=None):
        with self._lock:
            self.last_image = image_jpeg
            self.last = {
                "mode": mode, "text": text, "conf": conf,
                "hint": hint, "time": time.time(),
            }

    def get_image(self):
        with self._lock:
            return self.last_image

    def snapshot(self):
        with self._lock:
            return {
                "config": dict(self.config),
                "capture_pending": self._capture_requested,
                "last": dict(self.last) if self.last else None,
                "glasses_online": (time.time() - self.glasses_seen) < 15
                if self.glasses_seen else False,
            }


state = State()
