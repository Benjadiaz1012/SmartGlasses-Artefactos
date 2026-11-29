
import os
import sys
import base64
import argparse
import subprocess
import tempfile
import time
import binascii
import io
import threading
import wave
import difflib
import shutil

from pathlib import Path

import requests
import numpy as np

from PIL import Image, ImageOps
from dotenv import load_dotenv


# ==============================
# CONFIGURACION
# ==============================

BASE_DIR = Path(__file__).resolve().parent

load_dotenv(BASE_DIR / ".env")

SERVER_URL = os.getenv(
    "GLASSES_SERVER", ""
).rstrip("/")

API_TOKEN = os.getenv("GLASSES_TOKEN", "")

TIMEOUT = float(
    os.getenv("GLASSES_TIMEOUT", "60")
)

BLUR_MIN = float(
    os.getenv("BLUR_MIN", "20")
)

# Giro horario de la imagen en grados: "0", "90", "180" o "270"
# (180 lo hace la camara; 90 y 270 se hacen con Pillow)
CAPTURE_ROTATION = os.getenv("CAPTURE_ROTATION", "0")

# Enfoque: "auto" o "manual". En manual, LENS_POSITION son dioptrias
# (1 / distancia en metros): 25 cm = 4.0, 30 cm = 3.3, 20 cm = 5.0
FOCUS_MODE = os.getenv("FOCUS_MODE", "auto")
LENS_POSITION = os.getenv("LENS_POSITION", "4.0")

# Si se define, cada foto original se guarda aqui (para el banco de pruebas)
PHOTO_DIR = os.getenv("PHOTO_DIR", "").strip()

# Exposicion fija contra el desenfoque por movimiento: SHUTTER_US es el
# tiempo de exposicion en microsegundos (8000 = 1/125 s) y GAIN la ganancia
# que compensa la luz. Vacio = exposicion automatica (por defecto).
SHUTTER_US = os.getenv("SHUTTER_US", "").strip()
GAIN = os.getenv("GAIN", "").strip()

# Alternativa a la exposicion fija: exposicion automatica que prefiere
# tiempos cortos ("sport") y compensacion de brillo EV (por ejemplo "1").
# Con "sport" la camara sube la ganancia en vez de alargar la exposicion.
EXPOSURE_MODE = os.getenv("EXPOSURE_MODE", "").strip()
EV = os.getenv("EV", "").strip()

# Tiempo (ms) que la camara espera antes de disparar
CAPTURE_TIMEOUT_MS = os.getenv("CAPTURE_TIMEOUT_MS", "2500")

CAPTURE_WIDTH = os.getenv("CAPTURE_WIDTH", "2304")
CAPTURE_HEIGHT = os.getenv("CAPTURE_HEIGHT", "1296")

# Silencio al inicio del audio: el sink Bluetooth tarda en despertar
# y se come el comienzo de la frase.
AUDIO_LEAD_SECONDS = float(
    os.getenv("AUDIO_LEAD_SECONDS", "0.5")
)

# Aviso hablado "Procesando" tras capturar (0 para desactivarlo)
PROCESSING_CUE = os.getenv("PROCESSING_CUE", "1") == "1"


# ==============================
# REPRODUCCION DE AUDIO
# ==============================

def pad_wav_start(audio: bytes, seconds: float) -> bytes:
    """Antepone silencio a un WAV conservando sus parametros."""

    if seconds <= 0:
        return audio

    try:

        with wave.open(io.BytesIO(audio), "rb") as source:
            params = source.getparams()
            frames = source.readframes(source.getnframes())

        silence = b"\x00" * (
            int(params.framerate * seconds)
            * params.nchannels
            * params.sampwidth
        )

        out = io.BytesIO()

        with wave.open(out, "wb") as target:
            target.setparams(params)
            target.writeframes(silence + frames)

        return out.getvalue()

    except (wave.Error, EOFError):

        return audio


def play_audio(audio: bytes):

    audio = pad_wav_start(audio, AUDIO_LEAD_SECONDS)

    with tempfile.TemporaryDirectory() as folder:

        audio_path = Path(folder) / "audio.wav"

        audio_path.write_bytes(audio)

        subprocess.run(
            ["paplay", str(audio_path)],
            check=True,
            timeout=180
        )


