#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
transcribir.py -- Escucha del asistente: transcripcion con faster-whisper en la GPU.
RTX 5070 Ti (Blackwell, sm_120). Requires cuBLAS/cuDNN de CUDA 12 via pip.

Uso:
    python transcribir.py audio.ogg
    python transcribir.py audio.mp3 --modelo large-v3-turbo --idioma es

Importable:
    from transcribir import transcribir, cargar_modelo
"""

import os
import sys
import sysconfig
from pathlib import Path

# ---------------------------------------------------------------------------
#  ARREGLO IMPORTANTE (Windows + Blackwell):
#  CTranslate2 (motor de faster-whisper) necesita las DLLs de CUDA 12
#  (cuBLAS + cuDNN 9) que vienen en los paquetes pip nvidia-*-cu12.
#  Hay que meter sus carpetas 'bin' en el PATH ANTES de importar faster_whisper,
#  porque os.add_dll_directory() NO llega a la DLL interna de CTranslate2.
# ---------------------------------------------------------------------------
def _preparar_dlls_cuda() -> None:
    try:
        site = sysconfig.get_paths()["purelib"]
    except Exception:
        return
    if os.name == "nt":
        for sub in (
            os.path.join("nvidia", "cublas", "bin"),
            os.path.join("nvidia", "cudnn", "bin"),
            os.path.join("nvidia", "cuda_nvrtc", "bin"),
        ):
            d = os.path.join(site, sub)
            if os.path.isdir(d):
                os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
        return
    # Linux: CTranslate2 busca las .so de CUDA 12 via dlopen. Precargarlas con
    # RTLD_GLOBAL antes de importar faster_whisper hace que las encuentre.
    import ctypes

    pendientes = []
    for sub in ("nvidia/cublas/lib", "nvidia/cudnn/lib", "nvidia/cuda_nvrtc/lib"):
        d = os.path.join(site, sub)
        if not os.path.isdir(d):
            continue
        for nombre in sorted(os.listdir(d)):
            if ".so" in nombre:
                pendientes.append(os.path.join(d, nombre))
    for _ in range(2):  # segunda pasada: dependencias que fallaron por orden
        fallos = []
        for ruta in pendientes:
            try:
                ctypes.CDLL(ruta, mode=ctypes.RTLD_GLOBAL)
            except OSError:
                fallos.append(ruta)
        if not fallos:
            break
        pendientes = fallos


_preparar_dlls_cuda()

# Guardamos la cache de modelos de Whisper dentro del repo
RAIZ = Path(os.environ.get("CLAPTRAP_ROOT") or Path(__file__).resolve().parents[1]).expanduser()
os.environ.setdefault("HF_HOME", str(RAIZ / "models" / "hf_home"))
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

MODELO_POR_DEFECTO = os.environ.get("CLAPTRAP_WHISPER_MODEL", "large-v3-turbo")
IDIOMA_POR_DEFECTO = os.environ.get("CLAPTRAP_WHISPER_LANG", "es")

_modelo_cache: dict[str, "object"] = {}


def cargar_modelo(nombre: str = MODELO_POR_DEFECTO):
    """Carga (y cachea) el modelo de Whisper en GPU; si falla, cae a CPU."""
    if nombre in _modelo_cache:
        return _modelo_cache[nombre]

    from faster_whisper import WhisperModel

    intentos = [
        ("cuda", "float16"),   # RTX 5070 Ti
        ("cuda", "int8_float16"),
        ("cpu", "int8"),       # ultimo recurso
    ]
    ultimo_error = None
    for device, compute in intentos:
        try:
            modelo = WhisperModel(nombre, device=device, compute_type=compute)
            print(f"[whisper] modelo '{nombre}' cargado en {device}/{compute}",
                  file=sys.stderr)
            _modelo_cache[nombre] = modelo
            return modelo
        except Exception as e:  # noqa: BLE001
            ultimo_error = e
            print(f"[whisper] fallo {device}/{compute}: {e}", file=sys.stderr)
    raise RuntimeError(f"No se pudo cargar Whisper: {ultimo_error}")


def transcribir(ruta: str, idioma: str = IDIOMA_POR_DEFECTO,
                modelo: str = MODELO_POR_DEFECTO, rapido: bool = False) -> str:
    """Transcribe un audio (ogg/opus/mp3/wav/m4a...) y devuelve el texto."""
    m = cargar_modelo(modelo)
    segmentos, info = m.transcribe(
        ruta,
        language=idioma,
        vad_filter=False,
        condition_on_previous_text=False,
        beam_size=1 if rapido else 5,
    )
    texto = "".join(seg.text for seg in segmentos).strip()
    return texto


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Transcribe audio con faster-whisper (GPU).")
    ap.add_argument("audio", help="Ruta del audio.")
    ap.add_argument("--modelo", default=MODELO_POR_DEFECTO)
    ap.add_argument("--idioma", default=IDIOMA_POR_DEFECTO)
    args = ap.parse_args()

    if not os.path.isfile(args.audio):
        print(f"No existe el audio: {args.audio}", file=sys.stderr)
        return 1

    print(transcribir(args.audio, idioma=args.idioma, modelo=args.modelo))
    return 0


if __name__ == "__main__":
    sys.exit(main())
