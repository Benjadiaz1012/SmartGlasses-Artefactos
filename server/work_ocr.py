"""Cliente único del proxy y selección entre GLM y el OCR local."""

import base64
import logging
import os
from concurrent.futures import Future, TimeoutError
from io import BytesIO
from pathlib import Path
from threading import BoundedSemaphore, Thread
from time import monotonic

import requests
from PIL import Image, ImageOps

import smart_ocr
from ocr import extract_text

log = logging.getLogger(__name__)
slots = BoundedSemaphore(2)
MAX_TIMEOUT = 8.0


def mode():
    configured = os.getenv("WORK_OCR_MODE")
    if configured is None:
        legacy = os.getenv("OCR_PROXY_ENABLED") == "1" or (
            os.getenv("WORK_OCR_URL") and os.getenv("WORK_OCR_MODEL")
        )
        return "parallel" if legacy else "off"
    configured = configured.strip().lower()
    if configured not in {"off", "parallel", "primary"}:
        raise ValueError("WORK_OCR_MODE debe ser off, parallel o primary")
    return configured


def enabled():
    return mode() != "off"


def model_name(engine):
    if engine == "glm":
        return os.getenv("WORK_OCR_GLM_MODEL", "glm-ocr").strip()
    if engine == "deepseek":
        return os.getenv("WORK_OCR_DEEPSEEK_MODEL", "deepseek-ocr-2").strip()
    if engine == "configured":
        return os.getenv("WORK_OCR_MODEL", "glm-ocr").strip()
    raise ValueError(f"Motor del laboratorio desconocido: {engine}")


def _request(image, model, deadline):
    url = os.getenv("WORK_OCR_URL", "").strip().rstrip("/")
    if not url or not model:
        return ""
    if not url.endswith("/chat/completions"):
        if not url.endswith("/v1"):
            url += "/v1"
        url += "/chat/completions"

    key = os.getenv("WORK_OCR_KEY", "").strip()
    if not key:
        key_file = (
            os.getenv("WORK_OCR_KEY_FILE") or os.getenv("OCR_PROXY_KEY_FILE") or ""
        ).strip()
        if key_file:
            key = Path(key_file).expanduser().read_text(encoding="utf-8").strip()
    if not key:
        return ""

    with BytesIO() as jpeg:
        ImageOps.exif_transpose(image).convert("RGB").save(jpeg, "JPEG", quality=95)
        encoded = base64.b64encode(jpeg.getvalue()).decode("ascii")

    photo = {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{encoded}"}}
    if "glm" in model.lower():
        content = [photo, {"type": "text", "text": "Text Recognition:"}]
    elif "deepseek" in model.lower():
        content = [{"type": "text", "text": "<image>\nFree OCR."}, photo]
    else:
        content = [{"type": "text", "text": "Transcribe solo el texto visible de la imagen."}, photo]

    remaining = deadline - monotonic()
    if remaining <= 0:
        return ""
    with requests.Session() as session:
        session.trust_env = False
        response = session.post(
            url,
            headers={"Authorization": f"Bearer {key}"},
            json={
                "model": model,
                "messages": [{"role": "user", "content": content}],
                "temperature": 0,
                "max_tokens": 1024,
            },
            timeout=remaining,
            allow_redirects=False,
        )
        if response.status_code != 200:
            log.info("OCR del laboratorio: HTTP %s", response.status_code)
            return ""
        choice = response.json()["choices"][0]
    text = choice["message"]["content"]
    if choice.get("finish_reason", "stop") == "stop" and isinstance(text, str):
        return text.strip()
    return ""


def _start(image, model):
    timeout = min(MAX_TIMEOUT, float(os.getenv("WORK_OCR_TIMEOUT", "8")))
    deadline = monotonic() + timeout
    result = Future()
    if timeout <= 0 or not slots.acquire(blocking=False):
        result.set_result("")
        return result, deadline

    def run():
        try:
            text = _request(image, model, deadline)
            result.set_result(text if monotonic() <= deadline else "")
        except (OSError, ValueError, LookupError, TypeError, requests.RequestException) as error:
            log.info("OCR del laboratorio: %s", type(error).__name__)
            result.set_result("")
        finally:
            slots.release()

    try:
        image = image.copy()
        Thread(target=run, daemon=True, name="work-ocr").start()
    except (OSError, ValueError, RuntimeError):
        slots.release()
        result.set_result("")
    return result, deadline


def _wait(pending):
    result, deadline = pending
    try:
        return result.result(timeout=max(0, deadline - monotonic()))
    except TimeoutError:
        log.info("OCR del laboratorio: plazo agotado")
        return ""


def read(image: Image.Image, engine=None):
    """Lee un motor del laboratorio; con motor explícito permite evaluarlo."""
    if engine is None and not enabled():
        return ""
    return _wait(_start(image, model_name(engine or "configured")))


def read_local(image: Image.Image):
    if os.getenv("OCR_PIPELINE", "smart").strip().lower() == "simple":
        return extract_text(image)
    return smart_ocr.read(image)


def recognize(image: Image.Image, *, selected_mode=None):
    selected_mode = mode() if selected_mode is None else selected_mode
    if selected_mode == "off":
        return read_local(image)
    if selected_mode not in {"parallel", "primary"}:
        raise ValueError("Modo de OCR del laboratorio inválido")

    model = model_name("glm")
    pending = _start(image, model)
    local = None
    if selected_mode == "parallel":
        try:
            local = read_local(image)
        except Exception:
            remote = _wait(pending)
            if _usable(remote):
                return _remote_result(remote, model)
            raise
    remote = _wait(pending)
    if _usable(remote) and (
        local is None
        or smart_ocr.plausible_words(remote) > smart_ocr.plausible_words(local["text"])
    ):
        return _remote_result(remote, model)
    return local if local is not None else read_local(image)


def _usable(text):
    return bool(smart_ocr.plausible_words(text) or text.strip().isdigit())


def _remote_result(text, model):
    return {"text": text, "conf": 0.0, "words": len(text.split()), "ocr_source": model}