VOICE_CACHE = BASE_DIR / "voz_cache"

# Frases fijas de los lentes: se piden una vez al servidor (voz clara de
# Piper) y se guardan, para oir siempre la misma voz y sin esperar
FIXED_PHRASES = [
    "Lentes listos",
    "Modo leer texto",
    "Modo billetes",
    "Modo describir",
    "Te escucho",
    "Procesando",
    "Lectura automática activada",
    "Lectura automática desactivada",
    "Todavía no hay nada para repetir.",
    "Ocurrió un error. Intenta de nuevo.",
    "No pude hacer la pregunta. Intenta de nuevo.",
]


def _clear_voice(text: str) -> bytes:
    """Audio de la voz clara (Piper del servidor), con cache en disco."""

    import hashlib

    VOICE_CACHE.mkdir(exist_ok=True)

    cached = VOICE_CACHE / (hashlib.sha1(text.encode()).hexdigest() + ".wav")

    if cached.exists():
        return cached.read_bytes()

    response = requests.post(
        SERVER_URL + "/tts",
        data={"text": text},
        headers={"X-Token": API_TOKEN},
        timeout=15,
    )

    response.raise_for_status()

    audio = base64.b64decode(response.json()["audio"], validate=True)

    cached.write_bytes(audio)

    return audio


def prefetch_phrases():
    """Descarga las frases fijas si falta alguna (no es grave si falla)."""

    for phrase in FIXED_PHRASES:
        try:
            _clear_voice(phrase)
        except Exception as error:
            print(f"[AVISO] Sin voz clara para '{phrase}': {error}")
            return False

    return True


def _espeak(text: str):

    with tempfile.TemporaryDirectory() as folder:

        audio_path = Path(folder) / "local.wav"

        subprocess.run(
            [
                "espeak-ng",
                "-v", "es",
                "-s", "145",
                "-w", str(audio_path),
                text
            ],
            check=True,
            timeout=30
        )

        play_audio(audio_path.read_bytes())


def speak_local(text: str):
    """Dice una frase con la voz clara; si el servidor no responde y la frase
    no esta guardada, usa espeak como respaldo."""

    try:
        audio = _clear_voice(text)
    except Exception:
        _espeak(text)
        return

    play_audio(audio)


# ==============================
# CAPTURA DE FOTOGRAFIAS
# ==============================

def rotate_file(image_path: Path, degrees_clockwise: int):
    """Gira un JPEG 90 o 270 grados en sentido horario."""

    with Image.open(image_path) as image:

        rotated = image.rotate(
            -degrees_clockwise,
            expand=True
        )

        rotated.save(image_path, quality=95)


def capture(image_path: Path):

    print("[CAMARA] Capturando imagen...")

    base = [
        "rpicam-still",
        "-n",
        "-t", CAPTURE_TIMEOUT_MS,
        "--width", CAPTURE_WIDTH,
        "--height", CAPTURE_HEIGHT,
        "-o", str(image_path)
    ]

    if CAPTURE_ROTATION == "180":
        base += ["--rotation", "180"]

    if EXPOSURE_MODE and not SHUTTER_US:
        base += ["--exposure", EXPOSURE_MODE]

    if EV:
        base += ["--ev", EV]

    if SHUTTER_US:
        base += ["--shutter", SHUTTER_US]

        if GAIN:
            base += ["--gain", GAIN]

    if FOCUS_MODE == "manual":

        autofocus = [
            "--autofocus-mode", "manual",
            "--lens-position", LENS_POSITION
        ]

    else:

        autofocus = [
            "--autofocus-mode", "auto",
            "--autofocus-on-capture"
        ]

    try:

        subprocess.run(
            base + autofocus,
            check=True,
            timeout=30
        )

    except subprocess.CalledProcessError:

        # Camara sin autoenfoque o version sin esas opciones
        print("[CAMARA] Sin autoenfoque, reintentando.")

        subprocess.run(
            base,
            check=True,
            timeout=30
        )

    if CAPTURE_ROTATION in ("90", "270"):
        rotate_file(image_path, int(CAPTURE_ROTATION))

    print("[CAMARA] Imagen capturada.")


# ==============================
# EVALUACION DE NITIDEZ
# ==============================

