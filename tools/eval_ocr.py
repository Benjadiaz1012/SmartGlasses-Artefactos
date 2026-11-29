"""Evalua el OCR sobre un banco de fotos y mide el WER.

Uso (desde la carpeta server, con el venv activo):
    python ../tools/eval_ocr.py ../tools/bank [--easyocr]

El banco es una carpeta con pares: foto1.jpg + foto1.txt (texto real).
Prueba varias configuraciones y muestra el WER medio de cada una.
Menor WER = mejor. WER = (sustituciones + omisiones + inserciones) / palabras.
"""
import re
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))
from ocr import extract_text  # noqa: E402


def normalize(text):
    return re.sub(r"[^\w\s]", "", text.lower()).split()


def wer(reference, hypothesis):
    ref, hyp = normalize(reference), normalize(hypothesis)
    if not ref:
        return 0.0 if not hyp else 1.0
    prev = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        cur = [i]
        for j, h in enumerate(hyp, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (r != h)))
        prev = cur
    return prev[-1] / len(ref)


def main(folder):
    pairs = []
    for img in sorted(Path(folder).iterdir()):
        if img.suffix.lower() in (".jpg", ".jpeg", ".png") and img.with_suffix(".txt").exists():
            pairs.append((img, img.with_suffix(".txt").read_text(encoding="utf-8")))
    if not pairs:
        sys.exit("No hay pares foto + .txt en " + str(folder))

    configs = [("tesseract", p, c) for p in ("3", "4", "6", "11") for c in (0, 30, 50)]
    if "--easyocr" in sys.argv:
        configs += [("easyocr", "-", c) for c in (0, 30, 50)]
    print(f"{len(pairs)} fotos\n")
    print(f"{'motor':>10} {'psm':>4} {'conf_min':>9} {'WER medio':>10}")
    best = None
    for engine, psm, min_conf in configs:
        scores = []
        for img, ref in pairs:
            with Image.open(img) as im:
                out = extract_text(
                    im,
                    psm=None if psm == "-" else psm,
                    min_word_conf=min_conf,
                    engine=engine
                )
            scores.append(wer(ref, out["text"]))
        mean = sum(scores) / len(scores)
        print(f"{engine:>10} {psm:>4} {min_conf:>9} {mean:>9.1%}")
        if best is None or mean < best[0]:
            best = (mean, engine, psm, min_conf)
    extra = f"  OCR_PSM={best[2]}" if best[1] == "tesseract" else ""
    print(f"\nMejor: OCR_ENGINE={best[1]}{extra}  OCR_MIN_WORD_CONF={best[3]}  (WER {best[0]:.1%})")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    main(args[0] if args else Path(__file__).parent / "bank")
