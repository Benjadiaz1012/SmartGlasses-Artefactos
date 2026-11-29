"""Preguntas habladas (o escritas) sobre lo ultimo que vieron los lentes.

Modulo independiente: se conecta a la aplicacion con dos lineas al final de
app.py:
    import ask_api
    app.include_router(ask_api.router)
"""

import base64
import io
import logging

import requests
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from PIL import Image

import config  # noqa: F401  (carga .env)
import stt
import vlm
from auth import verify_token
from state import state
from tts import audio_to_base64, generate_audio

logger = logging.getLogger("uvicorn.error")

router = APIRouter()

MAX_AUDIO = 10 * 1024 * 1024

ASK_SYSTEM = (
    "Eres el asistente de unos lentes para una persona con baja vision. "
    "La imagen puede salir inclinada, borrosa o con reflejos: mirala con "
    "cuidado antes de responder. Responde en español, en una o dos frases "
    "cortas, en texto plano, sin asteriscos ni listas. Si te preguntan si "
    "hay algo y lo ves, di que si y donde esta. Solo di que algo no se ve "
    "cuando de verdad no aparece en la imagen."
)


def answer_question(question: str, image=None, context: str = "") -> str:
    """Responde con el modelo de vision sobre la ultima imagen/lectura."""

    content = ASK_SYSTEM + "\n\n"

    if context:
        content += "Texto leido hace un momento: " + context + "\n\n"

    content += "Pregunta: " + question

    message = {"role": "user", "content": content}

    if image is not None:
        image = image.convert("RGB")
        image.thumbnail((vlm.VLM_MAX_SIDE, vlm.VLM_MAX_SIDE))
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=88)
        message["images"] = [base64.b64encode(buffer.getvalue()).decode()]

    payload = {
        "model": vlm.VLM_MODEL,
        "stream": False,
        "think": False,
        "keep_alive": vlm.VLM_KEEP_ALIVE,
        "options": {"num_predict": vlm.VLM_MAX_TOKENS},
        "messages": [message],
    }

    url = vlm.VLM_URL + "/api/chat"
    response = requests.post(url, json=payload, timeout=vlm.VLM_TIMEOUT)

    if response.status_code == 400 and "think" in response.text.lower():
        payload.pop("think")
        response = requests.post(url, json=payload, timeout=vlm.VLM_TIMEOUT)

    response.raise_for_status()

    text = vlm.clean_answer(response.json()["message"]["content"])

    if not text:
        raise ValueError("Respuesta vacia del modelo")

    return text


@router.post("/ask", dependencies=[Depends(verify_token)])
def ask(audio: UploadFile = File(None), question: str = Form("")):

    question = question.strip()

    if not question:

        if audio is None:
            raise HTTPException(status_code=400, detail="Falta el audio")

        data = audio.file.read(MAX_AUDIO + 1)

        # Se conserva la ultima pregunta para poder escucharla y depurar
        try:
            from pathlib import Path
            folder = Path(__file__).parent / "audio_recibido"
            folder.mkdir(exist_ok=True)
            (folder / "ultima_pregunta.wav").write_bytes(data)
        except OSError:
            pass

        logger.info("Audio de pregunta: %d bytes", len(data))

        try:
            question = stt.transcribe(data)
        except Exception:
            logger.exception("Error al transcribir la pregunta")
            question = ""

    last = state.snapshot().get("last") or {}
    last_jpeg = state.get_image()

    if not question:
        answer, hint = "No te escuche bien. Intenta de nuevo.", "no_speech"

    elif not vlm.available():
        answer, hint = "El modelo de preguntas no esta disponible.", "not_available"

    else:
        image = Image.open(io.BytesIO(last_jpeg)) if last_jpeg else None
        context = last.get("text", "") if last.get("mode") == "leer" else ""

        try:
            answer = answer_question(question, image, context)
            hint = "ok"
        except Exception:
            logger.exception("Error al responder la pregunta")
            answer, hint = "No pude responder. Intenta de nuevo.", "vlm_error"

    logger.info("Pregunta: %r -> %r (%s)", question, answer, hint)

    try:
        audio_b64 = audio_to_base64(generate_audio(answer))
    except Exception:
        logger.exception("Error durante la generacion de audio")
        raise HTTPException(
            status_code=500, detail="Error durante la generacion de audio"
        )

    return {
        "ok": True,
        "question": question,
        "text": answer,
        "hint": hint,
        "audio": audio_b64,
        "audio_format": "wav",
    }
