#!/usr/bin/env python
"""Genera las frases de relleno (las que suenan mientras el modelo piensa).

    .venv/bin/python tools/gen_frases_relleno.py

Usa la cadena completa (Qwen3-TTS + Seed-VC) para que suenen con la voz del
asistente, y valida cada una con Whisper: si no dice lo que toca, la descarta
y lo reintenta. Al final deja los wav en assets/frases/.
"""

from __future__ import annotations

import json
import os
import socket
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "asr"))
sys.path.insert(0, str(ROOT / "server"))

from motor import _qwen_bytes  # noqa: E402

QWEN = os.environ.get("CLAPTRAP_QWEN_URL", "http://127.0.0.1:8760").rstrip("/")
VC_HOST = os.environ.get("CLAPTRAP_VC_HOST", "127.0.0.1")
VC_PORT = int(os.environ.get("CLAPTRAP_VC_PORT", "8757"))
DESTINO = ROOT / "assets" / "frases"
TEMP = ROOT / "temp" / "frases"

INTENTOS = 3

FRASES = [
    "\u00a1Vaya, jefe!",
    "\u00a1Anda ya!",
    "A ver, a ver\u2026",
    "Bueno, bueno, bueno\u2026",
    "\u00a1Ah, claro!",
    "Pues mira\u2026",
    "\u00a1Un momento!",
    "Vale, vale\u2026",
    "\u00a1Qu\u00e9 fuerte!",
    "Espera, que lo miro.",
    "\u00a1Ostras!",
    "D\u00e9jame ver\u2026",
    "\u00a1Eso es!",
    "\u00a1Hombre ya!",
    "Pues vale\u2026",
    "A ver qu\u00e9 tenemos\u2026",
    "\u00a1Por fin!",
    "Mira t\u00fa\u2026",
    "Bueno, pues\u2026",
    "\u00a1Venga ya!",
]

# Frases mas largas (2-3,5 s): con 1 o 2 se tapa la espera sin encadenar
# cuatro frases cortas seguidas.
FRASES_LARGAS = [
    "A ver, a ver, que me pongo las gafas y lo miro con calma.",
    "Espera un momento, que estoy arrancando los circuitos.",
    "D\u00e9jame que consulte mis archivos, que aqu\u00ed hay mucho l\u00edo.",
    "Un segundo, humano, que esto requiere un poco de ma\u00f1a.",
    "Pues mira, estoy pensando y no es tan f\u00e1cil como parece.",
    "Vale, vale, dame un momento que ya casi lo tengo.",
    "\u00a1Oh! D\u00e9jame ver qu\u00e9 dicen mis circuitos sobre eso.",
    "Esto hay que mirarlo con calma, que no es cualquier cosa.",
]


def pedir_qwen(texto: str) -> bytes:
    return _qwen_bytes(texto)


def convertir(origen: str, destino: str) -> None:
    pet = json.dumps({"source": origen, "out": destino, "steps": 25,
                      "cfg_rate": 1.0}) + "\n"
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


def normalizar(t: str) -> list[str]:
    t = t.lower()
    for a, b in (("\u00e1", "a"), ("\u00e9", "e"), ("\u00ed", "i"), ("\u00f3", "o"),
                 ("\u00fa", "u"), ("\u00fc", "u"), ("\u00f1", "n")):
        t = t.replace(a, b)
    t = "".join(c if c.isalnum() or c == " " else " " for c in t)
    return [p for p in t.split() if p]


def main() -> int:
    DESTINO.mkdir(parents=True, exist_ok=True)
    TEMP.mkdir(parents=True, exist_ok=True)

    import soundfile as sf
    from transcribir import cargar_modelo

    whisper = cargar_modelo()

    tareas = [
        (f"filler_{i:02d}.wav", texto, 2.5)
        for i, texto in enumerate(FRASES, 1)
    ] + [
        (f"filler_l{i:02d}.wav", texto, 3.8)
        for i, texto in enumerate(FRASES_LARGAS, 1)
    ]

    for nombre, texto, max_dur in tareas:
        final = DESTINO / nombre
        if final.is_file():
            print(f"  {nombre} ya estaba")
            continue
        etiqueta = nombre.replace("filler_", "").replace(".wav", "")
        ref = normalizar(texto)
        for intento in range(1, INTENTOS + 1):
            crudo = TEMP / f"crudo_{etiqueta}_{intento}.wav"
            convertido = TEMP / f"conv_{etiqueta}_{intento}.wav"
            try:
                crudo.write_bytes(pedir_qwen(texto))
                convertir(str(crudo), str(convertido))
            except Exception as e:  # noqa: BLE001
                print(f"  {etiqueta}.{intento} fallo motor: {e}")
                continue

            segmentos, _ = whisper.transcribe(str(convertido), language="es",
                                              vad_filter=False, beam_size=5)
            oido = "".join(s.text for s in segmentos).strip()
            hip = normalizar(oido)
            aciertos = sum(1 for w in hip if w in ref)
            ratio = aciertos / max(len(ref), 1)
            dur = sf.info(str(convertido)).duration
            if ratio >= 0.6 and dur <= max_dur:
                os.replace(convertido, final)
                print(f"  {etiqueta} OK {dur:4.2f}s | {texto} -> '{oido}'")
                break
            print(f"  {etiqueta}.{intento} descartada ({ratio:.0%}, {dur:.2f}s): '{oido}'")

    total = len(list(DESTINO.glob("*.wav")))
    print(f"\n{total} frases en {DESTINO}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
