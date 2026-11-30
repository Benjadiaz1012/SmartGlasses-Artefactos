# Lentes inteligentes para baja visión

Prototipo de lentes con inteligencia artificial para personas con baja visión, desarrollado para la materia **Programación de Artefactos** (UCA, ciclo 02/2026, Grupo 12).

Con un solo botón físico, el usuario captura lo que tiene enfrente y escucha por audífonos Bluetooth la lectura de texto, la identificación de billetes o una descripción de la escena. También puede hacer preguntas habladas sobre la última imagen capturada.

**Equipo:** Pamela Gómez, Oscar Díaz y Fidel Peralta.

---

## Arquitectura

El sistema funciona bajo un esquema cliente-servidor sobre Wi-Fi:

- **Lentes (`pi/` — Raspberry Pi Zero 2 W):** integran cámara CSI (IMX708), micrófono I2S (INMP441), un botón físico, un LED opcional y salida de audio por audífonos Bluetooth. La Pi solo captura, valida nitidez básica, envía peticiones HTTP autenticadas con `X-Token` y reproduce el audio recibido.
- **Servidor (`server/` — Laptop):** API en FastAPI (puerto `8010`) que concentra el procesamiento pesado: OCR (EasyOCR y Tesseract), visión y preguntas (Gemma vía Ollama), transcripción de voz (`faster-whisper`) y síntesis de voz en español (Piper).

**Flujos principales:**
- **Foto:** botón → cámara (`rpicam-still`) → `POST /process` (OCR o Gemma) → Piper TTS → audífonos (`paplay`).
- **Pregunta por voz:** botón → micrófono (`arecord`) → `POST /ask` (`faster-whisper` + Gemma con contexto de la última foto) → Piper TTS → audífonos.

---

## Estructura del repositorio

```text
.
├── pi/                     # Cliente que corre en la Raspberry Pi Zero 2 W
│   ├── glasses.py          # Captura, nitidez, red, caché de voz y reproducción
│   ├── controls.py         # Lógica del botón, LED, modo automático y sincronización
│   ├── test_controls.py    # Pruebas unitarias con GPIO simulado (gpiozero MockFactory)
│   └── .env.example        # Plantilla de configuración de los lentes
├── server/                 # Servidor FastAPI (laptop)
│   ├── app.py              # Punto de entrada y endpoint /process
│   ├── smart_ocr.py        # Pipeline multi-variante (EasyOCR + Tesseract)
│   ├── ocr.py              # Envoltorios de motores OCR, bloque principal y orden de líneas
│   ├── preprocess.py       # Análisis de brillo/nitidez y recorte de texto con OpenCV
│   ├── speech.py           # Limpieza de texto para voz y mensajes de guía
│   ├── vlm.py              # Cliente de Ollama (modos billetes y describir)
│   ├── stt.py              # Decodificación WAV y transcripción con faster-whisper
│   ├── ask_api.py          # Endpoint /ask para preguntas sobre la última captura
│   ├── tts.py / tts_api.py # Síntesis de voz con Piper y endpoint /tts
│   ├── panel.py / state.py # Estado en memoria y endpoints del panel web
│   ├── static/panel.html   # Interfaz web de alto contraste para teléfono
│   ├── work_ocr.py         # Cliente opcional para OCR remoto
│   └── test_*.py           # Suite de pruebas del servidor
└── tools/                  # Utilidades de evaluación (WER y banco sintético)

```

---

## Funciones

* **Leer texto (`leer`):** usa EasyOCR como motor principal y Tesseract como respaldo probando distintas variantes (recorte, contraste y giros). Selecciona el bloque de texto principal, limpia símbolos para lectura natural y avisa si hay poca luz, desenfoque o letra muy pequeña.
* **Billetes (`billetes`):** envía la captura a Gemma para identificar denominaciones y calcular el total en español.
* **Describir (`describir`):** genera una descripción breve de la escena en dos o tres frases.
* **Preguntas por voz:** graba 5 segundos desde el micrófono, transcribe con `faster-whisper` y consulta a Gemma usando la última foto y, si aplica, el último texto leído.
* **Voz consistente:** tanto las respuestas como los avisos fijos (*"Modo billetes"*, *"Te escucho"*, *"Procesando"*) usan Piper. La Pi guarda en caché local (`~/lentes/voz_cache/`) los avisos fijos tras pedirlos la primera vez, dejando `espeak-ng` únicamente como respaldo sin red.
* **Panel web (`/panel`):** interfaz de alto contraste con botones grandes y ajuste de tamaño de letra (`A-`/`A+`), pensada para usarse desde un teléfono (cambio de modo, disparo remoto, volumen, modo automático y última foto).

---

## Controles del botón

Un solo botón conectado en **GPIO17** (las pulsaciones múltiples usan una ventana de `0.35 s`):

| Acción | Comportamiento |
| --- | --- |
| **1 pulsación** | Toma una foto y responde según el modo activo. |
| **2 pulsaciones rápidas** | Inicia una pregunta por voz (anuncia *"Te escucho"* y graba 5 s). |
| **3 pulsaciones rápidas** | Repite el último audio reproducido. |
| **4 pulsaciones rápidas** | Activa o desactiva la lectura automática (solo en modo `leer`, sin repetir texto). |
| **Mantener 1.2 s** | Cambia de modo en ciclo: `leer texto` → `billetes` → `describir`. |

El LED en **GPIO22** (opcional) parpadea mientras se procesa una captura o pregunta.

---

## Conexiones de la Raspberry Pi

Numeración física del header de 40 pines:

