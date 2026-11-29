"""Compara OCR y billetes en fotos etiquetadas manualmente.

Coloca esperado.json en fotos_recibidas, o usa --esperado. Una cadena es
texto de referencia. Un entero o {"denominacion": 5} etiqueta un billete USD.
Las fotos sin etiqueta quedan listadas fuera de los promedios.
"""

import argparse
import json
import re
import statistics
import unicodedata
from pathlib import Path
from time import monotonic

from dotenv import load_dotenv
from PIL import Image

SERVER = Path(__file__).resolve().parent
USD = {1, 2, 5, 10, 20, 50, 100}
NAMES = {
    "one": 1, "un": 1, "uno": 1, "two": 2, "dos": 2, "five": 5, "cinco": 5,
    "ten": 10, "diez": 10, "twenty": 20, "veinte": 20, "fifty": 50,
    "cincuenta": 50, "hundred": 100, "cien": 100,
}
DENOMINATION = "|".join(sorted(NAMES, key=len, reverse=True))
AMOUNT = rf"(?:100|50|20|10|5|2|1|{DENOMINATION})"
MONEY = re.compile(rf"\$\s*(\d+)(?!\w|[.,]\d)|\b({AMOUNT})\s*(?:d[oó]lar(?:es)?|dollars?|usd)\b")


def words(text):
    return re.findall(r"[^\W_]+", unicodedata.normalize("NFC", text).casefold())


def word_accuracy(expected, actual):
    reference, hypothesis = words(expected), words(actual)
    if not reference:
        return 100.0 if not hypothesis else 0.0
    previous = list(range(len(hypothesis) + 1))
    for index, word in enumerate(reference, 1):
        current = [index]
        for column, guess in enumerate(hypothesis, 1):
            current.append(min(
                current[-1] + 1, previous[column] + 1,
                previous[column - 1] + (word != guess),
            ))
        previous = current
    return 100 * max(0, 1 - previous[-1] / len(reference))


def denomination(text):
    text = text.casefold()
    values = set()
    for first, second in MONEY.findall(text):
        value = first or second
        values.add(int(value) if value.isdigit() else NAMES[value])
    if not values:
        values = {
            int(token) for token in re.findall(r"(?<!\w)(?<!\d[.,])\d+(?!\w|[.,]\d)", text)
            if int(token) in USD
        }
    if len(values) == 1:
        return next(iter(values))
    return None


def score(expected, actual):
    if type(expected) is int:
        return 100.0 if denomination(actual) == expected else 0.0
    return word_accuracy(expected, actual)


def load_expected(path):
    labels = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(labels, dict):
        raise ValueError("esperado.json debe ser un objeto con nombres de foto")
    for name, value in labels.items():
        value = value.get("denominacion") if isinstance(value, dict) else value
        if not isinstance(value, str) and not (type(value) is int and value in USD):
            raise ValueError(f"{name}: usa texto o una denominación USD válida")
        labels[name] = value
    return labels


def measure(engine, image, name, photograph):
    start = monotonic()
    try:
        text = engine(image)
    except Exception as error:
        print(f"  {photograph} / {name}: {type(error).__name__}")
        text = ""
    return text, monotonic() - start


def summarize(category, results):
    print(f"\n{category}")
    print(f"{'Motor':<18} {'Exactitud media':>16} {'Tiempo medio':>14} {'Fotos':>7}")
    for name, observations in results.items():
        if observations:
            accuracies, durations = zip(*observations)
            print(f"{name:<18} {statistics.mean(accuracies):>15.1f}% "
                  f"{statistics.mean(durations):>12.2f} s {len(observations):>7}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fotos", type=Path, default=SERVER / "fotos_recibidas")
    parser.add_argument("--esperado", type=Path)
    parser.add_argument("--deepseek", action="store_true", help="mide también DeepSeek-OCR-2")
    args = parser.parse_args()
    expected_path = args.esperado or args.fotos / "esperado.json"
    try:
        expected = load_expected(expected_path)
        photos = sorted(path for path in args.fotos.iterdir()
                        if path.is_file() and path.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"})
    except (OSError, ValueError) as error:
        parser.error(str(error))

    load_dotenv(SERVER / ".env")
    import vlm
    import work_ocr

    engines = {
        "Local": lambda image: work_ocr.read_local(image)["text"],
        "GLM-OCR": lambda image: work_ocr.read(image, engine="glm"),
        "Combinado": lambda image: work_ocr.recognize(image, selected_mode="parallel")["text"],
    }
    if args.deepseek:
        engines["DeepSeek-OCR-2"] = lambda image: work_ocr.read(image, engine="deepseek")
    bills = dict(engines)
    if vlm.available():
        bills["Visión (billetes)"] = lambda image: vlm.ask(image, "billetes")

    results = {
        "Texto": {name: [] for name in engines},
        "Billetes": {name: [] for name in bills},
    }
    failed = []
    unlabeled = []
    if not any(photo.name in expected for photo in photos):
        parser.error("No hay fotos con un nombre presente en esperado.json")
    for photo in photos:
        if photo.name not in expected:
            unlabeled.append(photo.name)
            continue
        reference = expected[photo.name]
        category = "Billetes" if type(reference) is int else "Texto"
        scores = []
        print(f"\n{photo.name} [{category}]")
        try:
            with Image.open(photo) as image:
                image.load()
                for name, engine in (bills if category == "Billetes" else engines).items():
                    actual, seconds = measure(engine, image.copy(), name, photo.name)
                    accuracy = score(reference, actual)
                    results[category][name].append((accuracy, seconds))
                    scores.append(accuracy)
                    observed = denomination(actual) if category == "Billetes" else actual
                    print(f"  {name:<18} {accuracy:5.1f}%  {seconds:6.2f} s  {observed!r}")
        except OSError:
            print("  No se pudo abrir la imagen.")
        if not any(scores):
            failed.append(photo.name)
            print("  SIN ACIERTOS EN NINGÚN MOTOR")

    for category, observations in results.items():
        summarize(category, observations)
    print("\nSin aciertos:", ", ".join(failed) or "ninguna")
    print("Sin etiqueta:", ", ".join(unlabeled) or "ninguna")
    missing = sorted(set(expected) - {photo.name for photo in photos})
    print("Etiquetas sin foto:", ", ".join(missing) or "ninguna")


if __name__ == "__main__":
    main()
