# El .env se carga al importar config: debe ser lo PRIMERO, para que los
# ajustes de ocr, smart_ocr, speech y vlm (EASY_*, GUIDE_*, VLM_*) lo vean.
import config  # noqa: F401


from fastapi import (
    FastAPI,
    UploadFile,
    File,
    Form,
    HTTPException,
    Depends
)

from PIL import Image, UnidentifiedImageError
from io import BytesIO

import pytesseract
import json
import logging
import os
import time
from pathlib import Path

from ocr import extract_text
import smart_ocr
from speech import clean_for_speech, enough_text, guidance
from tts import generate_audio, audio_to_base64
from auth import verify_token
from panel import router as panel_router
from state import state
import vlm
import work_ocr

from config import (
    MIN_CONF,
    MAX_IMAGE_SIZE,
    MAX_IMAGE_PIXELS
)


app = FastAPI(
    title="Smart Glasses API",
    description="Servidor para lentes inteligentes con IA",
    version="0.5.0"
)

logger = logging.getLogger("uvicorn.error")

# "smart" (preparacion de imagen y varias lecturas) o "simple" (una lectura)
OCR_PIPELINE = os.getenv("OCR_PIPELINE", "smart").strip().lower()

# Carpeta donde se guarda cada foto recibida (y su resultado) para poder
# revisarla y armar el banco de pruebas. Vacio = no guardar.
SAVE_PHOTOS_DIR = os.getenv("SAVE_PHOTOS_DIR", "fotos_recibidas").strip()


def _save_photo(contents: bytes, stamp: str):
    """Guarda la foto original recibida. Devuelve su ruta o None."""

    if not SAVE_PHOTOS_DIR:
        return None

    try:
        folder = Path(SAVE_PHOTOS_DIR).expanduser()

        if not folder.is_absolute():
            folder = Path(__file__).resolve().parent / folder

        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"foto_{stamp}.jpg"
        path.write_bytes(contents)

        return path

    except OSError:
        logger.exception("No se pudo guardar la foto recibida")
        return None


def _save_result(photo, payload: dict):
    """Guarda junto a la foto lo que se leyo y por que (para ajustar)."""

    if photo is None:
        return

    try:
        photo.with_suffix(".json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8"
        )
    except (OSError, TypeError):
        logger.exception("No se pudo guardar el resultado")

app.include_router(panel_router)


@app.on_event("startup")
def _warm_up_vlm():
    """Precarga Gemma en segundo plano para que la primera foto de billetes
    o descripcion no espere a que cargue el modelo."""

    if vlm.available():
        import threading

        threading.Thread(target=vlm.warmup, daemon=True).start()


def _thumbnail(image: Image.Image) -> bytes:
    """Miniatura JPEG de la ultima foto para el panel (solo en memoria)."""

    thumb = image.convert("RGB")
    thumb.thumbnail((1024, 1024))
    buffer = BytesIO()
    thumb.save(buffer, format="JPEG", quality=80)

    return buffer.getvalue()


@app.get("/")
def root():
    return {
        "message": "Smart Glasses API funcionando"
    }


@app.get("/health")
def health():
    return {
        "ok": True,
        "service": "Smart Glasses API",
        "ocr_engine": "tesseract",
        "tts_engine": "piper"
    }


@app.post(
    "/process",
    dependencies=[Depends(verify_token)]
)
def process_image(
    file: UploadFile = File(...),
    mode: str = Form("leer")
):

    # 1. Recibir imagen
    contents = file.file.read(MAX_IMAGE_SIZE + 1)

    if len(contents) > MAX_IMAGE_SIZE:
        raise HTTPException(
            status_code=413,
            detail="La imagen supera los 10 MB"
        )

    # 2. Validar imagen
    try:
        image = Image.open(BytesIO(contents))

        if image.width * image.height > MAX_IMAGE_PIXELS:
            raise HTTPException(
                status_code=413,
                detail="La resolucion de la imagen es demasiado grande"
            )

        image.load()

    except (
        UnidentifiedImageError,
        OSError,
        Image.DecompressionBombError
    ):
        raise HTTPException(
            status_code=400,
            detail="El archivo enviado no es una imagen valida"
        )

    photo = _save_photo(contents, time.strftime("%Y%m%d_%H%M%S"))

    # 3. Validar modo
    if mode not in ("leer", "billetes", "describir"):
        raise HTTPException(
            status_code=400,
            detail="Modo no reconocido"
        )

    # 4. Procesar imagen
    info = {}

    if mode == "leer":

        try:

            if OCR_PIPELINE == "simple":
                result = extract_text(image)

            else:
                result = smart_ocr.read(image)

                info = {
                    "variant": result["variant"],
                    "score": result["score"],
                    "tried": result["tried"],
                    "seconds": result["seconds"],
                    "analysis": result["analysis"],
                }

                logger.info("OCR inteligente: %s", info)

                # Segunda opinion del laboratorio solo si la lectura local es debil
                if work_ocr.enabled() and result["score"] < smart_ocr.GOOD_SCORE:
                    remote = work_ocr.read(image)

                    if remote and (
                        smart_ocr.plausible_words(remote)
                        > smart_ocr.plausible_words(result["text"])
                    ):
                        result = dict(result, text=remote, conf=0.85,
                                      words=len(remote.split()))
                        info["variant"] = "laboratorio"

        except pytesseract.TesseractNotFoundError:
            raise HTTPException(
                status_code=500,
                detail="Tesseract no esta instalado"
            )

        except Exception:
            logger.exception("Error durante el OCR")
            raise HTTPException(
                status_code=500,
                detail="Error durante el reconocimiento OCR"
            )

        text = result["text"]
        conf = result["conf"]
        words = result["words"]

        analysis = info.get("analysis") or {
            "brightness": 255,
            "sharpness_center": 1e9,
            "text_height": None,
        }

        spoken = clean_for_speech(text)

        if not enough_text(spoken, conf):
            spoken = ""
            text = ""
            words = 0

        if not spoken:

            hint = "no_text"
            speech = guidance(analysis, has_text=False)

        elif conf < MIN_CONF:

            hint = "low_conf"
            speech = guidance(analysis, has_text=True) + " " + spoken

        else:

            hint = "ok"
            speech = spoken

    elif not vlm.available():

        text = ""
        conf = 0
        words = 0
        hint = "not_available"

        speech = (
            f"El modo {mode} todavía no está disponible."
        )

    else:

        try:

            text = vlm.ask(image, mode)
            conf = 0
            words = len(text.split())
            hint = "ok"
            speech = text

        except Exception:

            logger.exception("Error en el modelo de vision")

            text = ""
            conf = 0
            words = 0
            hint = "vlm_error"
            speech = (
                "No pude analizar la imagen. "
                "Intenta de nuevo."
            )

    _save_result(photo, {
        "mode": mode,
        "hint": hint,
        "text": text,
        "spoken": speech,
        "conf": conf,
        "info": info,
    })

    state.record(mode, text, conf, hint, _thumbnail(image))

    # 5. Generar audio
    try:

        audio_bytes = generate_audio(speech)
        audio_base64 = audio_to_base64(audio_bytes)

    except Exception:

        logger.exception("Error durante la generacion de audio")

        raise HTTPException(
            status_code=500,
            detail="Error durante la generacion de audio"
        )

    # 6. Devolver resultado
    return {
        "ok": True,
        "mode": mode,
        "filename": file.filename,
        "format": image.format,
        "width": image.width,
        "height": image.height,
        "text": text,
        "conf": conf,
        "words": words,
        "hint": hint,
        "audio": audio_base64,
        "audio_format": "wav",
        "info": info
    }
