# Lentes inteligentes para baja visión

Estado de `feature/botones` al 29 de noviembre de 2026. La referencia de código más reciente es `0070898`, que añade la voz clara para los avisos fijos, la corrección del cambio de modo y el panel de alto contraste. `544c252` incorporó la pregunta por voz, el nuevo patrón del botón y el servicio de usuario. `bd11bf8` incorpora el OCR del laboratorio y el benchmark. `1664330` integra los ajustes de carga y diagnóstico de Gemma con los nuevos prompts y la salida en texto plano.

## Arquitectura

- **Raspberry Pi Zero 2 W.** La cámara CSI IMX708 toma la foto mediante `rpicam-still`. El micrófono I2S INMP441 graba con ALSA (`arecord`). `glasses.py` envía fotos y preguntas al servidor y reproduce el WAV recibido con `paplay` por los audífonos Bluetooth. `controls.py` gestiona el botón en GPIO17 y el LED en GPIO22. Los avisos fijos (por ejemplo «Modo billetes» o «Te escucho») usan la voz de Piper: la Pi los pide a `POST /tts` la primera vez y los guarda en `~/lentes/voz_cache/`. `espeak-ng` queda solo como respaldo si el servidor no responde y la frase no está guardada.
- **Laptop.** FastAPI con Uvicorn, en el puerto **8010** para este montaje. EasyOCR y Tesseract reconocen texto, Piper sintetiza voz y Gemma se consulta mediante la API de Ollama. `faster-whisper` transcribe las preguntas de voz. Opcionalmente, el servidor consulta el OCR del laboratorio.
- **Red y panel.** La Pi inicia las peticiones a la laptop por Wi-Fi. La laptop y la Pi deben poder comunicarse en la misma red. Para un hotspot, usar 2,4 GHz y comprobar la IP de la laptop con `hostname -I`. El navegador abre `http://IP_LAPTOP:8010/panel`.

## Modos, botón y panel

- **Leer.** `POST /process` recibe la foto como campo multipart `file` y el modo `leer`. La lectura inteligente usa EasyOCR como primera opción cuando está disponible y luego prueba variantes de recorte, contraste y giro con el motor base, Tesseract por defecto. El servidor limpia el texto para voz y puede indicar poca luz, imagen borrosa, letra pequeña o baja confianza. `OCR_PIPELINE=simple` usa una sola pasada con el motor seleccionado en `OCR_ENGINE`.
- **Billetes.** `mode=billetes` envía la imagen a Gemma. El prompt pide buscar la denominación en las esquinas, decir las cantidades y el total en español y señalar la incertidumbre.
- **Describir.** `mode=describir` pide a Gemma dos o tres frases cortas sobre la escena y que mencione el texto grande. Ambos modos devuelven texto plano y audio WAV en base64. Sin URL de Ollama devuelven `not_available`. Si falla la consulta, devuelven `vlm_error` con un aviso hablado.
- **Botón.** Una pulsación toma una foto en el modo activo. Dos rápidas hacen una pregunta por voz. Tres repiten el último audio reproducido que guardó el controlador. Cuatro rápidas alternan la lectura automática. Mantener el botón 1,2 s recorre `leer → billetes → describir`. El controlador agrupa pulsaciones con una ventana de 0,35 s, bloquea acciones simultáneas y hace parpadear el LED durante la captura manual y la pregunta. El automático solo funciona en `leer`. El bucle espera 3 s entre intentos y solo reproduce lecturas nuevas con estado `ok`.
- **Panel.** `GET /panel` sirve la interfaz. El token habilita el estado y la última foto mediante `GET /state` y `GET /last-image`, así como los controles de modo, volumen, automático y captura mediante `POST /config`. La Pi consulta `GET /config` cada 3 s y consume una sola vez la orden de captura. El indicador de conexión usa una ventana de 15 s desde el último sondeo. La miniatura, el último resultado y la configuración del panel viven en memoria del servidor.

## Preguntas por voz

Dos pulsaciones durante `glasses.py --run`, o `glasses.py --ask` desde la terminal, anuncian «Te escucho» y graban 5 s por defecto. La Pi manda a `POST /ask` un WAV mono de 48 kHz y 32 bits (`S32_LE`) en el campo `audio`. El mismo endpoint acepta el campo de formulario `question` para probar con texto.

El servidor convierte el WAV a mono de 16 kHz para la transcripción. Usa la miniatura de la última foto si existe y agrega el último texto cuando la captura anterior fue en modo `leer`. Preguntar no toma otra foto. La respuesta trae `question`, `text`, `hint` y `audio`. Si no se entiende el audio, responde con `no_speech`. La Pi reproduce la respuesta y, en el modo continuo, permite repetirla con tres pulsaciones. El servidor intenta guardar la última grabación en `server/audio_recibido/ultima_pregunta.wav`.