| Componente | Pin del componente | Pin físico Pi | GPIO / Función |
| --- | --- | --- | --- |
| **Micrófono INMP441** | VDD | Pin 1 | `3.3 V` *(nunca conectar a 5 V)* |
| **Micrófono INMP441** | GND | Pin 6 | `GND` |
| **Micrófono INMP441** | L/R | Pin 9 | `GND` (canal izquierdo) |
| **Micrófono INMP441** | SCK | Pin 12 | `GPIO18` |
| **Micrófono INMP441** | WS | Pin 35 | `GPIO19` |
| **Micrófono INMP441** | SD | Pin 38 | `GPIO20` |
| **Botón** | Terminal 1 / 2 | Pin 11 / Pin 20 | `GPIO17` / `GND` *(sin resistencia)* |
| **LED (opcional)** | Ánodo / Cátodo | Pin 15 / Pin 14 | `GPIO22` (con R de 220–330 Ω) / `GND` |

Para habilitar el micrófono I2S, agregar al final de `/boot/firmware/config.txt` dentro de `[all]`:

```ini
dtparam=i2s=on
dtoverlay=googlevoicehat-soundcard

```

---

## Endpoints principales de la API

Todos los endpoints salvo `/`, `/health` y `/panel` requieren la cabecera `X-Token`.

| Método y ruta | Descripción |
| --- | --- |
| `GET /health` | Verifica que el servidor FastAPI esté activo. |
| `POST /process` | Recibe `file` (JPEG) y `mode` (`leer`, `billetes`, `describir`); devuelve texto, estado y WAV en Base64. |
| `POST /ask` | Recibe `audio` (WAV) o `question` (texto) y responde sobre la última captura. |
| `POST /tts` | Sintetiza frases cortas con Piper (usado por la Pi para cachear avisos fijos). |
| `GET /panel` | Sirve la interfaz web de control (`/panel#token=TU_TOKEN` guarda el acceso). |
| `GET /state` | Devuelve configuración actual, última lectura y estado de conexión de los lentes. |
| `GET /last-image` | Devuelve la miniatura JPEG de la última foto procesada. |
| `GET` / `POST /config` | Sincroniza modo, volumen, lectura automática y disparo remoto entre panel y Pi. |

---

## Puesta en marcha

### 1. Servidor (laptop)

**Requisitos del sistema:**

* Python 3.10+
* Tesseract OCR con paquete de español (`tesseract-ocr` y `tesseract-ocr-spa` en Linux; en Windows instalar Tesseract marcando *Spanish* y añadirlo al `PATH`)
* Ollama en ejecución (`ollama pull gemma4:e2b`)
* Modelo de voz de Piper en `server/models/es_MX-claude-high.onnx` (con su `.onnx.json`)

**Instalación en Linux / macOS (desde `server/`):**

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt -r requirements-easyocr.txt
python -m pip install faster-whisper
cp -n .env.example .env

```

**Instalación en Windows / PowerShell (desde `server/`):**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt -r requirements-easyocr.txt
python -m pip install faster-whisper
Copy-Item .env.example .env

```

Si falta la voz de Piper, descargarla dentro de `server/models/` con el entorno activo:

```bash
mkdir -p models && cd models
python -m piper.download_voices es_MX-claude-high
cd ..

```

Configurar en `server/.env` un `API_TOKEN` propio y `VLM_URL=http://localhost:11434` (el archivo `.env` está ignorado por Git y no debe subirse). Luego iniciar el servidor:

```bash
python -m uvicorn app:app --host 0.0.0.0 --port 8010

```

El panel web queda disponible en `http://IP_DE_LA_LAPTOP:8010/panel`.

### 2. Lentes (Raspberry Pi)

Copiar los archivos de `pi/` a `~/lentes/` en la Raspberry Pi, crear su entorno virtual en `~/lentes/.venv` con `requests`, `numpy`, `pillow`, `python-dotenv` y `gpiozero`, y configurar `~/lentes/.env` a partir de `pi/.env.example` ajustando `GLASSES_SERVER` y `GLASSES_TOKEN`.

**Pruebas manuales desde `~/lentes/`:**

```bash
.venv/bin/python glasses.py --once leer
.venv/bin/python glasses.py --once billetes
.venv/bin/python glasses.py --once describir
.venv/bin/python glasses.py --ask
.venv/bin/python glasses.py --run

```

**Arranque automático con `systemd` (servicio de usuario):**

```bash
chmod +x conectar_audifonos.sh
mkdir -p ~/.config/systemd/user
cp lentes.service ~/.config/systemd/user/
systemctl --user daemon-reload
sudo loginctl enable-linger "$USER"
systemctl --user enable --now lentes.service
systemctl --user status lentes.service

```

El registro del servicio se consulta con `tail -f ~/lentes/lentes.log`.

---

## Pruebas y evaluación

Las pruebas unitarias simulan Piper, Ollama, Whisper y los pines GPIO, por lo que no requieren hardware ni modelos cargados. Para correrlas en el mismo entorno virtual, instalar adicionalmente `httpx` y `gpiozero`:

```bash
python -m pip install httpx gpiozero

```

Desde `server/` (con `.venv` activo):

```bash
python test_work_ocr.py
python test_tts_api.py
python test_ask.py
python test_panel_vlm.py
python test_smart.py
python test_ocr_engines.py

```

Desde `pi/`:

```bash
python test_controls.py

```

Para evaluar precisión sobre capturas reales se incluyen `server/etiquetar.py` (creación de `esperado.json`), `server/benchmark.py` (comparación de motores y billetes) y `tools/eval_ocr.py` (cálculo de WER).

---

## Notas de entrega

Solo el código versionado en `pi/` debe mantenerse idéntico entre la entrega y la defensa. El servidor puede recibir mejoras posteriores registradas mediante commits y etiquetas de Git. El detalle del estado de pruebas físicas y pendientes se documenta en `ESTADO_PROYECTO_LENTES.md`.