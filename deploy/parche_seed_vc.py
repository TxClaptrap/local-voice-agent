#!/usr/bin/env python
"""Parchea seed-vc 0.4.3 para que funcione con huggingface-hub moderno.

El BigVGAN que trae seed-vc 0.4.3 declara `proxies` y `resume_download` como
parámetros obligatorios de `_from_pretrained`, y se los pasa a `hf_hub_download`.
Con huggingface-hub 2.x ni el mixin los pasa ni `hf_hub_download` los acepta.

El parche es idempotente: si ya está aplicado, no toca nada.
"""

from __future__ import annotations

import sys
from pathlib import Path

import seed_vc


def main() -> int:
    ruta = Path(seed_vc.__file__).resolve().parent / "modules" / "bigvgan" / "bigvgan.py"
    if not ruta.is_file():
        print(f"no encuentro {ruta}", file=sys.stderr)
        return 1
    texto = ruta.read_text(encoding="utf-8")
    original = texto
    cambios = [
        (
            "            proxies: Optional[Dict],\n            resume_download: bool,\n",
            "            proxies: Optional[Dict] = None,\n            resume_download: bool = False,\n",
        ),
        (
            "                force_download=force_download,\n"
            "                proxies=proxies,\n"
            "                resume_download=resume_download,\n"
            "                token=token,\n",
            "                force_download=force_download,\n"
            "                token=token,\n",
        ),
    ]
    for viejo, nuevo in cambios:
        texto = texto.replace(viejo, nuevo)
    if texto != original:
        ruta.write_text(texto, encoding="utf-8")
        print(f"parche aplicado a {ruta}")
    else:
        print(f"parche ya aplicado o innecesario: {ruta}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