def calculate_sharpness(image_path: Path):

    with Image.open(image_path) as image:

        gray = ImageOps.grayscale(image)

        pixels = np.asarray(
            gray,
            dtype=np.float32
        )

    laplacian = (
        -4 * pixels[1:-1, 1:-1]
        + pixels[:-2, 1:-1]
        + pixels[2:, 1:-1]
        + pixels[1:-1, :-2]
        + pixels[1:-1, 2:]
    )

    return float(np.var(laplacian))


# ==============================
# COMUNICACION CON EL SERVIDOR
# ==============================

def ask_server(image_path: Path, mode: str):

    print("[RED] Enviando imagen al servidor...")

    with image_path.open("rb") as image:

        response = requests.post(
            SERVER_URL + "/process",
            files={
                "file": (
                    "captura.jpg",
                    image,
                    "image/jpeg"
                )
            },
            data={"mode": mode},
            headers={"X-Token": API_TOKEN},
            timeout=TIMEOUT
        )

    response.raise_for_status()

    result = response.json()

    print("[RED] Respuesta recibida.")

    return result


# ==============================
# PREGUNTAS POR VOZ
# ==============================

# Microfono I2S (ver "arecord -l") y segundos que se graba cada pregunta
MIC_DEVICE = os.getenv("MIC_DEVICE", "plughw:0,0")
ASK_SECONDS = float(os.getenv("ASK_SECONDS", "5"))


def record_question(seconds: float = ASK_SECONDS) -> bytes:
    """Graba `seconds` del microfono y devuelve un WAV."""

    result = subprocess.run(
        [
            "arecord",
            "-D", MIC_DEVICE,
            "-c", "1",
            "-r", "48000",
            "-f", "S32_LE",
            "-t", "wav",
            "-d", str(int(round(seconds))),
            "-q",
            "-",
        ],
        check=True,
        capture_output=True,
        timeout=seconds + 10,
    )

    return result.stdout


def ask_by_voice(seconds: float = ASK_SECONDS):
    """Graba una pregunta, la manda al servidor (que la responde sobre la
    ultima foto o lectura) y reproduce la respuesta."""

    try:
        speak_local("Te escucho")
    except (subprocess.SubprocessError, OSError):
        pass

    print(f"[MIC] Grabando {seconds:.0f} s...")

    wav = record_question(seconds)

    print("[RED] Enviando pregunta al servidor...")

    response = requests.post(
        SERVER_URL + "/ask",
        files={"audio": ("pregunta.wav", wav, "audio/wav")},
        headers={"X-Token": API_TOKEN},
        timeout=TIMEOUT,
    )

    response.raise_for_status()

    result = response.json()

    print(f"Pregunta: {result['question']}")
    print(f"Respuesta: {result['text']}")

    play_audio(base64.b64decode(result["audio"], validate=True))

    return result


# ==============================
# PROCESAMIENTO PRINCIPAL
# ==============================

_last_text = ""


def is_repeat(text: str, threshold: float = 0.85) -> bool:
    """True si el texto es casi igual al ultimo leido (modo automatico)."""

    if not _last_text or not text:
        return False

    return difflib.SequenceMatcher(
        None, _last_text, text
    ).ratio() >= threshold


def fetch_config():
    """Pregunta al servidor la configuracion (modo, auto, volumen)."""

    response = requests.get(
        SERVER_URL + "/config",
        headers={"X-Token": API_TOKEN},
        timeout=5
    )

    response.raise_for_status()

    return response.json()


def push_config(changes: dict):
    """Informa al servidor de un cambio hecho con el boton."""

    requests.post(
        SERVER_URL + "/config",
        json=changes,
        headers={"X-Token": API_TOKEN},
        timeout=5
    ).raise_for_status()


def set_volume(percent: int):

    subprocess.run(
        [
            "pactl", "set-sink-volume",
            "@DEFAULT_SINK@", f"{int(percent)}%"
        ],
        check=True,
        timeout=10
    )


def _cue():

    try:
        speak_local("Procesando")
    except (subprocess.SubprocessError, OSError):
        pass


