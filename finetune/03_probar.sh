#!/usr/bin/env bash
# 03_probar.sh -- genera frases con un checkpoint afinado y mide latencia.
#
#   bash finetune/03_probar.sh models/qwen_ft/checkpoint-epoch-4 [salida]
set -euo pipefail

CKPT="${1:?uso: 03_probar.sh <checkpoint> [salida]}"
SALIDA="${2:-temp/pruebas_ft}"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
PY=".venv-tts/bin/python"
[ -x "$PY" ] || { echo "falta $PY"; exit 1; }
mkdir -p "$SALIDA"

"$PY" - "$CKPT" "$SALIDA" <<'PY'
import json
import os
import sys
import time

import soundfile as sf
import torch
from qwen_tts import Qwen3TTSModel

ckpt, salida = sys.argv[1], sys.argv[2]
VOZ = os.environ.get("CLAPTRAP_QWEN_SPEAKER", "claptrap")
IDIOMA = os.environ.get("CLAPTRAP_QWEN_IDIOMA", "Spanish")

FRASES = [
    ("corta", "Bueno, bueno, bueno, a ver que tenemos por aqui, colega."),
    ("larga", "Vale, jefe, esto es una prueba del modelo afinado. Si suena bien y "
              "no se come palabras, el entrenamiento ha salido redondo. Dime tu "
              "que te parece, que yo no tengo orejas de verdad."),
]

tts = Qwen3TTSModel.from_pretrained(
    ckpt, device_map="cuda:0", dtype=torch.bfloat16, attn_implementation="sdpa")

print(f"{'frase':<8} {'audio':>7} {'tiempo':>7} {'RTF':>5}")
for etq, texto in FRASES:
    t0 = time.time()
    wavs, sr = tts.generate_custom_voice(
        text=texto, language=IDIOMA, speaker=VOZ,
        max_new_tokens=min(512, max(96, int(len(texto) * 1.5))),
        temperature=0.6, repetition_penalty=1.10)
    dt = time.time() - t0
    dur = len(wavs[0]) / sr
    ruta = os.path.join(salida, f"ft_{etq}.wav")
    sf.write(ruta, wavs[0], sr)
    print(f"{etq:<8} {dur:6.2f}s {dt:6.2f}s {dt / max(dur, 0.01):5.2f}  -> {ruta}")

print("\nAhora mide el timbre con:")
print(f"  .venv/bin/python tools/timbre.py --refs assets/ref -- {salida}/*.wav")
PY