## Configuración y arranque

### Laptop

Desde `server/`, preparar el entorno y copiar la plantilla si todavía no existe `.env`. En Ubuntu se necesitan Tesseract y el paquete de español (`tesseract-ocr` y `tesseract-ocr-spa`). Piper busca `models/es_MX-claude-high.onnx` con su configuración `.onnx.json`. Si faltan, descargar la voz desde `models/` con `python -m piper.download_voices es_MX-claude-high` usando el entorno activado.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt -r requirements-easyocr.txt
python -m pip install faster-whisper
cp -n .env.example .env
ollama pull gemma4:e2b
```

Ollama debe estar iniciado antes de servir los modos de visión. Si no corre como servicio, iniciar `ollama serve` en otra terminal. Ajustar el archivo local antes de arrancar FastAPI:

- `API_TOKEN` debe coincidir con `GLASSES_TOKEN` de la Pi. Los endpoints de datos y control usan `X-Token`.
- `VLM_URL=http://localhost:11434` y `VLM_MODEL=gemma4:e2b` seleccionan la configuración de la laptop. La plantilla trae la URL vacía y propone `gemma4:e4b`. `VLM_TIMEOUT`, `VLM_KEEP_ALIVE`, `VLM_NUM_CTX`, `VLM_MAX_SIDE` y `VLM_MAX_TOKENS` ajustan la espera, permanencia, contexto, resolución y longitud de respuesta. `EASY_GPU=0` deja EasyOCR en CPU para reservar GPU a Ollama. La precarga de visión usa el mismo contexto que los modos de foto, y sus errores HTTP registran el estado, el tiempo y hasta 1000 caracteres de la respuesta.
- `STT_MODEL=small`, `STT_DEVICE=cpu`, `STT_COMPUTE=int8` y `STT_LANGUAGE=es` son los valores predeterminados. La primera pregunta con audio puede cargar o descargar el modelo.
- `SAVE_PHOTOS_DIR` apunta a `fotos_recibidas` por defecto. Allí se guardan las fotos recibidas y los JSON con sus resultados. Un valor vacío deshabilita ese guardado. Los tokens, credenciales, modelos descargados, imágenes y audios de prueba se gestionan por separado del código.

```bash
python -m uvicorn app:app --host 0.0.0.0 --port 8010
```

Los scripts versionados `run.sh` y `run.ps1` usan 8000. Para el montaje en 8010, usar el comando anterior y actualizar la URL de la Pi si cambia la IP.

### Raspberry Pi

El servicio espera los archivos de `pi/` directamente en `~/lentes/` y el intérprete en `~/lentes/.venv/bin/python`. En ese entorno deben estar `requests`, `numpy`, Pillow, `python-dotenv` y `gpiozero`. En el sistema deben estar disponibles `rpicam-still`, `arecord`, `espeak-ng`, `paplay`, `pactl` y `bluetoothctl`. Emparejar y confiar los audífonos desde `bluetoothctl` y verificar que `pactl list short sinks` muestra la salida Bluetooth.

- Copiar `pi/.env.example` a `~/lentes/.env` si aún no existe. Poner `GLASSES_SERVER=http://IP_LAPTOP:8010` y `GLASSES_TOKEN` igual al token de la laptop. `GLASSES_TIMEOUT` vale 60 s por defecto y debe cubrir la carga y el procesamiento cuando se pruebe Gemma.
- `arecord -l` permite identificar la tarjeta ALSA. Ajustar `MIC_DEVICE` al dispositivo I2S real (`plughw:0,0` por defecto) y `ASK_SECONDS` si hace falta. `BT_MAC` permite seleccionar los audífonos que conecta el servicio.
- `CAPTURE_ROTATION`, `FOCUS_MODE`, `LENS_POSITION`, `CAPTURE_WIDTH`, `CAPTURE_HEIGHT`, `CAPTURE_TIMEOUT_MS`, `SHUTTER_US`, `GAIN`, `EXPOSURE_MODE` y `EV` controlan la captura. `BLUR_MIN` filtra las fotos antes de enviarlas. `PHOTO_DIR` permite guardar originales incluso si se rechazan por borrosidad.

Para probar manualmente desde `~/lentes`:

```bash
.venv/bin/python glasses.py --once leer
.venv/bin/python glasses.py --once billetes
.venv/bin/python glasses.py --once describir
.venv/bin/python glasses.py --ask
.venv/bin/python glasses.py --run
```

