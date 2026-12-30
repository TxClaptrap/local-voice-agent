#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Extrae las lineas de Claptrap de los .wem del juego a un dataset de entrenamiento.

- Convierte .wem -> wav con vgmstream
- Remuestrea a 22050 mono, descarta silencios y locuciones cortisimas
- Deja los wav listos en el directorio destino
"""
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
import librosa

RAIZ = Path(__file__).resolve().parents[1]
VG = os.environ.get("CLAPTRAP_VGMSTREAM", "vgmstream-cli")
SRC = Path(os.environ.get("CLAPTRAP_WEM_DIR", RAIZ / "data" / "wem"))
DST = Path(os.environ.get("CLAPTRAP_DATASET_DIR", RAIZ / "datasets" / "voz"))
TMP = RAIZ / "temp" / "wem_wav"
PATRONES = ("Clap", "Prototype")


def main() -> int:
    os.makedirs(DST, exist_ok=True)
    os.makedirs(TMP, exist_ok=True)
    ficheros = [f for f in os.listdir(SRC)
                if f.endswith(".wem") and any(p in f for p in PATRONES)]
    print(f"lineas candidatas: {len(ficheros)}", flush=True)

    ok = 0
    for i, f in enumerate(ficheros, 1):
        entrada = os.path.join(SRC, f)
        tmp = os.path.join(TMP, f[:-4] + ".wav")
        try:
            r = subprocess.run([VG, "-o", tmp, entrada],
                               capture_output=True, timeout=30)
            if r.returncode != 0 or not os.path.exists(tmp):
                continue
            y, sr = sf.read(tmp)
            if y.ndim > 1:
                y = y.mean(axis=1)
            y = librosa.resample(y.astype(np.float32), orig_sr=sr, target_sr=22050)
            dur = len(y) / 22050
            rms = float(np.sqrt(np.mean(y ** 2))) if len(y) else 0.0
            if dur < 0.6 or rms < 0.01:      # demasiado corta o silenciosa
                os.remove(tmp)
                continue
            if dur > 29.5:
                y = y[:int(29.5 * 22050)]
            y = 0.95 * y / (np.max(np.abs(y)) + 1e-9)
            sf.write(os.path.join(DST, f"{ok:05d}.wav"), y, 22050)
            ok += 1
            os.remove(tmp)
        except Exception as e:  # noqa: BLE001
            continue
        if i % 200 == 0:
            print(f"  procesadas {i}/{len(ficheros)} | validas {ok}", flush=True)
    print(f"DATASET LISTO: {ok} wav validos en {DST}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
