#!/usr/bin/env python
"""
hablar.py -- Voz neuronal es-ES de Claptrap (edge-tts + pygame). Coste 0 EUR.

Uso:
    python hablar.py "Hola, soy Claptrap"
    python hablar.py --voz es-ES-ElviraNeural "Mensaje"
    python hablar.py --pitch +40Hz --rate +12% "Con mas tono de robot"
    python hablar.py --dispositivo "Auriculares (Baseus Bowie MC1 Pro)" "Texto"
    python hablar.py --listar-dispositivos
    python hablar.py --file respuesta.txt
    python hablar.py --guardar salida.mp3 "Solo genera el mp3, no lo reproduce"

Importable:
    from hablar import sintetizar, reproducir, decir
"""

import argparse
import asyncio
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

# Cargamos .env si existe, para que las variables CLAPTRAP_* (voz, tono,
# dispositivo de audio...) apliquen tambien al ejecutar el script a mano.
RAIZ = Path(__file__).resolve().parents[1]
try:
    from dotenv import load_dotenv

    # Sin override: si systemd ya paso las variables, mandan las del proceso.
    load_dotenv(RAIZ / ".env")
except Exception:  # noqa: BLE001,S110 -- el .env es opcional
    pass

# --- Configuracion por defecto (se puede sobreescribir con variables de entorno) ---
VOZ_POR_DEFECTO = os.environ.get("CLAPTRAP_VOICE", "es-ES-AlvaroNeural")
RATE_POR_DEFECTO = os.environ.get("CLAPTRAP_RATE", "+8%")
VOLUMEN_POR_DEFECTO = os.environ.get("CLAPTRAP_VOLUME", "+0%")
PITCH_POR_DEFECTO = os.environ.get("CLAPTRAP_PITCH", "+0Hz")
# Si se deja vacio, pygame usa el dispositivo de audio por defecto del sistema.
DISPOSITIVO_POR_DEFECTO = os.environ.get("CLAPTRAP_AUDIO_DEVICE", "").strip() or None

# --- Conversion a la voz de Claptrap (Seed-VC en un servidor local) ---
BASE = RAIZ
VC_HOST = os.environ.get("CLAPTRAP_VC_HOST", "127.0.0.1")
VC_PORT = int(os.environ.get("CLAPTRAP_VC_PORT", "8757"))
VC_ACTIVO = os.environ.get("CLAPTRAP_VC", "0").strip().lower() not in ("", "0", "false", "no")
# Se mandan en cada peticion: asi no dependemos de como arrancase el servidor.
VC_STEPS = int(os.environ.get("CLAPTRAP_VC_STEPS", "220"))
VC_CFGRATE = float(os.environ.get("CLAPTRAP_VC_CFGRATE", "0.7"))

# --- Voz de Claptrap con F5-TTS afinado (mucho mas rapido que Seed-VC) ---
# Si esta activo y el servidor responde, se usa F5 directo desde el texto:
# nos ahorramos edge-tts Y la conversion (RTF ~0,25 frente a ~1,0).
F5_HOST = os.environ.get("CLAPTRAP_F5_HOST", "127.0.0.1")
F5_PORT = int(os.environ.get("CLAPTRAP_F5_PORT", "8760"))
F5_ACTIVO = os.environ.get("CLAPTRAP_F5", "0").strip().lower() not in ("", "0", "false", "no")
F5_PASOS = int(os.environ.get("CLAPTRAP_F5_STEPS", "32"))


def _pedir_servidor(mp3: str, out: str, timeout: float = 900.0) -> dict:
    pet = (json.dumps({
        "source": str(mp3),
        "out": str(out),
        "steps": VC_STEPS,
        "cfg_rate": VC_CFGRATE,
    }) + "\n").encode("utf-8")
    with socket.create_connection((VC_HOST, VC_PORT), timeout=10) as s:
        s.settimeout(timeout)  # el servidor puede tardar en cargar el modelo (1a vez)
        s.sendall(pet)
        datos = b""
        while not datos.endswith(b"\n"):
            trozo = s.recv(4096)
            if not trozo:
                break
            datos += trozo
    return json.loads(datos.decode("utf-8").strip() or "{}")


