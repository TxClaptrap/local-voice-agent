#!/usr/bin/env bash
# 01_dataset.sh -- de tus audios a train_raw24.jsonl (24 kHz mono) para Qwen3-TTS.
#
#   bash finetune/01_dataset.sh audios/ metadata.csv data24k [ref.wav]
#
# metadata.csv: una linea por audio, formato  ruta|texto
#   (la ruta puede ser absoluta o relativa a la carpeta actual)
# ref.wav: muestra corta (3-6 s) de la voz, la MISMA para todas las lineas.
set -euo pipefail

AUDIOS="${1:?uso: 01_dataset.sh <audios_o_csv> <salida> [ref.wav]}"
SALIDA="${2:-data24k}"
REF="${3:-}"

python3 - "$AUDIOS" "$SALIDA" "$REF" <<'PY'
import csv
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

entrada, salida, ref = sys.argv[1], sys.argv[2], sys.argv[3]
SR = 24000
destino = Path(salida)
destino.mkdir(parents=True, exist_ok=True)

import librosa
import soundfile as sf

# 1) leer los textos
pares = []
if entrada.lower().endswith((".csv", ".txt")):
    with open(entrada, encoding="utf-8") as fh:
        for linea in fh:
            if "|" not in linea:
                continue
            audio, _, texto = linea.rstrip("\n").partition("|")
            pares.append((audio.strip(), texto.strip()))
else:
    for wav in sorted(Path(entrada).glob("*.wav")):
        txt = wav.with_suffix(".txt")
        if txt.is_file():
            pares.append((str(wav), txt.read_text(encoding="utf-8").strip()))

print(f"[dataset] {len(pares)} pares audio/texto")


def convertir(args):
    origen, dst = args
    try:
        y, _ = librosa.load(origen, sr=SR, mono=True)
        if not len(y):
            return None
        sf.write(dst, y, SR, subtype="PCM_16")
        return dst
    except Exception as e:  # noqa: BLE001
        print(f"  fallo {origen}: {e}")
        return None


tareas, finales = [], []
for i, (origen, texto) in enumerate(pares):
    if not os.path.isfile(origen):
        continue
    dst = destino / f"u{i:05d}.wav"
    finales.append((dst, texto))
    if not dst.is_file():
        tareas.append((origen, str(dst)))

if tareas:
    with ProcessPoolExecutor(max_workers=8) as ex:
        hechos = sum(1 for r in ex.map(convertir, tareas) if r)
    print(f"[dataset] convertidos a 24 kHz: {hechos}")

# 2) referencia
if not ref:
    candidatos = [d for d, _ in finales if d.is_file()]
    if not candidatos:
        raise SystemExit("no hay audios convertidos")
    ref = str(candidatos[0])
    print(f"[dataset] AVISO: sin ref.wav, uso {ref} (mejor pasa una muestra de 3-6 s)")

# 3) jsonl
jsonl = Path("train_raw24.jsonl")
n = 0
with open(jsonl, "w", encoding="utf-8") as fh:
    for dst, texto in finales:
        if not dst.is_file() or len(texto.split()) < 3:
            continue
        fh.write(json.dumps({"audio": str(dst), "text": texto, "ref_audio": ref},
                            ensure_ascii=False) + "\n")
        n += 1

print(f"[dataset] {n} frases -> {jsonl.resolve()}")
print("\nSiguiente paso (codigos de audio):")
print("  python Qwen3-TTS/finetuning/prepare_data.py --device cuda:0 \\")
print("    --tokenizer_model_path Qwen/Qwen3-TTS-Tokenizer-12Hz \\")
print("    --input_jsonl train_raw24.jsonl --output_jsonl train_codes24.jsonl")
PY
