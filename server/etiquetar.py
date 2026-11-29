"""Ayuda para crear fotos_recibidas/esperado.json sin escribirlo a mano.

Uso (en la laptop, dentro de server/ y con el venv activo):
    python etiquetar.py

Para cada foto sin etiquetar abre la imagen, muestra lo que leyo el servidor y
pide el texto correcto:
  - Enter            -> el servidor acerto: se guarda su texto
  - texto            -> se guarda el texto que escribas (el real)
  - un numero (5)    -> es un billete de esa denominacion
  - s                -> omitir la foto por ahora
  - q                -> guardar y salir
Se puede repetir: solo muestra las que faltan.
"""

import json
import subprocess
import sys
from pathlib import Path

import os
DIR = Path(os.getenv("FOTOS_DIR", Path(__file__).parent / "fotos_recibidas"))
OUT = DIR / "esperado.json"


def main():
    esperado = json.loads(OUT.read_text()) if OUT.exists() else {}
    fotos = sorted(p for p in DIR.glob("*.jp*g") if p.name not in esperado)

    print(f"{len(esperado)} etiquetadas, {len(fotos)} pendientes\n")

    for foto in fotos:
        meta = foto.with_suffix(".json")
        leido = ""
        if meta.exists():
            try:
                leido = json.loads(meta.read_text()).get("text", "") or ""
            except Exception:
                pass

        try:
            subprocess.Popen(["xdg-open", str(foto)],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            print("(abre la imagen a mano:", foto, ")")

        print(foto.name)
        print("  el servidor leyo:", repr(leido) if leido else "(nada)")
        r = input("  texto correcto [Enter=acepta, s=omitir, q=salir]: ").strip()

        if r.lower() == "q":
            break
        if r.lower() == "s":
            continue
        if r == "":
            if not leido:
                print("  (no habia lectura; omitida)")
                continue
            esperado[foto.name] = leido
        elif r.isdigit():
            esperado[foto.name] = int(r)
        else:
            esperado[foto.name] = r

        OUT.write_text(json.dumps(esperado, ensure_ascii=False, indent=2))

    OUT.write_text(json.dumps(esperado, ensure_ascii=False, indent=2))
    print(f"\nGuardado {OUT} con {len(esperado)} fotos")


if __name__ == "__main__":
    sys.exit(main())
