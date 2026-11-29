"""Voz a texto con faster-whisper, en el servidor. El modelo se carga la
primera vez que se usa (la descarga ocurre una sola vez)."""

import io
import os
import logging
import threading

STT_MODEL = os.getenv("STT_MODEL", "small")
STT_DEVICE = os.getenv("STT_DEVICE", "cpu")
STT_COMPUTE = os.getenv("STT_COMPUTE", "int8")
STT_LANGUAGE = os.getenv("STT_LANGUAGE", "es")

logger = logging.getLogger("uvicorn.error")

_model = None
_lock = threading.Lock()


def _get_model():
    global _model

    with _lock:
        if _model is None:
            from faster_whisper import WhisperModel

            _model = WhisperModel(
                STT_MODEL, device=STT_DEVICE, compute_type=STT_COMPUTE
            )

    return _model


def warmup():
    try:
        _get_model()
        return True
    except Exception:
        return False


def _decode_wav(audio_bytes: bytes):
    """Decodifica un WAV PCM (16 o 32 bits) a float32 mono 16 kHz sin
    depender de ffmpeg. Devuelve None si no es un WAV que se pueda leer."""

    import wave

    import numpy as np

    try:
        with wave.open(io.BytesIO(audio_bytes), "rb") as w:
            channels = w.getnchannels()
            width = w.getsampwidth()
            rate = w.getframerate()
            raw = w.readframes(w.getnframes())
    except (wave.Error, EOFError):
        return None

    if width == 4:
        data = np.frombuffer(raw[: len(raw) // 4 * 4], dtype="<i4") / 2**31
    elif width == 2:
        data = np.frombuffer(raw[: len(raw) // 2 * 2], dtype="<i2") / 2**15
    else:
        return None

    data = data.astype("float32")

    if channels > 1:
        data = data[: len(data) // channels * channels]
        data = data.reshape(-1, channels).mean(axis=1)

    if rate != 16000 and len(data) > 1:
        factor = max(1, rate // 16000)

        if factor > 1:  # promedio simple como filtro antes de reducir
            n = len(data) // factor * factor
            data = data[:n].reshape(-1, factor).mean(axis=1)
            rate = rate // factor

        if rate != 16000:
            target = int(len(data) * 16000 / rate)
            data = np.interp(
                np.linspace(0, len(data) - 1, target),
                np.arange(len(data)),
                data,
            ).astype("float32")

    return data.astype("float32")


def transcribe(audio_bytes: bytes) -> str:
    """Texto de un audio (wav u otro formato que ffmpeg/av entienda).
    Devuelve "" si no se entiende nada."""

    import numpy as np
    samples = _decode_wav(audio_bytes)

    if samples is None:
        from faster_whisper import decode_audio

        samples = decode_audio(io.BytesIO(audio_bytes), sampling_rate=16000)

    # Micrófonos I2S graban muy bajo: normalizar el volumen
    peak = float(np.max(np.abs(samples))) if len(samples) else 0.0

    if peak < 1e-4:
        return ""

    samples = (samples / peak * 0.9).astype("float32")

    logger.info(
        "Audio recibido: %.1f s, pico original %.4f",
        len(samples) / 16000, peak,
    )

    model = _get_model()
    text = ""

    # Primero con deteccion de voz; si no queda nada, sin ella (un microfono
    # I2S grabando bajito a veces la descarta por completo)
    for vad in (True, False):
        segments, _ = model.transcribe(
            samples,
            language=STT_LANGUAGE,
            vad_filter=vad,
            beam_size=1,
        )
        text = " ".join(s.text.strip() for s in segments).strip()

        if text:
            break

    return text
