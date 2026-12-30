#!/usr/bin/env python
"""Banco de pruebas por WebSocket para local-voice-agent.

Simula N turnos de conversacion contra el servidor real (ASR + LLM + TTS) y
mide lo que se nota al hablar:

    .venv/bin/python tests/bench_ws.py --turnos 10 --barge-in 1

Metricas por turno:
  - asr: segundos desde enviar el audio hasta recibir "transcripcion".
  - 1er_sonido: segundos hasta el primer mensaje "audio" (relleno o real).
  - 1a_frase_real: segundos hasta el primer "audio" que NO es un relleno
    cacheado de assets/frases/.
  - huecos >300 ms: huecos simulados de reproduccion entre trozos de audio.
    Se asume que el cliente reproduce los rellenos al momento, suelta el primer
    real en cuanto llega y encadena el siguiente al terminar el anterior.
  - corte: 1 si la transcripcion se come palabras del final del texto que se
    envio (posible corte/endpointing demasiado agresivo).

Uso util:
    .venv/bin/python tests/bench_ws.py --turnos 10 --barge-in 1
    .venv/bin/python tests/bench_ws.py --turnos 10 --audios a.mp3 b.mp3
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import ssl
import subprocess
import sys
import time
import uuid
from pathlib import Path

import websockets

ROOT = Path(__file__).resolve().parents[1]
FRASES = ROOT / "assets" / "frases"
TEMP = ROOT / "temp" / "bench"

PREGUNTAS = [
    "Hola, ¿qué tal estás? Dime algo corto y gracioso.",
    "Cuéntame un chiste corto.",
    "Dame tres consejos rápidos para estudiar.",
    "¿Quién fue Isaac Newton? Resúmelo en dos frases.",
    "Cuéntame un dato curioso de los pulpos.",
    "¿Qué puedo cenar rápido? Dame dos ideas.",
    "Explica en tres frases qué es la fotosíntesis.",
    "Hazme una lista hablada de tres películas famosas.",
    "¿Por qué el cielo es azul? Respóndeme en dos frases.",
    "Despídete de mí con una frase divertida.",
]

PREGUNTA_LARGA = "Cuéntame una historia larga y divertida sobre un robot que quiere abrir puertas."


def _huella(datos: bytes) -> str:
    return hashlib.sha256(datos).hexdigest()


def _hashes_relleno() -> dict[str, str]:
    if not FRASES.is_dir():
        return {}
    return {_huella(p.read_bytes()): p.name for p in FRASES.glob("*.wav")}


def _normalizar(texto: str) -> list[str]:
    texto = texto.lower()
    for a, b in (("á", "a"), ("é", "e"), ("í", "i"), ("ó", "o"), ("ú", "u"),
                 ("ü", "u"), ("ñ", "n")):
        texto = texto.replace(a, b)
    texto = "".join(c if c.isalnum() or c == " " else " " for c in texto)
    return [p for p in texto.split() if p]


async def _generar_pregunta(texto: str, destino: Path, voz: str) -> None:
    import edge_tts

    destino.parent.mkdir(parents=True, exist_ok=True)
    comunicar = edge_tts.Communicate(texto, voz)
    await comunicar.save(str(destino))


async def _audio_de_pregunta(texto: str, voz: str) -> bytes:
    TEMP.mkdir(parents=True, exist_ok=True)
    nombre = f"pregunta_{hashlib.sha1(f'{voz}|{texto}'.encode()).hexdigest()[:10]}.mp3"
    ruta = TEMP / nombre
    if not ruta.is_file():
        await _generar_pregunta(texto, ruta, voz)
    return ruta.read_bytes()


def _duracion(datos: bytes, formato: str) -> float:
    TEMP.mkdir(parents=True, exist_ok=True)
    ruta = TEMP / f"dur_{uuid.uuid4().hex}.{formato or 'bin'}"
    ruta.write_bytes(datos)
    try:
        if formato == "wav":
            import soundfile as sf

            return float(sf.info(str(ruta)).duration)
        import av

        with av.open(str(ruta)) as contenedor:
            if contenedor.duration:
                return float(contenedor.duration / av.time_base)
    except Exception:  # noqa: BLE001 -- si no se puede medir, 0
        pass
    finally:
        ruta.unlink(missing_ok=True)
    return 0.0


async def _conectar(url: str):
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    if url.startswith("wss://"):
        return await websockets.connect(url, ssl=ctx, max_size=None)
    return await websockets.connect(url, max_size=None)


def _simular_reproduccion(eventos: list[dict], t_fin: float | None):
    """Simula el cliente: rellenos inmediatos; reales con 2 trozos o 1 de 2,5 s.

    Devuelve (huecos>300ms, max_hueco, primer_real_play_s).
    """
    rellenos: list[list[float]] = []
    buffer_reales: list[dict] = []
    real_play: list[list[float]] = []
    iniciado = False
    fin_real = 0.0

    def _soltar(t_inicio: float) -> None:
        nonlocal iniciado, fin_real
        iniciado = True
        recortados = []
        for a, b in rellenos:
            if a >= t_inicio:
                break
            recortados.append([a, min(b, t_inicio)])
        rellenos[:] = recortados
        fin = t_inicio
        for ev in buffer_reales:
            real_play.append([fin, fin + ev["dur"]])
            fin += ev["dur"]
        buffer_reales.clear()
        fin_real = fin

    for ev in eventos:
        if ev["origen"] == "relleno":
            if iniciado:
                continue
            fin_prev = rellenos[-1][1] if rellenos else None
            inicio = ev["t"] if fin_prev is None else max(ev["t"], fin_prev)
            rellenos.append([inicio, inicio + ev["dur"]])
        else:
            if not iniciado:
                buffer_reales.append(ev)
                duracion_ms = sum(e["dur"] for e in buffer_reales) * 1000
                if len(buffer_reales) >= 2 or duracion_ms >= 2500:
                    _soltar(ev["t"])
            else:
                inicio = max(ev["t"], fin_real)
                real_play.append([inicio, inicio + ev["dur"]])
                fin_real = inicio + ev["dur"]

    if buffer_reales:
        t = t_fin if t_fin is not None else eventos[-1]["t"]
        _soltar(t)

    segmentos = rellenos + real_play
    huecos = []
    for (_, b1), (a2, _) in zip(segmentos, segmentos[1:]):
        gap = a2 - b1
        if gap > 0.0:
            huecos.append(gap)
    grandes = [h for h in huecos if h > 0.300]
    primer_real_play = real_play[0][0] if real_play else None
    return grandes, max(huecos, default=0.0), primer_real_play


async def _turno(ws, audio: bytes, *, voz: str, modelo: str, esperado: str,
                 rellenos: dict[str, str], guardar: Path | None) -> dict:
    t0 = time.perf_counter()
    await ws.send(audio)
    t_transcripcion = None
    transcripcion = None
    textos: list[str] = []
    apariciones: list[float] = []
    eventos: list[dict] = []
    errores: list[str] = []
    t_fin = None

    while True:
        try:
            raw = await asyncio.wait_for(ws.recv(), timeout=180)
        except asyncio.TimeoutError:
            errores.append("timeout")
            break
        if isinstance(raw, bytes):
            continue
        m = json.loads(raw)
        tipo = m.get("tipo")
        ahora = time.perf_counter() - t0
        if tipo == "transcripcion":
            t_transcripcion = ahora
            transcripcion = m.get("texto") or ""
        elif tipo == "token":
            textos.append(m.get("texto") or "")
        elif tipo == "audio":
            datos = base64.b64decode(m.get("datos") or "")
            formato = m.get("formato") or "wav"
            relleno = rellenos.get(_huella(datos))
            origen = m.get("origen") or ("relleno" if relleno else "real")
            etiqueta = "relleno" if origen == "relleno" else "real"
            dur = _duracion(datos, formato)
            apariciones.append(ahora)
            eventos.append({"t": ahora, "dur": dur, "origen": etiqueta})
            if guardar is not None:
                guardar.mkdir(parents=True, exist_ok=True)
                sufijo = relleno or (f"real_{len(apariciones):02d}" if etiqueta == "real"
                                     else f"relleno_{len(apariciones):02d}")
                (guardar / f"{sufijo}.{formato}").write_bytes(datos)
        elif tipo == "error":
            errores.append(m.get("mensaje") or "error")
        elif tipo == "fin":
            t_fin = time.perf_counter() - t0
            break

    reales = [e["t"] for e in eventos if e["origen"] == "real"]
    huecos, max_hueco, primer_real_play = _simular_reproduccion(eventos, t_fin)
    ref = _normalizar(esperado)
    hip = _normalizar(transcripcion or "")
    # Posible corte: faltan las ultimas palabras relevantes de lo que se dijo.
    cola = ref[-2:] if ref else []
    corte = bool(cola) and any(w not in hip for w in cola)
    return {
        "asr": t_transcripcion,
        "transcripcion": transcripcion,
        "texto": "".join(textos),
        "primer_sonido": apariciones[0] if apariciones else None,
        "primera_frase_real": reales[0] if reales else None,
        "primera_frase_real_play": primer_real_play,
        "huecos_300": len(huecos),
        "max_hueco": max_hueco,
        "fin": t_fin,
        "chunks": len(apariciones),
        "corte": int(corte),
        "errores": errores,
        "eventos": eventos,
    }


async def _barge_in(ws, audio: bytes, *, voz: str, modelo: str, rellenos: dict[str, str]) -> dict:
    """Lanza un turno, espera al primer audio real y manda "cancelar"."""
    t0 = time.perf_counter()
    await ws.send(audio)
    primer_real = None
    audio_tras_cancelar = 0
    cancelado = False
    t_cancelar = None
    t_fin = None
    while True:
        try:
            raw = await asyncio.wait_for(ws.recv(), timeout=180)
        except asyncio.TimeoutError:
            break
        if isinstance(raw, bytes):
            continue
        m = json.loads(raw)
        tipo = m.get("tipo")
        if tipo == "audio" and not cancelado:
            datos = base64.b64decode(m.get("datos") or "")
            origen = m.get("origen")
            es_real = (origen == "real") if origen else (_huella(datos) not in rellenos)
            if es_real:
                primer_real = time.perf_counter() - t0
                cancelado = True
                t_cancelar = time.perf_counter()
                await ws.send(json.dumps({"tipo": "cancelar"}))
        elif tipo == "audio" and cancelado:
            audio_tras_cancelar += 1
        elif tipo == "fin" and cancelado:
            t_fin = time.perf_counter()
            break
    return {
        "primer_real": primer_real,
        "cancel_a_fin_ms": ((t_fin - t_cancelar) * 1000) if t_fin and t_cancelar else None,
        "audio_tras_cancelar": audio_tras_cancelar,
    }


def _fmt(valor, nd=2) -> str:
    if valor is None:
        return "-"
    return f"{valor:.{nd}f}"


async def main() -> int:
    ap = argparse.ArgumentParser(description="Banco de pruebas WebSocket del asistente.")
    ap.add_argument("--url", default="wss://127.0.0.1:8899/ws")
    ap.add_argument("--turnos", type=int, default=10)
    ap.add_argument("--voz", default="voz")
    ap.add_argument("--modelo", default="")
    ap.add_argument("--audios", nargs="*", default=None,
                    help="Audios de entrada (si faltan, genera preguntas con edge-tts).")
    ap.add_argument("--barge-in", type=int, default=0, help="Intentos de barge-in (0 = no).")
    ap.add_argument("--guardar", action="store_true", help="Guarda audios en temp/bench/.")
    ap.add_argument("--json", default="", help="Ruta para guardar el resultado JSON.")
    args = ap.parse_args()

    rellenos = _hashes_relleno()
    audios: list[tuple[bytes, str]] = []
    if args.audios:
        for ruta in args.audios:
            p = Path(ruta)
            audios.append((p.read_bytes(), p.stem.replace("_", " ")))
    else:
        for i in range(args.turnos):
            texto = PREGUNTAS[i % len(PREGUNTAS)]
            audios.append((await _audio_de_pregunta(texto, "es-ES-AlvaroNeural"), texto))
    if args.turnos and len(audios) < args.turnos:
        audios = [audios[i % len(audios)] for i in range(args.turnos)]
    if args.turnos:
        audios = audios[: args.turnos]

    ws = await _conectar(args.url)
    try:
        config: dict = {"tipo": "config", "voz": args.voz}
        if args.modelo:
            config["modelo"] = args.modelo
        await ws.send(json.dumps(config))
        eco = json.loads(await asyncio.wait_for(ws.recv(), timeout=10))
        print(f"config: voz={eco.get('voz')} modelo={eco.get('modelo')}")

        filas = []
        for i, (audio, esperado) in enumerate(audios, 1):
            guardar = TEMP / f"audio_turno_{i:02d}" if args.guardar else None
            r = await _turno(ws, audio, voz=args.voz, modelo=args.modelo,
                             esperado=esperado, rellenos=rellenos, guardar=guardar)
            filas.append(r)
            print(f"  turno {i:02d}: {r['transcripcion']!r}")

        print()
        print("turno | asr_s | 1er_sonido_s | 1a_frase_real_s | 1a_real_play_s | huecos>300ms | max_hueco_s | fin_s | chunks | corte")
        print("------+-------+--------------+-----------------+----------------+--------------+-------------+-------+--------+------")
        for i, r in enumerate(filas, 1):
            print(f"{i:5d} | {_fmt(r.get('asr')):>5} | {_fmt(r['primer_sonido']):>12} | "
                  f"{_fmt(r['primera_frase_real']):>15} | {_fmt(r['primera_frase_real_play']):>14} | "
                  f"{r['huecos_300']:>12d} | {_fmt(r['max_hueco']):>11} | {_fmt(r['fin']):>5} | "
                  f"{r['chunks']:>6d} | {r['corte']:>5d}")

        if args.barge_in:
            print("\n== barge-in (lado servidor) ==")
            for k in range(args.barge_in):
                audio = await _audio_de_pregunta(PREGUNTA_LARGA, "es-ES-AlvaroNeural")
                r = await _barge_in(ws, audio, voz=args.voz, modelo=args.modelo, rellenos=rellenos)
                print(f"  intento {k + 1}: primer_real={_fmt(r['primer_real'])}s "
                      f"cancel_a_fin={_fmt(r['cancel_a_fin_ms'], 1)} ms "
                      f"audios_tras_cancelar={r['audio_tras_cancelar']}")

        if args.json:
            Path(args.json).write_text(json.dumps(filas, indent=2, ensure_ascii=False), encoding="utf-8")
            print(f"\nJSON: {args.json}")
    finally:
        await ws.close()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
