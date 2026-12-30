#!/usr/bin/env python
"""descargar_modelos.py -- baja los pesos que NO van en el repo.

    .venv-tts/bin/python deploy/descargar_modelos.py

Descarga:
  - Qwen3-TTS 1.7B base + tokenizer (HuggingFace, ~4 GB)
  - El checkpoint afinado de tu voz (si esta publicado; si no, avisa)
  - Los modelos base que Seed-VC necesita en la primera conversion

Los ficheros van a `models/` dentro del repo (esta en .gitignore).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODELOS = ROOT / "models"

REPOS = {
    "qwen_base": "Qwen/Qwen3-TTS-12Hz-1.7B-Base",
    "qwen_tokenizer": "Qwen/Qwen3-TTS-Tokenizer-12Hz",
}

# Cambia esto por tu repo de HuggingFace cuando publiques el afinado.
REPO_AFINADO = os.environ.get("CLAPTRAP_HF_AFINADO", "")


def bajar(repo: str, destino: Path, patrones: list[str] | None = None) -> Path:
    from huggingface_hub import snapshot_download

    destino.mkdir(parents=True, exist_ok=True)
    ruta = snapshot_download(
        repo_id=repo,
        local_dir=str(destino),
        allow_patterns=patrones,
    )
    print(f"  {repo} -> {ruta}")
    return Path(ruta)


def main() -> int:
    MODELOS.mkdir(parents=True, exist_ok=True)

    print("== Qwen3-TTS ==")
    bajar(REPOS["qwen_base"], MODELOS / "qwen_base",
          ["*.json", "*.txt", "*.safetensors", "*.model", "*.yaml"])
    bajar(REPOS["qwen_tokenizer"], MODELOS / "qwen_tokenizer")

    print("\n== Checkpoint afinado de tu voz ==")
    if REPO_AFINADO:
        bajar(REPO_AFINADO, MODELOS / "qwen_ft")
    else:
        print("  SIN CONFIGURAR (CLAPTRAP_HF_AFINADO). Opciones:")
        print("    a) sube tu checkpoint a HuggingFace (mejor privado) y pon")
        print("       CLAPTRAP_HF_AFINADO=tuusuario/mi-voz-qwen-ft")
        print("    b) copia tu checkpoint local en models/qwen_ft/checkpoint-epoch-4")
        print("       o apunta CLAPTRAP_QWEN_CKPT a su ruta")

    print("\n== Seed-VC ==")
    vc = MODELOS / "seedvc"
    vc.mkdir(parents=True, exist_ok=True)
    if not (vc / "ft_model.pth").is_file():
        print("  falta models/seedvc/ft_model.pth (412 MB).")
        print("  Publicalo en HF o copialo desde tu instalacion anterior a esa ruta.")

    print("\n== Refs de voz ==")
    ref = ROOT / "assets" / "ref"
    ref.mkdir(parents=True, exist_ok=True)
    if not any(ref.glob("*.wav")):
        print("  faltan las referencias en assets/ref/ (pon una muestra de tu voz)")

    print("\n== Resumen ==")
    total = sum(f.stat().st_size for f in MODELOS.rglob("*") if f.is_file())
    print(f"  models/ ocupa {total / 1e9:.1f} GB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
