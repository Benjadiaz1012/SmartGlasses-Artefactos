"""Modelo de vision y lenguaje (billetes y descripcion).

Habla con un servidor compatible con la API de Ollama (por ejemplo Gemma 4).
Configurar en .env:
    VLM_URL=http://localhost:11434
    VLM_MODEL=gemma4:e2b      (confirma el nombre exacto con `ollama list`)
Si VLM_URL esta vacio, los modos billetes/describir avisan que no estan disponibles.
"""
import base64
import io
import os
import re
import time

import requests
from PIL import Image

VLM_URL = os.getenv("VLM_URL", "").strip().rstrip("/")
VLM_MODEL = os.getenv("VLM_MODEL", "gemma4:e4b").strip()
VLM_TIMEOUT = float(os.getenv("VLM_TIMEOUT", "180"))

# Cuanto tiempo se queda el modelo cargado en memoria tras responder
VLM_KEEP_ALIVE = os.getenv("VLM_KEEP_ALIVE", "30m")

# Limite de tokens generados (las respuestas para la persona son cortas)
VLM_MAX_TOKENS = int(os.getenv("VLM_MAX_TOKENS", "200"))
VLM_MAX_SIDE = int(os.getenv("VLM_MAX_SIDE", "1024"))
VLM_NUM_CTX = os.getenv("VLM_NUM_CTX", "").strip()

PROMPTS = {
    "billetes": (
        "Eres un asistente para una persona con baja vision. En la imagen puede "
        "haber billetes o monedas. Di la denominacion de cada uno y el total, "
        "en español, con frases cortas y sin introduccion. Responde solo con "
        "texto plano: sin asteriscos, sin listas, sin negritas. Ejemplo: "
        "'Un billete de 5 dolares. Total: 5 dolares.' Si no estas seguro de "
        "alguno, dilo con claridad en lugar de adivinar. Para saber la "
        "denominacion lee el numero grande impreso en las esquinas del billete, "
        "con cuidado: no confundas 10 con 1 ni 20 con 2. Si no ves billetes "
        "ni monedas, dilo."
    ),
    "describir": (
        "Eres un asistente para una persona con baja vision. Describe en español, "
        "en dos o tres frases cortas, lo mas importante que se ve. Menciona el texto solo si es lo principal de la imagen. Responde solo con texto plano, sin asteriscos, "
        "sin listas y sin introduccion."
    ),
}


def clean_answer(text: str) -> str:
    """Quita bloques de razonamiento interno si el modelo los incluye."""

    text = re.sub(r"<\|channel>thought.*?<channel\|>", "", text, flags=re.S)
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)

    return strip_markdown(text)


def strip_markdown(text: str) -> str:
    """Quita asteriscos, almohadillas y vinetas: se lee en voz alta y se
    muestra en el panel, donde no se renderiza markdown."""

    text = re.sub(r"[*_`]{1,3}", "", text)
    text = re.sub(r"(?m)^\s*#{1,6}\s*", "", text)
    text = re.sub(r"(?m)^\s*[-•]\s+", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{2,}", "\n", text)

    return text.strip()


def available() -> bool:
    return bool(VLM_URL)


def _chat(messages: list[dict], max_tokens: int) -> requests.Response:
    options = {"num_predict": max_tokens}
    if VLM_NUM_CTX:
        options["num_ctx"] = int(VLM_NUM_CTX)

    payload = {
        "model": VLM_MODEL,
        "stream": False,
        "think": False,
        "keep_alive": VLM_KEEP_ALIVE,
        "options": options,
        "messages": messages,
    }
    url = VLM_URL + "/api/chat"
    started = time.monotonic()
    try:
        response = requests.post(url, json=payload, timeout=VLM_TIMEOUT)
        # Algunas versiones rechazan el campo think.
        if response.status_code == 400 and "think" in response.text.lower():
            del payload["think"]
            response = requests.post(url, json=payload, timeout=VLM_TIMEOUT)
    except requests.Timeout as exc:
        raise requests.Timeout(
            f"Ollama ({VLM_MODEL}) agotó la espera de {VLM_TIMEOUT:g} s"
        ) from exc

    if not response.ok:
        elapsed = time.monotonic() - started
        raise requests.HTTPError(
            f"Ollama ({VLM_MODEL}) devolvió HTTP {response.status_code} "
            f"en {elapsed:.1f} s: {response.text[:1000]!r}",
            response=response,
        )
    return response


def ask(image: Image.Image, mode: str) -> str:
    """Devuelve la respuesta del modelo para el modo indicado."""
    image = image.convert("RGB")
    image.thumbnail((VLM_MAX_SIDE, VLM_MAX_SIDE))
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=88)

    response = _chat(
        [{
            "role": "user",
            "content": PROMPTS[mode],
            "images": [base64.b64encode(buffer.getvalue()).decode()],
        }],
        VLM_MAX_TOKENS,
    )
    text = clean_answer(response.json()["message"]["content"])
    if not text:
        raise ValueError("Respuesta vacia del modelo")
    return text


def warmup() -> bool:
    """Carga el modelo en memoria (sin imagen) para que la primera lectura
    real no tarde minutos. Devuelve True si respondio."""

    if not available():
        return False

    try:
        _chat([{"role": "user", "content": "Hola"}], 1)
        return True

    except requests.RequestException:
        return False
