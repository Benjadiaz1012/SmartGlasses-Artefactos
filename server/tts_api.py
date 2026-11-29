"""Voz clara para las frases fijas de los lentes ("Modo billetes", etc.).

Se conecta con dos lineas al final de app.py:
    import tts_api
    app.include_router(tts_api.router)
"""

import logging

from fastapi import APIRouter, Depends, Form, HTTPException

import config  # noqa: F401
from auth import verify_token
from tts import audio_to_base64, generate_audio

logger = logging.getLogger("uvicorn.error")

router = APIRouter()


@router.post("/tts", dependencies=[Depends(verify_token)])
def say(text: str = Form(...)):

    text = text.strip()

    if not text or len(text) > 300:
        raise HTTPException(status_code=400, detail="Texto no valido")

    try:
        audio = audio_to_base64(generate_audio(text))
    except Exception:
        logger.exception("Error durante la generacion de audio")
        raise HTTPException(
            status_code=500, detail="Error durante la generacion de audio"
        )

    return {"ok": True, "audio": audio, "audio_format": "wav"}
