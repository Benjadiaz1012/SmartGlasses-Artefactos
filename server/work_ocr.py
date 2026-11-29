"""Segunda opinión de OCR mediante el servicio del laboratorio."""

import base64
import io
import os

import requests
from PIL import Image


def enabled() -> bool:
    return bool(os.getenv("WORK_OCR_URL", "").strip()
                and os.getenv("WORK_OCR_MODEL", "").strip())


def read(image: Image.Image) -> str:
    if not enabled():
        return ""

    url = os.environ["WORK_OCR_URL"].strip().rstrip("/")
    if not url.endswith("/v1"):
        url += "/v1"
    key = os.getenv("WORK_OCR_KEY", "").strip()
    headers = {"Authorization": f"Bearer {key}"} if key else {}

    photo = image.convert("RGB")
    photo.thumbnail((1600, 1600))
    buffer = io.BytesIO()
    photo.save(buffer, format="JPEG", quality=90)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    payload = {
        "model": os.environ["WORK_OCR_MODEL"].strip(),
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": "Transcribe solo el texto visible de la imagen. "
                 "Conserva el orden de lectura. Si no hay texto legible, responde vacío."},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{encoded}"}},
            ],
        }],
    }
    try:
        response = requests.post(
            f"{url}/chat/completions",
            headers=headers,
            json=payload,
            timeout=float(os.getenv("WORK_OCR_TIMEOUT", "8")),
        )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError):
        return ""
    return content.strip() if isinstance(content, str) else ""