def _arrancar_servidor() -> bool:
    """Lanza el servidor de voz (entorno .venv-vc) si no esta escuchando."""
    if os.name == "nt":
        exe = BASE / ".venv-vc" / "Scripts" / "python.exe"
    else:
        exe = BASE / ".venv-vc" / "bin" / "python"
    srv = BASE / "tts" / "vc_server.py"
    if not exe.exists() or not srv.exists():
        return False
    subprocess.Popen([str(exe), str(srv)],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                     cwd=str(BASE))
    for _ in range(120):  # hasta 2 min cargando el modelo
        time.sleep(1)
        try:
            with socket.create_connection((VC_HOST, VC_PORT), timeout=2):
                return True
        except OSError:
            continue
    return False


def convertir_claptrap(mp3: str) -> str:
    """Convierte un audio a la voz de Claptrap via el servidor local. Devuelve un .wav."""
    # Nombre UNICO por llamada: el servidor escribe en este fichero y varias
    # frases pueden ir en paralelo; con un nombre fijo se pisaban.
    destino = str(Path(tempfile.gettempdir()) / f"claptrap_vc_{os.getpid()}_{uuid.uuid4().hex[:8]}.wav")
    try:
        resp = _pedir_servidor(mp3, destino)
    except OSError:
        if _arrancar_servidor():
            resp = _pedir_servidor(mp3, destino)
        else:
            raise RuntimeError("servidor de voz no disponible")
    if not resp.get("ok") or not os.path.exists(destino):
        raise RuntimeError(resp.get("error", "conversion de voz fallida"))
    return destino

def f5_disponible(timeout: float = 2.0) -> bool:
    """True si el servidor F5-TTS afinado responde en su puerto."""
    if not F5_ACTIVO:
        return False
    try:
        with socket.create_connection((F5_HOST, F5_PORT), timeout=timeout):
            return True
    except OSError:
        return False


