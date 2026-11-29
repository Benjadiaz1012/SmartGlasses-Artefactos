"""Genera fotos sinteticas (texto + desenfoque, ruido, giro) con su .txt.

Sirve para probar la herramienta de evaluacion sin tomar fotos. NO sustituye
a fotos reales de la camara: usalas solo como linea base.
"""
import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

TEXTOS = [
    "Tome una tableta cada ocho horas despues de los alimentos. Mantengase fuera del alcance de los ninos.",
    "Frijoles rojos en salsa. Peso neto 400 gramos. Consumir preferentemente antes de marzo de 2027.",
    "Universidad Centroamericana. Facultad de Ingenieria y Arquitectura. Programacion de Artefactos.",
    "Horario de atencion de lunes a viernes de ocho de la manana a cinco de la tarde.",
    "Precaucion: superficie caliente. No tocar mientras el equipo este en funcionamiento.",
]
FUENTES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
]


def render(texto, size, font_path, blur, angle, seed):
    rnd = random.Random(seed)
    font = ImageFont.truetype(font_path, size)
    img = Image.new("L", (1600, 900), 235)
    draw = ImageDraw.Draw(img)
    words, lines, line = texto.split(), [], ""
    for w in words:
        test = (line + " " + w).strip()
        if draw.textlength(test, font=font) > 1400:
            lines.append(line)
            line = w
        else:
            line = test
    lines.append(line)
    y = 120
    for ln in lines:
        draw.text((90, y), ln, fill=30, font=font)
        y += int(size * 1.5)
    img = img.rotate(angle, resample=Image.BICUBIC, fillcolor=235)
    if blur:
        img = img.filter(ImageFilter.GaussianBlur(blur))
    px = img.load()
    for _ in range(12000):
        x, yy = rnd.randrange(img.width), rnd.randrange(img.height)
        px[x, yy] = max(0, min(255, px[x, yy] + rnd.randint(-40, 40)))
    return img.convert("RGB")


def main(folder):
    out = Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    n = 0
    for i, texto in enumerate(TEXTOS):
        for size, blur, angle in ((44, 0, 0), (36, 1.0, 2), (30, 1.6, -3)):
            n += 1
            img = render(texto, size, FUENTES[i % 2], blur, angle, n)
            img.save(out / f"sint_{n:02d}.jpg", quality=88)
            (out / f"sint_{n:02d}.txt").write_text(texto, encoding="utf-8")
    print(f"{n} fotos sinteticas en {out}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).parent / "bank_sintetico")