def process_once(mode="leer", ignore_blur=False, auto=False):
    """Devuelve los bytes del audio reproducido (o None si no se reprodujo).

    En modo automatico (auto=True) todo es silencioso salvo la lectura:
    no avisa de borrosidad, errores ni falta de texto, y no repite
    un texto igual al anterior.
    """

    global _last_text

    start = time.monotonic()

    with tempfile.TemporaryDirectory() as folder:

        image_path = Path(folder) / "captura.jpg"

        # 1. Capturar fotografia
        capture(image_path)

        # Guardar la foto original si se pidio (incluso si sale borrosa)
        if PHOTO_DIR:

            folder_out = Path(PHOTO_DIR).expanduser()
            folder_out.mkdir(parents=True, exist_ok=True)

            shutil.copy(
                image_path,
                folder_out / time.strftime("foto_%Y%m%d_%H%M%S.jpg")
            )

        # 2. Evaluar nitidez
        sharpness = calculate_sharpness(image_path)

        print(f"[CAMARA] Nitidez: {sharpness:.2f}")

        if sharpness < BLUR_MIN and not ignore_blur:

            print("[AVISO] Imagen posiblemente borrosa.")

            if auto:
                return None

            speak_local(
                "La imagen está borrosa. "
                "Intenta apuntar nuevamente."
            )

            return None

        # 3. Avisar y enviar al servidor
        if PROCESSING_CUE and not auto:

            threading.Thread(
                target=_cue,
                daemon=True
            ).start()

        try:

            result = ask_server(image_path, mode)

        except requests.RequestException as error:

            print(f"[ERROR] Servidor: {error}")

            if auto:
                return None

            speak_local(
                "No pude obtener una respuesta del servidor."
            )

            return None

        # 4. Mostrar resultado
        print("\n--- RESULTADO ---")
        print(f"Modo: {result['mode']}")
        print(f"Texto: {result['text']}")

        if result["mode"] == "leer":
            print(f"Confianza: {result['conf'] * 100:.2f}%")

        print(f"Estado: {result['hint']}")

        if auto:

            # En automatico solo se lee texto bueno y nuevo
            if (
                result["hint"] != "ok"
                or is_repeat(result["text"])
            ):
                print("[AUTO] Sin texto nuevo que leer.")
                return None

        if result["hint"] == "ok" and result["text"]:
            _last_text = result["text"]

        # 5. Decodificar audio
        audio = base64.b64decode(
            result["audio"],
            validate=True
        )

        elapsed = time.monotonic() - start

        print(f"Tiempo hasta reproducción: {elapsed:.2f} s")

        # 6. Reproducir en audifonos
        print("[AUDIO] Reproduciendo respuesta...")

        play_audio(audio)

        print("[AUDIO] Reproduccion finalizada.")

        return audio


# ==============================
# PUNTO DE ENTRADA
# ==============================

def main():

    parser = argparse.ArgumentParser(
        description="Smart Glasses"
    )

    parser.add_argument(
        "--once",
        choices=["leer", "billetes", "describir"],
        default="leer"
    )

    parser.add_argument(
        "--ask",
        action="store_true",
        help="Hacer una pregunta por voz sobre la ultima foto"
    )

    parser.add_argument(
        "--ignore-blur",
        action="store_true"
    )

    parser.add_argument(
        "--run",
        action="store_true",
        help="Modo continuo con botones y LED"
    )

    args = parser.parse_args()

    if not SERVER_URL or not API_TOKEN:

        print("[ERROR] Configura el archivo .env")

        return 1

    print("============================")
    print("     SMART GLASSES AI")
    print("============================")

    print(f"Servidor: {SERVER_URL}")
    print(f"Modo: {args.once}")

    try:

        if args.run:

            from controls import Controller, RemoteSync, run

            prefetch_phrases()

            controller = Controller(
                process=lambda mode, auto=False: process_once(
                    mode,
                    args.ignore_blur,
                    auto
                ),
                speak=speak_local,
                play=play_audio,
                ask=lambda: base64.b64decode(ask_by_voice()["audio"])
            )

            run(
                controller,
                RemoteSync(
                    controller,
                    fetch=fetch_config,
                    push=push_config,
                    set_volume=set_volume
                )
            )

            return 0

        if args.ask:
            ask_by_voice()
            return 0

        process_once(
            args.once,
            args.ignore_blur
        )

    except (
        subprocess.SubprocessError,
        OSError,
        ValueError,
        KeyError,
        binascii.Error
    ) as error:

        print(f"[ERROR] {error}")

        return 1

    return 0


if __name__ == "__main__":

    sys.exit(main())
