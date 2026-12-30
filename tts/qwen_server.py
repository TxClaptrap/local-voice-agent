#!/usr/bin/env python
"""Servidor TTS local con Qwen3-TTS afinado (para la webapp).

Se ejecuta con el entorno del modelo:

    .venv-tts/bin/python tts/qwen_server.py

Carga el modelo una sola vez en la GPU y sirve frases por HTTP en local:

    POST /tts   {"texto": "...", "temperatura": 0.6, "repeticion": 1.10}
        -> audio/wav (24 kHz, mono)

    GET  /salud -> estado y tiempos medios
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from qwen_tts import Qwen3TTSModel

RAIZ = Path(os.environ.get("CLAPTRAP_ROOT") or Path(__file__).resolve().parents[1]).expanduser()


def _ruta(valor: str | None, defecto: Path) -> str:
    ruta = Path(valor).expanduser() if valor else defecto
    if not ruta.is_absolute():
        ruta = RAIZ / ruta
    return str(ruta)


PUERTO = int(os.environ.get("CLAPTRAP_QWEN_PORT", "8760"))
CHECKPOINT = _ruta(
    os.environ.get("CLAPTRAP_QWEN_CKPT"),
    RAIZ / "models" / "qwen_ft" / "checkpoint-epoch-4",
)
HABLANTE = os.environ.get("CLAPTRAP_QWEN_SPEAKER", "claptrap")
IDIOMA = os.environ.get("CLAPTRAP_QWEN_IDIOMA", "Spanish")

app = FastAPI(title="Claptrap Qwen3-TTS", docs_url=None, redoc_url=None)
_candado = threading.Lock()
_modelo: Qwen3TTSModel | None = None
_arranque = time.time()
_ultimas: list[float] = []


class Peticion(BaseModel):
    texto: str
    temperatura: float = 0.6
    repeticion: float = 1.10
    max_tokens: int | None = None


def cargar() -> Qwen3TTSModel:
    """Carga el modelo (una vez) y deja la GPU caliente."""
    global _modelo
    if _modelo is not None:
        return _modelo
    print(f"[tts] cargando {CHECKPOINT}", flush=True)
    t0 = time.time()
    _modelo = Qwen3TTSModel.from_pretrained(
        CHECKPOINT, device_map="cuda:0", dtype=torch.bfloat16,
        attn_implementation="sdpa",
    )
    print(f"[tts] modelo listo en {time.time() - t0:.1f}s", flush=True)
    # calentamiento: la primera sintesis siempre tarda mas
    _sintetizar("Hola.", 0.6, 1.10, 128)
    print("[tts] GPU caliente", flush=True)
    return _modelo


def _sintetizar(texto: str, temperatura: float, repeticion: float,
                max_tokens: int | None) -> tuple[np.ndarray, int]:
    modelo = _modelo
    if modelo is None:
        raise RuntimeError("modelo sin cargar")
    tope = max_tokens or min(512, max(96, int(len(texto) * 1.5)))
    wavs, sr = modelo.generate_custom_voice(
        text=texto, language=IDIOMA, speaker=HABLANTE,
        max_new_tokens=tope, temperature=temperatura,
        repetition_penalty=repeticion,
    )
    return wavs[0], sr


@app.on_event("startup")
def _arranque_evento() -> None:
    cargar()


@app.get("/salud")
def salud() -> dict:
    media = float(np.mean(_ultimas)) if _ultimas else 0.0
    return {
        "ok": _modelo is not None,
        "checkpoint": CHECKPOINT,
        "hablante": HABLANTE,
        "arrancado_hace": round(time.time() - _arranque, 1),
        "ultimas": [round(x, 2) for x in _ultimas[-5:]],
        "media_ultimas": round(media, 2),
    }


@app.post("/tts")
def tts(peticion: Peticion) -> Response:
    texto = (peticion.texto or "").strip()
    if not texto:
        raise HTTPException(status_code=400, detail="texto vacio")
    if _modelo is None:
        raise HTTPException(status_code=503, detail="modelo no cargado")

    t0 = time.time()
    with _candado:
        try:
            onda, sr = _sintetizar(texto, peticion.temperatura, peticion.repeticion,
                                   peticion.max_tokens)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=f"{type(e).__name__}: {e}") from e
    dt = time.time() - t0
    dur = len(onda) / sr
    _ultimas.append(dt)
    del _ultimas[:-20]
    print(f"[tts] {dur:5.2f}s de audio en {dt:5.2f}s "
          f"(RTF {dt / max(dur, 0.01):.2f}) | {texto[:60]}", flush=True)

    # WAV en memoria
    import io

    buf = io.BytesIO()
    sf.write(buf, onda, sr, format="WAV", subtype="PCM_16")
    return Response(content=buf.getvalue(), media_type="audio/wav")


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=PUERTO, log_level="warning")
