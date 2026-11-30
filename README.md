# Lentes inteligentes para baja visión

Prototipo de lentes con inteligencia artificial para personas con baja visión, desarrollado en la materia Programación de Artefactos (UCA, ciclo 02/2026, Grupo 12). Con un solo botón, el usuario fotografía lo que tiene enfrente y escucha por unos audífonos Bluetooth lo que dice el texto, de qué billete se trata o una descripción de la escena. También puede hacer una pregunta hablada sobre lo último que vio.

Equipo: Pamela, Oscar y Fidel.

## Cómo funciona

Hay dos partes que se hablan por Wi-Fi:

- **Los lentes (Raspberry Pi Zero 2 W).** Llevan una cámara (IMX708), un micrófono I2S (INMP441), un botón y los audífonos Bluetooth. Su código está en `pi/`. La Pi solo captura, envía y reproduce: no procesa imágenes.
- **El servidor (una laptop).** Su código está en `server/`. Recibe la foto, reconoce el texto o consulta el modelo de visión, sintetiza la voz y devuelve el audio listo para reproducir.

El flujo de una foto es: botón, cámara, servidor (OCR o modelo de visión), voz, audífonos. El de una pregunta es: botón, micrófono, servidor (voz a texto, modelo de visión, voz), audífonos.

## Funciones

- **Leer texto.** EasyOCR como motor principal, con Tesseract como respaldo y varias variantes de la imagen. Detecta el bloque de texto principal, limpia el resultado para que se lea bien en voz alta y, si no puede leer, dice por qué (poca luz, imagen borrosa, letra pequeña o no hay texto). Opcionalmente consulta un OCR del laboratorio como segunda opinión.
- **Billetes.** Un modelo de visión (Gemma, por Ollama) identifica la denominación y el total.
- **Describir.** El mismo modelo describe la escena en dos o tres frases.
- **Preguntas por voz.** Se graba la pregunta, Whisper (faster-whisper) la pasa a texto y Gemma responde usando la última foto y, si fue una lectura, el último texto leído.
- **Voz.** Toda la voz es Piper, en español, incluidos los avisos fijos como "Modo billetes". La Pi guarda esos avisos en disco después de pedirlos la primera vez.
- **Panel web.** Una página de alto contraste con botones y letra grandes, pensada para verse en el teléfono: cambiar de modo, tomar una foto, ver la última respuesta, el volumen y el tamaño de la letra.

## El botón

Un solo botón (GPIO17, pin 11 de la Pi, con el otro lado a tierra):

- **Una pulsación:** toma la foto y responde según el modo activo.
- **Dos pulsaciones rápidas:** hacer una pregunta por voz. Dice "Te escucho" y graba 5 segundos.
- **Tres pulsaciones rápidas:** repite el último audio.
- **Cuatro pulsaciones rápidas:** activa o desactiva la lectura automática, que toma una foto cada pocos segundos en modo leer texto y habla solo si hay texto nuevo.
- **Mantener 1.2 segundos:** cambia de modo, en este orden: leer texto, billetes, describir. Dice el nombre del modo.

Las pulsaciones múltiples deben hacerse con menos de 0.35 segundos entre una y otra. El LED en GPIO22 es opcional y parpadea mientras se procesa.

## Conexiones de la Raspberry Pi

Numeración física del conector de 40 pines:

- **Micrófono INMP441:** VDD al pin 1 (3.3 V, nunca 5 V), GND al pin 6, L/R al pin 9 (GND), SCK al pin 12 (GPIO18), WS al pin 35 (GPIO19) y SD al pin 38 (GPIO20).
- **Botón:** una pata al pin 11 (GPIO17) y la otra al pin 20 (GND). No necesita resistencia.
- **LED (opcional):** pin 15 (GPIO22) con una resistencia de 220 a 330 ohmios hacia el ánodo, y el cátodo al pin 14 (GND).

Para activar el micrófono, el archivo `/boot/firmware/config.txt` debe llevar al final, en la sección `[all]`, las líneas `dtparam=i2s=on` y `dtoverlay=googlevoicehat-soundcard`.

## Puesta en marcha

### Servidor (laptop)

Desde `server/`:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt -r requirements-easyocr.txt
python -m pip install faster-whisper
cp -n .env.example .env
ollama pull gemma4:e2b
python -m uvicorn app:app --host 0.0.0.0 --port 8010
```

Se necesitan Tesseract con el paquete de español (`tesseract-ocr` y `tesseract-ocr-spa`), Ollama en ejecución y un modelo de voz de Piper en `server/models/`. En `.env` hay que poner un `API_TOKEN` propio y `VLM_URL=http://localhost:11434`. Todas las variables están explicadas en `server/.env.example`. El panel queda en `http://IP_DE_LA_LAPTOP:8010/panel` y pide el token; también se puede abrir con `/panel#token=EL_TOKEN` para guardarlo como marcador.

El token es un secreto: no se sube al repositorio (`.env` está en `.gitignore`) y debe ser distinto de cualquier ejemplo.

### Lentes (Raspberry Pi)

Los archivos de `pi/` se copian directamente a `~/lentes/` en la Pi, con un entorno virtual en `~/lentes/.venv`. Se copia `pi/.env.example` a `~/lentes/.env` y se ajustan `GLASSES_SERVER` (con la IP de la laptop y el puerto 8010) y `GLASSES_TOKEN` (igual al `API_TOKEN` del servidor). Pruebas manuales:

```bash
.venv/bin/python glasses.py --once leer
.venv/bin/python glasses.py --once billetes
.venv/bin/python glasses.py --once describir
.venv/bin/python glasses.py --ask
.venv/bin/python glasses.py --run
```

Para que arranque solo al encender, se instala `lentes.service` como servicio de usuario; las instrucciones están en `ESTADO_PROYECTO_LENTES.md`. El servicio escribe su registro en `~/lentes/lentes.log`.

## Pruebas

Desde `server/`, con el entorno activo, no necesitan hardware ni modelos reales:

```bash
python test_smart.py
python test_ocr_engines.py
python test_panel_vlm.py
python test_ask.py
python test_tts_api.py
python test_work_ocr.py
```

Desde `pi/`, `python test_controls.py` prueba la lógica del botón con pines simulados.

Para medir la calidad de la lectura se usan `server/etiquetar.py`, que ayuda a crear `esperado.json` con el texto correcto de cada foto, y `server/benchmark.py`, que compara los motores de OCR.

## Entrega

Solo el código de `pi/` debe ser idéntico entre la entrega y la defensa. El servidor puede mejorar entre ambas fechas, y los cambios se registran con commits claros y etiquetas, de modo que se pueda comparar qué se entregó y qué se presentó.

El detalle del estado actual, lo que está probado con hardware y lo pendiente está en `ESTADO_PROYECTO_LENTES.md`.