Para habilitar `lentes.service` desde esa carpeta, detener primero la ejecución manual de `--run`:

```bash
chmod +x conectar_audifonos.sh
mkdir -p ~/.config/systemd/user
cp lentes.service ~/.config/systemd/user/
systemctl --user daemon-reload
sudo loginctl enable-linger "$USER"
systemctl --user enable --now lentes.service
systemctl --user status lentes.service
tail -f ~/lentes/lentes.log
```

La unidad lee `~/lentes/.env`, intenta conectar los audífonos, inicia `glasses.py --run` y reinicia el proceso al salir. Para ensayar el modo manual con la unidad instalada, detenerla primero con `systemctl --user stop lentes.service`.

## OCR del laboratorio y evaluación

`server/work_ocr.py` consulta un endpoint compatible con `/v1/chat/completions`. Solo interviene en el OCR de `leer`. `WORK_OCR_MODE` selecciona el comportamiento:

- `off` usa exclusivamente el OCR local y es el valor de la plantilla.
- `parallel` lanza GLM-OCR en paralelo al local. Prefiere el remoto si es utilizable y contiene más palabras plausibles. Ante un fallo remoto conserva el resultado local.
- `primary` espera primero a GLM-OCR y recurre al local si la transcripción remota falta o es inutilizable.

Configurar `WORK_OCR_URL`, `WORK_OCR_KEY` o `WORK_OCR_KEY_FILE`, y, si corresponde, `WORK_OCR_GLM_MODEL`. El plazo remoto se puede reducir con `WORK_OCR_TIMEOUT` y tiene un máximo de 8 s. `WORK_OCR_DEEPSEEK_MODEL` configura el modelo alternativo de evaluación. Un resultado remoto registra `ocr_source` y usa confianza 0 porque el proxy no proporciona una confianza comparable. Actualmente eso produce un aviso de baja confianza y el automático de la Pi omite ese resultado.

Desde `server/`, con el entorno activo:

```bash
python etiquetar.py
python benchmark.py
python benchmark.py --deepseek
```

`etiquetar.py` abre las fotos JPEG pendientes, muestra el texto del JSON compañero y escribe `esperado.json`. Enter acepta una lectura revisada, escribir texto la corrige, un entero etiqueta la denominación en USD, `s` omite y `q` guarda y sale. `FOTOS_DIR` selecciona otro directorio. El benchmark admite `--fotos` y `--esperado`. Compara OCR local, GLM-OCR, combinado y opcionalmente DeepSeek-OCR-2. Para billetes incluye Gemma si está configurado. Informa exactitud por palabras o acierto de denominación, tiempos y fotos sin etiqueta o sin aciertos. Para evaluar el proxy necesita acceso y credenciales aunque el servidor tenga `WORK_OCR_MODE=off`. Las etiquetas de billetes representan una denominación por foto, así que esta prueba no mide el total de varios billetes.

`tools/eval_ocr.py` es la evaluación aparte por tasa de error de palabras (WER), con pares de imagen y texto de referencia. `tools/make_synthetic_bank.py` genera escenas sintéticas. Desde `server/` se puede ejecutar `python ../tools/eval_ocr.py ../tools/bank --easyocr` cuando el banco tenga pares etiquetados.

## Cómo verificar cada pieza

1. **Servidor y Piper.** Ejecutar `curl -fsS http://localhost:8010/health` y repetir desde la Pi con la IP de la laptop. `/health` comprueba que FastAPI responde. Para sintetizar y escuchar voz, usar `python tts.py` y reproducir `prueba.wav`.
2. **Procesamiento sin la Pi.** Desde `server/`, ejecutar `GLASSES_SERVER=http://localhost:8010 python test_server.py foto.jpg leer` y repetir con `billetes` y `describir`. El script lee el token local, imprime el resultado y guarda `respuesta.wav`. Su espera es de 60 s. Para distinguir una carga lenta, ejecutar `ollama show gemma4:e2b` y `ollama ps`, y probar `/process` con un cliente que espere más de 60 s. Comprobar texto, `hint` y el audio.
3. **Pregunta sin micrófono.** Cargar primero una imagen, disponer del token en la variable de shell `API_TOKEN` y ejecutar `curl -fsS -H "X-Token: $API_TOKEN" -F "question=¿Qué se ve en la foto?" http://localhost:8010/ask`. Para probar la transcripción, cambiar el campo por `-F "audio=@pregunta.wav;type=audio/wav"` y revisar que `question` coincida con lo dicho.
4. **Cámara y micrófono.** Usar `rpicam-hello --list-cameras` y `arecord -l`. Grabar y escuchar un WAV real con los parámetros de `record_question` (`arecord -D plughw:0,0 -c 1 -r 48000 -f S32_LE -t wav -d 5 /tmp/pregunta.wav`, sustituyendo el dispositivo si corresponde, seguido de `paplay /tmp/pregunta.wav`). Ejecutar `--once leer` y luego `--ask` en la Pi para comprobar captura, transcripción, contexto y reproducción.
5. **Panel, botón y arranque.** Con `--run`, entrar al panel con el token, cambiar de modo y volumen, pedir una captura y ver la foto y la respuesta. Probar las cuatro secuencias del botón y la pulsación larga, observar el LED y confirmar que el modo automático no repite el mismo texto. Reiniciar la Pi y revisar el estado y el registro de la unidad, incluida la conexión Bluetooth.
6. **Pruebas de código.** Desde `server/`, correr con su entorno `python test_smart.py`, `python test_ocr_engines.py`, `python test_panel_vlm.py`, `python test_work_ocr.py` y `python test_ask.py`. Las pruebas de API usan `TestClient`, que requiere el cliente HTTP compatible con la versión instalada de Starlette. `test_ask.py` simula STT, Gemma y Piper. Desde `pi/`, `python test_controls.py` usa pines simulados y cubre la lógica del botón y del cliente sin periféricos.