def sintetizar_f5(texto: str, destino: str | None = None,
                  pasos: int | None = None, timeout: float = 180.0) -> str:
    """Genera la voz de Claptrap con F5-TTS y devuelve la ruta del WAV.

    Sustituye a la pareja edge-tts + Seed-VC: una sola llamada, ~20 veces mas
    rapida y con la voz afinada con las lineas del juego.
    """
    import urllib.request

    limpio = preparar_texto(texto)
    if not limpio:
        raise ValueError("texto vacio")
    if destino is None:
        destino = str(Path(tempfile.gettempdir()) / f"claptrap_f5_{os.getpid()}.wav")
    cuerpo = json.dumps({"texto": limpio, "pasos": pasos or F5_PASOS}).encode("utf-8")
    peticion = urllib.request.Request(
        f"http://{F5_HOST}:{F5_PORT}/tts",
        data=cuerpo,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(peticion, timeout=timeout) as respuesta:
        audio = respuesta.read()
    Path(destino).write_bytes(audio)
    return destino


# Voces es-ES recomendadas de edge-tts:
#   es-ES-AlvaroNeural  (hombre)
#   es-ES-ElviraNeural  (mujer)
VOCES_ES = ("es-ES-AlvaroNeural", "es-ES-ElviraNeural")

# --- Limpieza del texto antes de sintetizar -------------------------------
# edge-tts mete una PAUSA en cada coma. Con repeticiones tipo "bueno, bueno,
# bueno" eso suena a tartamudeo con silencios. Quitamos la coma y dejamos las
# palabras seguidas ("bueno bueno bueno"), que es como lo diria Claptrap.
_REPETICION_CON_COMAS = re.compile(
    r"\b([\wÃƒÂ¡ÃƒÂ©ÃƒÂ­ÃƒÂ³ÃƒÂºÃƒÂ¼ÃƒÂ±ÃƒÂÃƒâ€°ÃƒÂÃƒâ€œÃƒÅ¡ÃƒÅ“Ãƒâ€˜]+)\b(?:\s*,\s*\1\b)+", re.UNICODE | re.IGNORECASE)

# --- Markdown: si no se limpia, la voz lee "asterisco asterisco" ---
_RE_BLOQUE_CODIGO = re.compile(r"```.*?```", re.DOTALL)
_RE_CODIGO = re.compile(r"`([^`]*)`")
_RE_IMAGEN = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_RE_ENLACE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_RE_TABLA_SEP = re.compile(r"^[ \t]*\|?[ \t:|-]{4,}\|?[ \t]*$", re.MULTILINE)
_RE_ENCABEZADO = re.compile(r"^\s{0,3}#{1,6}\s*", re.MULTILINE)
_RE_CITA = re.compile(r"^\s{0,3}>\s?", re.MULTILINE)
_RE_VINETA = re.compile(r"^\s*[-*+]\s+", re.MULTILINE)
_RE_NEGRITA = re.compile(r"(\*\*|__)(.+?)\1", re.DOTALL)
_RE_CURSIVA = re.compile(r"(?<![\w*])\*(?!\s)([^*\n]+?)(?<!\s)\*(?![\w*])")
_RE_SUBRAYADO = re.compile(r"(?<![\w_])_(?!\s)([^_\n]+?)(?<!\s)_(?![\w_])")
_RE_URL = re.compile(r"https?://\S+")
_RE_SIMBOLOS = re.compile(r"[*_#>`|~]")


def preparar_texto(texto: str) -> str:
    """Normaliza el texto para que la voz no lea simbolos ni haga pausas raras."""
    limpio = texto or ""
    # 1) Markdown fuera: bloques de codigo, codigo, enlaces, tablas, vinetas...
    limpio = _RE_BLOQUE_CODIGO.sub(" ", limpio)
    limpio = _RE_IMAGEN.sub(r"\1", limpio)
    limpio = _RE_ENLACE.sub(r"\1", limpio)
    limpio = _RE_CODIGO.sub(r"\1", limpio)
    limpio = _RE_TABLA_SEP.sub("", limpio)
    limpio = _RE_ENCABEZADO.sub("", limpio)
    limpio = _RE_CITA.sub("", limpio)
    limpio = _RE_VINETA.sub("", limpio)
    limpio = _RE_NEGRITA.sub(r"\2", limpio)
    limpio = _RE_CURSIVA.sub(r"\1", limpio)
    limpio = _RE_SUBRAYADO.sub(r"\1", limpio)
    limpio = _RE_URL.sub(" el enlace ", limpio)
    limpio = _RE_SIMBOLOS.sub(" ", limpio)
    # 2) Repeticiones con comas ("bueno, bueno, bueno" -> "bueno bueno bueno")
    limpio = _REPETICION_CON_COMAS.sub(
        lambda m: re.sub(r"\s*,\s*", " ", m.group(0)), limpio)
    # 3) Espacios y comas duplicadas que sobran
    limpio = re.sub(r"\s*,\s*,\s*", ", ", limpio)
    limpio = re.sub(r"[ \t]{2,}", " ", limpio)
    return limpio.strip()


def sintetizar(texto: str, destino: str, voz: str = VOZ_POR_DEFECTO,
               rate: str = RATE_POR_DEFECTO, volume: str = VOLUMEN_POR_DEFECTO,
               pitch: str = PITCH_POR_DEFECTO) -> str:
    """Genera un MP3 con edge-tts y devuelve la ruta.

    `pitch` es una cadena como '+40Hz' / '-20Hz' (edge-tts 7.x lo soporta)."""
    import edge_tts

    texto = preparar_texto(texto)

    async def _gen(out: str) -> None:
        communicate = edge_tts.Communicate(
            texto, voz, rate=rate, volume=volume, pitch=pitch
        )
        await communicate.save(out)

    destino = str(destino)
    asyncio.run(_gen(destino))
    return destino


def listar_dispositivos() -> list[str]:
    """Devuelve los nombres de las salidas de audio que ve SDL/pygame."""
    import pygame
    import pygame._sdl2.audio as _audio

    pygame.mixer.init()  # hace falta tener el audio inicializado para listar
    try:
        return list(_audio.get_audio_device_names(False))
    finally:
        pygame.mixer.quit()


def reproducir(mp3: str, dispositivo: str | None = None) -> None:
    """Reproduce un fichero de audio con pygame (sin necesidad de ffmpeg).

    Si `dispositivo` es un nombre valido de salida SDL, reproduce por ahi;
    si no, usa el dispositivo por defecto del sistema."""
    import pygame

    if dispositivo:
        try:
            pygame.mixer.quit()
            pygame.mixer.init(devicename=dispositivo)
        except Exception:  # noqa: BLE001 -- si el nombre falla, tiramos del defecto
            pygame.mixer.quit()
            pygame.mixer.init()
    else:
        pygame.mixer.init()
    try:
        pygame.mixer.music.load(str(mp3))
        pygame.mixer.music.play()
        reloj = pygame.time.Clock()
        while pygame.mixer.music.get_busy():
            reloj.tick(15)
    finally:
        pygame.mixer.music.stop()
        pygame.mixer.quit()


def decir(texto: str, voz: str = VOZ_POR_DEFECTO, rate: str = RATE_POR_DEFECTO,
          guardar_en: str | None = None, pitch: str = PITCH_POR_DEFECTO,
          volumen: str = VOLUMEN_POR_DEFECTO,
          dispositivo: str | None = None, convertir: bool | None = None) -> str:
    """Sintetiza, (opcionalmente) convierte a la voz de Claptrap y reproduce.
    Devuelve la ruta del audio final (mp3 normal, o wav convertido)."""
    quiere_clonada = VC_ACTIVO if convertir is None else convertir

    # Camino rapido: F5-TTS afinado (una sola llamada, ~20x mas rapido).
    if quiere_clonada and f5_disponible():
        destino = (str(Path(guardar_en).with_suffix(".wav")) if guardar_en else
                   str(Path(tempfile.gettempdir()) / f"claptrap_f5_{os.getpid()}.wav"))
        try:
            final_f5 = sintetizar_f5(texto, destino)
            if not guardar_en:
                reproducir(final_f5, dispositivo=dispositivo)
            return final_f5
        except Exception as e:  # noqa: BLE001 -- si F5 falla, tiramos de siempre
            print(f"[f5] aviso: fallo F5 ({e}); uso edge-tts + Seed-VC.",
                  file=sys.stderr)

    tmp = Path(tempfile.gettempdir()) / f"claptrap_{os.getpid()}.mp3"
    origen = str(guardar_en) if guardar_en else str(tmp)
    mp3 = sintetizar(texto, origen, voz=voz, rate=rate, volume=volumen, pitch=pitch)

    aplica_vc = quiere_clonada
    final = mp3
    if aplica_vc:
        try:
            final = convertir_claptrap(mp3)
        except Exception as e:  # noqa: BLE001
            print(f"[vc] aviso: no se pudo convertir a Claptrap ({e}); uso la voz normal.",
                  file=sys.stderr)

    if not guardar_en:
        reproducir(final, dispositivo=dispositivo)
    return final


def _texto_desde_args(args) -> str:
    if args.texto:
        return " ".join(args.texto)
    if args.file:
        return Path(args.file).read_text(encoding="utf-8")
    return ""


def main() -> int:
    ap = argparse.ArgumentParser(description="Claptrap habla por los altavoces.")
    ap.add_argument("texto", nargs="*", help="Texto a decir.")
    ap.add_argument("--voz", default=VOZ_POR_DEFECTO,
                    help=f"Voz edge-tts (ej: {', '.join(VOCES_ES)}).")
    ap.add_argument("--rate", default=RATE_POR_DEFECTO, help="Velocidad, ej: +10%%.")
    ap.add_argument("--pitch", default=PITCH_POR_DEFECTO,
                    help="Tono en Hz, ej: +40Hz (mas agudo) o -20Hz (mas grave).")
    ap.add_argument("--volumen", default=VOLUMEN_POR_DEFECTO,
                    help="Volumen, ej: +20%%.")
    ap.add_argument("--dispositivo", default=DISPOSITIVO_POR_DEFECTO,
                    help="Nombre de la salida de audio (ver --listar-dispositivos).")
    ap.add_argument("--listar-dispositivos", action="store_true",
                    help="Muestra las salidas de audio disponibles y sale.")
    ap.add_argument("--file", help="Leer el texto de un fichero.")
    ap.add_argument("--guardar", help="Guardar el MP3 en esta ruta en vez de reproducir.")
    ap.add_argument("--no-vc", action="store_true",
                    help="No convertir a la voz de Claptrap (usar la voz TTS normal).")
    args = ap.parse_args()

    if args.listar_dispositivos:
        for i, d in enumerate(listar_dispositivos(), 1):
            print(f"{i}. {d}")
        return 0

    texto = _texto_desde_args(args).strip()
    if not texto:
        ap.print_help()
        return 1

    mp3 = decir(texto, voz=args.voz, rate=args.rate, guardar_en=args.guardar,
                pitch=args.pitch, volumen=args.volumen,
                dispositivo=args.dispositivo, convertir=(not args.no_vc))
    resumen = texto if len(texto) <= 70 else texto[:67] + "..."
    destino = f" [-> {args.dispositivo}]" if args.dispositivo and not args.guardar else ""
    print(f"[voz] {resumen}  ->  {mp3}{destino}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
