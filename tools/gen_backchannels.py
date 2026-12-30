#!/usr/bin/env python
"""Genera los backchannels ("sí", "ya está", "claro"...) con la cadena real.

    .venv/bin/python tools/gen_backchannels.py

Usa Qwen3-TTS afinado + Seed-VC (25 pasos, cfg 1.0) y valida cada audio con
Whisper y con su duracion (0,3-0,6 s). Los wav van a assets/backchannels/ y
NO se versionan; solo se publica el README de la carpeta.
"""

from __future__ import annotations

import json
import os
import socket
import sys
import urllib.request
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "asr"))

QWEN = os.environ.get("CLAPTRAP_QWEN_URL", "http://127.0.0.1:8760").rstrip("/")
VC_HOST = os.environ.get("CLAPTRAP_VC_HOST", "127.0.0.1")
VC_PORT = int(os.environ.get("CLAPTRAP_VC_PORT", "8757"))
DESTINO = ROOT / "assets" / "backchannels"
TEMP = ROOT / "temp" / "backchannels"

DUR_MIN = 0.30
DUR_MAX = 0.60
INTENTOS = 4

SONIDOS = [
    ("01", "Sí.", "si"),
    ("02", "Ya está.", "ya esta"),
    ("03", "Claro.", "claro"),
    ("04", "Vale.", "vale"),
    ("05", "Vaya.", "vaya"),
    ("06", "Bien.", "bien"),
]


def pedir_qwen(texto: str) -> bytes:
    cuerpo = json.dumps({"texto": texto}).encode("utf-8")
    pet = urllib.request.Request(
        f"{QWEN}/tts", data=cuerpo, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(pet, timeout=300) as r:
        return r.read()


def convertir(origen: str, destino: str) -> None:
    pet = json.dumps({"source": origen, "out": destino, "steps": 25, "cfg_rate": 1.0}) + "\n"
    with socket.create_connection((VC_HOST, VC_PORT), timeout=600) as s:
        s.sendall(pet.encode("utf-8"))
        datos = b""
        while not datos.endswith(b"\n"):
            trozo = s.recv(4096)
            if not trozo:
                break
            datos += trozo
    resp = json.loads(datos.decode("utf-8").strip() or "{}")
    if not resp.get("ok"):
        raise RuntimeError(resp.get("error", "conversion fallida"))


def normalizar(texto: str) -> list[str]:
    texto = texto.lower()
    for a, b in (("á", "a"), ("é", "e"), ("í", "i"), ("ó", "o"), ("ú", "u"),
                 ("ü", "u"), ("ñ", "n")):
        texto = texto.replace(a, b)
    texto = "".join(c if c.isalnum() or c == " " else " " for c in texto)
    return [p for p in texto.split() if p]


def recortar_silencio(onda: np.ndarray, sr: int) -> np.ndarray:
    pico = float(np.max(np.abs(onda))) or 1.0
    indices = np.where(np.abs(onda) > pico * 0.01)[0]
    if len(indices) == 0:
        return onda
    margen = int(sr * 0.01)
    a = max(0, int(indices[0]) - margen)
    b = min(len(onda), int(indices[-1]) + margen)
    return onda[a:b]


def coincide(oido: str, esperado: str) -> bool:
    ref = normalizar(esperado)
    hip = normalizar(oido)
    if not hip or not ref:
        return False
    ratio = sum(1 for w in hip if w in ref) / max(len(ref), 1)
    return ratio >= 0.6 or ("".join(ref) in "".join(hip)) or ("".join(hip) in "".join(ref))


def main() -> int:
    DESTINO.mkdir(parents=True, exist_ok=True)
    TEMP.mkdir(parents=True, exist_ok=True)

    from transcribir import cargar_modelo

    whisper = cargar_modelo()
    hechos = 0
    for nombre, texto, esperado in SONIDOS:
        final = DESTINO / f"backchannel_{nombre}.wav"
        if final.is_file():
            print(f"  {nombre} ya estaba: {final.name}")
            hechos += 1
            continue
        for intento in range(1, INTENTOS + 1):
            crudo = TEMP / f"crudo_{nombre}_{intento}.wav"
            convertido = TEMP / f"conv_{nombre}_{intento}.wav"
            try:
                crudo.write_bytes(pedir_qwen(texto))
                convertir(str(crudo), str(convertido))
                onda, sr = sf.read(str(convertido), dtype="float32", always_2d=False)
                if onda.ndim > 1:
                    onda = onda.mean(axis=1)
                onda = recortar_silencio(onda, sr)
                dur = len(onda) / sr
                if not (DUR_MIN <= dur <= DUR_MAX):
                    print(f"  {nombre}.{intento} duracion fuera de rango: {dur:.2f}s")
                    continue
                sf.write(str(convertido), onda, sr)
                segmentos, _ = whisper.transcribe(
                    str(convertido), language="es", vad_filter=False, beam_size=5
                )
                oido = "".join(s.text for s in segmentos).strip()
                if not coincide(oido, esperado):
                    print(f"  {nombre}.{intento} no valida: {oido!r}")
                    continue
                os.replace(convertido, final)
                hechos += 1
                print(f"  {nombre} OK {dur:.2f}s | {texto!r} -> {oido!r}")
                break
            except Exception as e:  # noqa: BLE001
                print(f"  {nombre}.{intento} fallo: {e}")
        else:
            print(f"  {nombre} NO se pudo generar (se reintentara la proxima vez)")
    print(f"\n{hechos}/{len(SONIDOS)} backchannels listos en {DESTINO}")
    return 0 if hechos == len(SONIDOS) else 1


if __name__ == "__main__":
    sys.exit(main())
