# -*- coding: utf-8 -*-
"""Robotizador de Claptrap: le pone al audio del modelo afinado el caracter
metalico/robotico del juego, con ecualizacion espectral + saturacion suave.

No cuesta latencia (milisegundos) y no necesita GPU.
"""

from __future__ import annotations

import glob
import os
import sys
from pathlib import Path

import librosa
import numpy as np
import soundfile as sf

RAIZ = Path(__file__).resolve().parents[1]
REFS = RAIZ / "voces" / "ref" / "timbre_refs"
SALIDA = RAIZ / "voces" / "pruebas" / "robot"
SR = 24000
N_FFT = 1024
HOP = 256


def ltas(rutas: list[str]) -> np.ndarray:
    """Espectro medio a largo plazo (en dB), suavizado."""
    acumulado = None
    for ruta in rutas:
        y, _ = librosa.load(ruta, sr=SR, mono=True)
        if len(y) < N_FFT * 4:
            continue
        S = np.abs(librosa.stft(y, n_fft=N_FFT, hop_length=HOP))
        mag = np.mean(S, axis=1)
        if acumulado is None:
            acumulado = mag
        else:
            acumulado += mag
    if acumulado is None:
        raise SystemExit("sin audio valido")
    db = 20 * np.log10(np.maximum(acumulado, 1e-8))
    # suavizado en frecuencia (ventana ~1/3 de octava en bins)
    return np.convolve(db, np.ones(17) / 17, mode="same")


def aplicar_eq(y: np.ndarray, ganancia_db: np.ndarray) -> np.ndarray:
    S = librosa.stft(y, n_fft=N_FFT, hop_length=HOP)
    g = 10 ** (ganancia_db / 20.0)
    S2 = S * g[:, None]
    return librosa.istft(S2, hop_length=HOP, length=len(y))


def saturar(y: np.ndarray, drive: float = 1.6, mezcla: float = 0.5) -> np.ndarray:
    """Saturacion suave: anade armonicos (el 'filo' robotico)."""
    pico = np.max(np.abs(y)) or 1.0
    x = y / pico
    sat = np.tanh(drive * x) / np.tanh(drive)
    return ((1 - mezcla) * x + mezcla * sat) * pico


def main() -> None:
    fuente = sys.argv[1] if len(sys.argv) > 1 else RAIZ / "voces" / "pruebas" / "loteria" / "cand4.wav"
    os.makedirs(SALIDA, exist_ok=True)

    refs = sorted(glob.glob(os.path.join(str(REFS), "*.wav")))
    perfil_ref = ltas(refs)

    y, _ = librosa.load(str(fuente), sr=SR, mono=True)
    perfil_src = ltas([str(fuente)])

    largo = min(len(perfil_ref), len(perfil_src))
    delta = perfil_ref[:largo] - perfil_src[:largo]
    delta = delta - np.mean(delta)          # solo la FORMA, no el volumen
    delta = np.clip(delta, -9.0, 9.0)
    delta = np.convolve(delta, np.ones(9) / 9, mode="same")
    if largo < len(perfil_ref):
        delta = np.pad(delta, (0, len(perfil_ref) - largo), mode="edge")

    # 1) solo EQ
    solo_eq = aplicar_eq(y, delta)
    sf.write(os.path.join(SALIDA, "rob_eq.wav"), solo_eq, SR)

    # 2) EQ + saturacion suave
    eq_sat = saturar(solo_eq, drive=1.6, mezcla=0.45)
    sf.write(os.path.join(SALIDA, "rob_eq_sat.wav"), eq_sat, SR)

    # 3) EQ + saturacion mas fuerte
    eq_sat2 = saturar(solo_eq, drive=2.6, mezcla=0.6)
    sf.write(os.path.join(SALIDA, "rob_eq_sat2.wav"), eq_sat2, SR)

    # 4) solo saturacion (control)
    sf.write(os.path.join(SALIDA, "rob_sat.wav"), saturar(y, 1.6, 0.45), SR)

    print(f"[rob] perfil de {len(refs)} referencias reales")
    print(f"[rob] curva de correccion: max {delta.max():.1f} dB, min {delta.min():.1f} dB")
    frecuencias = librosa.fft_frequencies(sr=SR, n_fft=N_FFT)[:largo]
    for f in (100, 250, 500, 1000, 2000, 4000, 8000):
        i = int(np.argmin(np.abs(frecuencias - f)))
        if i < largo:
            print(f"    {f:5d} Hz: {delta[i]:+5.1f} dB")
    print("[rob] FIN")


if __name__ == "__main__":
    main()
