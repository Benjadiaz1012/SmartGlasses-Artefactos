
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
import logging

from ocr import extract_text
from tts import generate_audio, audio_to_base64
from auth import verify_token
from panel import router as panel_router
from state import state
import vlm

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

app.include_router(panel_router)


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

    # 3. Validar modo
    if mode not in ("leer", "billetes", "describir"):
        raise HTTPException(
            status_code=400,
            detail="Modo no reconocido"
        )

    # 4. Procesar imagen
    if mode == "leer":

        try:
            result = extract_text(image)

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

        if not text:

            hint = "no_text"
            speech = (
                "No encontré texto en la imagen. "
                "Intenta apuntar nuevamente."
            )

        elif conf < MIN_CONF:

            hint = "low_conf"
            speech = (
                "La lectura puede ser incorrecta. "
                + text
            )

        else:

            hint = "ok"
            speech = text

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
        "audio_format": "wav"
    }
