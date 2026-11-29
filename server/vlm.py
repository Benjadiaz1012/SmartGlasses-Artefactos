"""Modelo de vision y lenguaje (billetes y descripcion).

Habla con un servidor compatible con la API de Ollama (por ejemplo Gemma 4).
Configurar en .env:
    VLM_URL=http://localhost:11434
    VLM_MODEL=gemma4:e4b      (confirma el nombre exacto con `ollama list`)
Si VLM_URL esta vacio, los modos billetes/describir avisan que no estan disponibles.
"""
import base64
import io
import os
import re

import requests
from PIL import Image

VLM_URL = os.getenv("VLM_URL", "").strip().rstrip("/")
VLM_MODEL = os.getenv("VLM_MODEL", "gemma4:e4b").strip()
VLM_TIMEOUT = float(os.getenv("VLM_TIMEOUT", "90"))
VLM_MAX_SIDE = 1024

PROMPTS = {
    "billetes": (
        "Eres un asistente para una persona con baja vision. En la imagen puede "
        "haber billetes o monedas. Di la denominacion de cada uno y el total, "
        "en español, con frases cortas. Si no estas seguro de alguno, dilo con "
        "claridad en lugar de adivinar. Si no ves billetes ni monedas, dilo."
    ),
    "describir": (
        "Eres un asistente para una persona con baja vision. Describe en español, "
        "en dos o tres frases cortas, lo mas importante que se ve. Si hay texto "
        "grande, mencionalo."
    ),
}


def clean_answer(text: str) -> str:
    """Quita bloques de razonamiento interno si el modelo los incluye."""

    text = re.sub(r"<\|channel>thought.*?<channel\|>", "", text, flags=re.S)
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)

    return text.strip()


def available() -> bool:
    return bool(VLM_URL)


def ask(image: Image.Image, mode: str) -> str:
    """Devuelve la respuesta del modelo para el modo indicado."""
    image = image.convert("RGB")
    image.thumbnail((VLM_MAX_SIDE, VLM_MAX_SIDE))
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=88)

    response = requests.post(
        VLM_URL + "/api/chat",
        json={
            "model": VLM_MODEL,
            "stream": False,
            "messages": [{
                "role": "user",
                "content": PROMPTS[mode],
                "images": [base64.b64encode(buffer.getvalue()).decode()],
            }],
        },
        timeout=VLM_TIMEOUT,
    )
    response.raise_for_status()
    text = clean_answer(response.json()["message"]["content"])
    if not text:
        raise ValueError("Respuesta vacia del modelo")
    return text