## Entrega y defensa

La entrega de código y documentación es el lunes 30 de noviembre y la defensa el miércoles 2 de diciembre. **Solo el código versionado de `pi/` debe ser idéntico entre la entrega y la defensa.** La laptop puede usar una revisión posterior del servidor. Los archivos locales `.env` se preparan según la red, los dispositivos y las credenciales de cada instalación.

1. Elegir y registrar el commit de entrega. Crear una etiqueta, por ejemplo `git tag entrega-v1 <commit>`, y publicarla al entregar con `git push origin entrega-v1`. Preparar el código de la Pi desde esa referencia con `git archive entrega-v1 pi/ | tar -x -C /ruta/de/preparacion` en un directorio existente.
2. Copiar los archivos de `pi/` de esa referencia a `~/lentes/` y, si corresponde, instalar la misma copia de `lentes.service` en `~/.config/systemd/user/`. Conservar el `.env` local. Antes de la defensa, comparar los archivos instalados con los de la etiqueta. Para revisar una revisión candidata en Git, usar `git diff --exit-code entrega-v1 <revision> -- pi/`.
3. Anotar qué revisión del servidor se usará en la defensa. Probar que funciona con el cliente fijado, actualizar la IP en el `.env` de la Pi si cambia la red y ensayar la secuencia completa con el equipo de la defensa.

## Evidencia disponible y pendientes

- **Lectura con hardware.** El registro previo del proyecto recoge acceso a la Pi, captura con la IMX708, reproducción Bluetooth y una lectura completa con `--once leer` de unos 5–7 s en ese montaje. La geometría y la luz de las pruebas afectan mucho al OCR. El giro de 180° y el enfoque manual alrededor de 4 dioptrías se ensayaron para esa colocación. Falta medir varias distancias, movimiento y texto impreso pequeño con las gafas montadas.
- **Visión.** En las fotos guardadas de la laptop hay respuestas `ok` de `billetes` y `describir`, además de fallos `vlm_error` anteriores. `ok` indica que hubo respuesta, y la exactitud se mide con las etiquetas. Queda comprobar denominaciones, escenas y tiempos con la Pi y los audífonos en la revisión de defensa.
- **Voz.** Existe un WAV recibido por el servidor. Ese archivo solo demuestra que se guardó una carga. Queda verificar con el INMP441 montado que dos pulsaciones capturan una pregunta inteligible, que el servidor la transcribe y responde sobre la foto correcta, y que la respuesta se oye y se puede repetir.
- **Controles y arranque.** Hay pruebas de GPIO simulado y del panel. Falta una verificación registrada del botón y LED físicos, del volumen y la captura desde otro dispositivo, y del arranque en frío con `lentes.service`, red y reconexión Bluetooth, incluido el uso con power bank.
- **Evaluación.** Hay un `esperado.json` local. Falta publicar o adjuntar los resultados reproducibles del banco real, indicando qué fotos y motores se usaron, cuántas quedaron sin etiqueta y cómo se midió la latencia. Falta verificar el acceso al OCR del laboratorio en la red de la defensa si se va a activar.
- **Alcance.** La rama depende de la laptop y de la red para procesar fotos y preguntas. `glasses.py` ofrece captura, pregunta explícita y modo continuo. Falta confirmar el montaje físico final y ensayar con la alimentación y la red que se usarán en la defensa.
