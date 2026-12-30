"""Similitud de timbre (huella de voz) entre audios generados y la voz real.

Usa CAM++ (3D-Speaker, VoxCeleb) via sherpa-onnx y devuelve la similitud
coseno de cada audio frente al centroide de las referencias reales.

Uso:
    python tools/timbre.py --refs ref1.wav ref2.wav -- aud1.wav aud2.wav
    python tools/timbre.py --refs ./refs -- ./pruebas/*.wav
"""

from __future__ import annotations

import argparse
import glob
import os
import sys
from pathlib import Path

import numpy as np
import sherpa_onnx

RAIZ = Path(__file__).resolve().parents[1]


def _ruta_modelo() -> str:
    valor = os.environ.get("CLAPTRAP_CAMPPUS")
    ruta = Path(valor).expanduser() if valor else RAIZ / "models" / "campplus_voxceleb.onnx"
    if not ruta.is_absolute():
        ruta = RAIZ / ruta
    return str(ruta)


MODELO = _ruta_modelo()
SR = 16000


def cargar_extractor() -> sherpa_onnx.SpeakerEmbeddingExtractor:
    config = sherpa_onnx.SpeakerEmbeddingExtractorConfig(
        model=MODELO,
        num_threads=2,
        debug=False,
        provider="cpu",
    )
    if not os.path.isfile(MODELO):
        raise SystemExit(f"falta el modelo: {MODELO}")
    return sherpa_onnx.SpeakerEmbeddingExtractor(config)


def leer_wav(ruta: str) -> np.ndarray:
    import soundfile as sf

    y, sr = sf.read(ruta, dtype="float32", always_2d=False)
    if y.ndim > 1:
        y = y.mean(axis=1)
    if sr != SR:
        import librosa

        y = librosa.resample(y, orig_sr=sr, target_sr=SR)
    return y.astype(np.float32)


def embedding(extractor, ruta: str) -> np.ndarray | None:
    try:
        y = leer_wav(ruta)
    except Exception as e:  # noqa: BLE001
        print(f"  ! no se pudo leer {os.path.basename(ruta)}: {e}", file=sys.stderr)
        return None
    if y.size < SR * 0.3:
        print(f"  ! demasiado corto: {os.path.basename(ruta)}", file=sys.stderr)
        return None
    stream = extractor.create_stream()
    stream.accept_waveform(SR, y)
    stream.input_finished()
    if not extractor.is_ready(stream):
        return None
    v = np.asarray(extractor.compute(stream), dtype=np.float32)
    norma = np.linalg.norm(v)
    return v / norma if norma > 0 else None


def expandir(items: list[str]) -> list[str]:
    salida = []
    for it in items:
        if os.path.isdir(it):
            salida.extend(sorted(glob.glob(os.path.join(it, "*.wav"))))
        elif any(c in it for c in "*?"):
            salida.extend(sorted(glob.glob(it)))
        else:
            salida.append(it)
    return salida


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refs", nargs="+", required=True, help="audios reales de referencia")
    ap.add_argument("--max-refs", type=int, default=12)
    ap.add_argument("candidatos", nargs="+", help="audios generados")
    args = ap.parse_args()

    extractor = cargar_extractor()

    refs = expandir(args.refs)[: args.max_refs]
    embs = [e for e in (embedding(extractor, r) for r in refs) if e is not None]
    if not embs:
        raise SystemExit("no hay referencias validas")
    centro = np.mean(embs, axis=0)
    centro /= np.linalg.norm(centro)

    print(f"referencias: {len(embs)} audios reales")
    print(f"{'audio':<34} {'similitud':>9}")
    print("-" * 45)
    valores = []
    for ruta in expandir(args.candidatos):
        e = embedding(extractor, ruta)
        if e is None:
            print(f"{os.path.basename(ruta):<34} {'--':>9}")
            continue
        s = float(np.dot(e, centro))
        valores.append((os.path.basename(ruta), s))
    for nombre, s in sorted(valores, key=lambda x: -x[1]):
        print(f"{nombre:<34} {s:9.3f}")
    if valores:
        print("-" * 45)
        print(f"{'MEDIA':<34} {np.mean([v for _, v in valores]):9.3f}")


if __name__ == "__main__":
    main()
