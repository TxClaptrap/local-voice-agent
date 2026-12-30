"""Motores de la webapp de voz: ASR, LLM y TTS.

El servidor no sabe que hay detras de cada funcion: aqui se encapsula Whisper
(transcribir.py), OpenRouter en streaming (SSE) y edge-tts + voz clonada
(hablar.py). Para cambiar de motor en otro equipo (por ejemplo un Mac) basta
con reescribir estas cuatro funciones manteniendo las firmas.

Nada de rutas absolutas: todo cuelga de la raiz del proyecto (RAIZ).
"""

from __future__ import annotations

import asyncio
import importlib
import json
import logging
import os
import shutil
import sys
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

log = logging.getLogger("voicechat")


class ErrorMotor(RuntimeError):
    """Fallo controlado de un motor, con mensaje ya listo para el humano."""


# ---------------------------------------------------------------------------
#  Rutas, ajustes y catalogos
# ---------------------------------------------------------------------------

# server/motor.py -> raiz del repo
def _raiz() -> Path:
    valor = os.environ.get("CLAPTRAP_ROOT", "").strip()
    return Path(valor).expanduser().resolve() if valor else Path(__file__).resolve().parents[1]


RAIZ = _raiz()
CARPETA_WEB = Path(__file__).resolve().parent / "web"
CARPETA_TEMP = RAIZ / "temp" / "voicechat"

VOCES = (
    {
        "id": "rapida",
        "nombre": "Rapida (edge-tts)",
        "aviso": "",
    },
    {
        "id": "voz",
        "nombre": "Voz entrenada (clonada)",
        "aviso": "Qwen3-TTS afinado con 2,8 h de voz + Seed-VC: su timbre y su diccion.",
    },
)
VOCES_IDS = tuple(v["id"] for v in VOCES)

# Alias de compatibilidad: clientes con la eleccion antigua guardada.
ALIAS_VOZ = {"claptrap": "voz"}

# Servidor TTS de Qwen3-TTS (corre en WSL con el modelo cargado).
QWEN_URL_POR_DEFECTO = "http://127.0.0.1:8760"
CARPETA_FRASES = RAIZ / "assets" / "frases"

PROMPT_POR_DEFECTO = (
    "Eres el asistente del usuario, hablando por voz. Responde en "
    "espanol de Espana, en dos o tres frases cortas y directas, con humor. "
    "Nada de listas, markdown ni emojis: el texto se convierte en voz."
)


@dataclass(frozen=True)
class Ajustes:
    """Configuracion leida del entorno (y del .env) una sola vez."""

    raiz: Path
    clave_openrouter: str
    url_openrouter: str
    modelo_defecto: str
    modelo_gratis: str
    voz_edge: str
    prompt: str
    timeout_http: float
    turnos_historial: int

    @property
    def modelos(self) -> list[dict[str, str]]:
        """Modelos que ofrece el selector de la web."""
        return [
            {"id": self.modelo_defecto, "nombre": self.modelo_defecto},
            {"id": self.modelo_gratis, "nombre": self.modelo_gratis},
        ]


_env_cargado = False


def _cargar_env() -> None:
    """Carga el .env del repo sin pisar lo que ya venga del entorno."""
    global _env_cargado
    if _env_cargado:
        return
    _env_cargado = True
    archivo = RAIZ / ".env"
    if not archivo.is_file():
        return
    try:
        from dotenv import load_dotenv
    except ImportError:
        for linea in archivo.read_text(encoding="utf-8", errors="replace").splitlines():
            limpia = linea.strip()
            if not limpia or limpia.startswith("#") or "=" not in limpia:
                continue
            clave, _, valor = limpia.partition("=")
            os.environ.setdefault(clave.strip(), valor.strip().strip('"').strip("'"))
        return
    load_dotenv(archivo)


def _texto(nombre: str, defecto: str = "") -> str:
    return os.environ.get(nombre, defecto).strip()


def _decimal(nombre: str, defecto: float) -> float:
    try:
        return float(_texto(nombre, str(defecto)))
    except ValueError:
        return defecto


def _entero(nombre: str, defecto: int) -> int:
    try:
        return int(_texto(nombre, str(defecto)))
    except ValueError:
        return defecto


@lru_cache(maxsize=1)
def ajustes() -> Ajustes:
    """Ajustes del motor, con los mismos nombres de variable que usa el bot."""
    _cargar_env()
    return Ajustes(
        raiz=RAIZ,
        clave_openrouter=_texto("OPENROUTER_API_KEY"),
        url_openrouter=_texto(
            "CLAPTRAP_OPENROUTER_URL",
            "https://openrouter.ai/api/v1/chat/completions",
        ),
        modelo_defecto=_texto(
            "CLAPTRAP_OPENROUTER_MODEL", "deepseek/deepseek-v4.1-flash-1214"
        ),
        modelo_gratis=_texto(
            "CLAPTRAP_OPENROUTER_FREE_MODEL", "deepseek/deepseek-v4.1-flash:free"
        ),
        voz_edge=_texto("CLAPTRAP_VOICE", "es-ES-AlvaroNeural"),
        prompt=_texto("CLAPTRAP_VOICECHAT_PROMPT", PROMPT_POR_DEFECTO),
        timeout_http=_decimal("CLAPTRAP_HTTP_TIMEOUT", 180.0),
        turnos_historial=_entero("CLAPTRAP_VOICECHAT_TURNOS", 10),
    )


def limpiar_temporales(horas: int = 24) -> int:
    """Borra restos de sesiones viejas (procesos cerrados a la brava)."""
    if not CARPETA_TEMP.is_dir():
        return 0
    limite = time.time() - horas * 3600
    borrados = 0
    for ruta in CARPETA_TEMP.iterdir():
        try:
            if ruta.stat().st_mtime >= limite:
                continue
            if ruta.is_dir():
                shutil.rmtree(ruta, ignore_errors=True)
            else:
                ruta.unlink(missing_ok=True)
            borrados += 1
        except OSError:
            continue
    return borrados


_RUTAS_MODULOS = {
    "transcribir": RAIZ / "asr",
    "hablar": RAIZ / "cli",
}


def _importar(nombre: str):
    """Importa un modulo del proyecto (raiz, asr/ o cli/) sin ensuciar sys.path."""
    for carpeta in (_RUTAS_MODULOS.get(nombre), RAIZ):
        if carpeta is None:
            continue
        ruta = str(carpeta)
        if ruta not in sys.path:
            sys.path.insert(0, ruta)
    return importlib.import_module(nombre)


# ---------------------------------------------------------------------------
#  ASR: de un audio del navegador a texto
# ---------------------------------------------------------------------------

def _a_wav(origen: Path, destino: Path | None = None) -> Path:
    """Normaliza cualquier audio a WAV 16 kHz mono con PyAV.

    Los webm que graba MediaRecorder no llevan cabecera de duracion y eso a
    veces descoloca al decodificador; pasarlos por aqui es barato y seguro.
    """
    import av
    from av.audio.resampler import AudioResampler

    if destino is None:
        CARPETA_TEMP.mkdir(parents=True, exist_ok=True)
        destino = CARPETA_TEMP / f"asr_{uuid.uuid4().hex}.wav"

    muestras = 0
    with av.open(str(origen)) as entrada:
        flujo = next((s for s in entrada.streams if s.type == "audio"), None)
        if flujo is None:
            raise ErrorMotor("El audio no trae ninguna pista de sonido.")
        remuestreador = AudioResampler(format="s16", layout="mono", rate=16000)
        with av.open(str(destino), mode="w", format="wav") as salida:
            pista = salida.add_stream("pcm_s16le", rate=16000, layout="mono")
            for cuadro in entrada.decode(flujo):
                for trozo in remuestreador.resample(cuadro):
                    muestras += trozo.samples
                    for paquete in pista.encode(trozo):
                        salida.mux(paquete)
            for trozo in remuestreador.resample(None):
                muestras += trozo.samples
                for paquete in pista.encode(trozo):
                    salida.mux(paquete)

    if muestras <= 0:
        raise ErrorMotor("El audio esta vacio: no hay ni medio segundo de voz.")
    return destino


def _transcribir_sync(ruta: Path, idioma: str | None, rapido: bool = False) -> str:
    modulo = _importar("transcribir")
    preparado = ruta
    try:
        preparado = _a_wav(ruta)
    except ErrorMotor:
        raise
    except Exception as e:  # noqa: BLE001 -- mejor intentarlo tal cual
        log.warning("normalizacion de audio fallida (%s); voy con el original", e)
    try:
        opciones: dict[str, object] = {"idioma": idioma} if idioma else {}
        if rapido:
            opciones["rapido"] = True
        texto = modulo.transcribir(str(preparado), **opciones)
    finally:
        if preparado != ruta:
            preparado.unlink(missing_ok=True)
    return (texto or "").strip()


_ALUCINACIONES = (
    "suscribete al canal",
    "suscribirte al canal",
    "no olvides suscribirte",
    "dale like y suscribete",
    "dale like y suscribirte",
    "gracias por ver el video",
    "gracias por ver este video",
    "subtitulos realizados por",
    "subtitulos hechos por",
    "subtitulos por",
)

_ALUCINACIONES_EXACTAS = {
    "suscribete",
    "suscribirte",
    "suscribete al canal",
    "suscribirte al canal",
}


def _normalizar_texto(texto: str) -> str:
    t = (texto or "").lower()
    for a, b in (
        ("\u00e1", "a"), ("\u00e9", "e"), ("\u00ed", "i"), ("\u00f3", "o"),
        ("\u00fa", "u"), ("\u00fc", "u"), ("\u00f1", "n"),
    ):
        t = t.replace(a, b)
    t = "".join(c if c.isalnum() else " " for c in t)
    return " ".join(t.split())


def es_alucinacion(texto: str) -> bool:
    """Frases tipicas que Whisper inventa con risas, toses o silencio."""
    norm = _normalizar_texto(texto)
    if not norm:
        return False
    if norm in _ALUCINACIONES_EXACTAS:
        return True
    for frase in _ALUCINACIONES:
        if norm == frase or norm.startswith(frase):
            return True
    return False


async def transcribir_audio(ruta: Path, idioma: str | None = None,
                            rapido: bool = False) -> str:
    """Transcribe un audio sin bloquear el bucle de eventos.

    `rapido=True` usa beam 1; es para el endpointing parcial, no para la
    transcripcion final del turno. Whisper no recorta con su VAD interno para
    no comerse mitades de frase; las alucinaciones tipicas se descartan.
    """
    if not ruta.is_file() or ruta.stat().st_size < 1024:
        raise ErrorMotor("El audio ha llegado vacio o demasiado corto.")
    try:
        texto = await asyncio.to_thread(_transcribir_sync, ruta, idioma, rapido)
    except ErrorMotor:
        raise
    except Exception as e:
        raise ErrorMotor(
            f"No he podido transcribir el audio ({type(e).__name__})."
        ) from e
    if es_alucinacion(texto):
        log.info("alucinacion de Whisper descartada: %r", texto)
        return ""
    return texto


# ---------------------------------------------------------------------------
#  LLM: OpenRouter en streaming (SSE)
# ---------------------------------------------------------------------------

async def responder(
    mensajes: list[dict[str, str]],
    modelo: str,
    max_tokens: int | None = None,
) -> AsyncIterator[str]:
    """Pide la respuesta al modelo y va soltando trozos de texto segun llegan."""
    import httpx

    a = ajustes()
    if not a.clave_openrouter:
        raise ErrorMotor(
            "Falta OPENROUTER_API_KEY en el .env: sin clave el modelo no puede responder."
        )
    if not modelo:
        raise ErrorMotor("No hay ningun modelo seleccionado.")

    payload: dict[str, object] = {
        "model": modelo,
        "messages": mensajes,
        "stream": True,
        # Los modelos de razonamiento escupen primero su monologo interno: no lo
        # queremos ni en pantalla ni en voz, asi que OpenRouter lo excluye.
        "reasoning": {"exclude": True},
    }
    if max_tokens:
        payload["max_tokens"] = max_tokens
    cabeceras = {
        "Authorization": f"Bearer {a.clave_openrouter}",
        "Content-Type": "application/json",
        "X-Title": "Asistente de voz",
    }
    tiempo = httpx.Timeout(a.timeout_http, connect=20.0)

    try:
        async with httpx.AsyncClient(timeout=tiempo) as cliente, cliente.stream(
            "POST", a.url_openrouter, json=payload, headers=cabeceras
        ) as respuesta:
            if respuesta.status_code != 200:
                cuerpo = (await respuesta.aread()).decode("utf-8", "replace")
                raise ErrorMotor(
                    f"El modelo respondio {respuesta.status_code}: "
                    f"{cuerpo[:200].strip() or 'sin detalle'}"
                )
            async for linea in respuesta.aiter_lines():
                if not linea.startswith("data:"):
                    continue
                crudo = linea[5:].strip()
                if not crudo:
                    continue
                if crudo == "[DONE]":
                    break
                try:
                    datos = json.loads(crudo)
                except ValueError:
                    continue
                if not isinstance(datos, dict):
                    continue
                error = datos.get("error")
                if error:
                    detalle = error.get("message") if isinstance(error, dict) else error
                    raise ErrorMotor(f"OpenRouter dice: {detalle}")
                for opcion in datos.get("choices") or []:
                    delta = opcion.get("delta") or {}
                    trozo = delta.get("content")
                    if trozo:
                        yield trozo
    except httpx.HTTPError as e:
        raise ErrorMotor(
            f"No puedo hablar con OpenRouter ({type(e).__name__})."
        ) from e


# ---------------------------------------------------------------------------
#  TTS: frase corta -> bytes listos para el navegador
# ---------------------------------------------------------------------------

def _qwen_url() -> str:
    return _texto("CLAPTRAP_QWEN_URL", QWEN_URL_POR_DEFECTO).rstrip("/")


def _qwen_backend() -> str:
    return _texto("CLAPTRAP_QWEN_BACKEND", "vllm").lower()


def _qwen_ruta_modelo() -> str:
    valor = _texto("CLAPTRAP_QWEN_CKPT", "models/qwen_ft/checkpoint-epoch-4")
    ruta = Path(valor).expanduser()
    if not ruta.is_absolute():
        ruta = RAIZ / ruta
    return str(ruta)


def _qwen_solicitud(texto: str) -> tuple[str, dict[str, object]]:
    temperatura = float(_texto("CLAPTRAP_QWEN_TEMP", "0.6"))
    repeticion = float(_texto("CLAPTRAP_QWEN_REP", "1.10"))
    tope = min(512, max(96, int(len(texto) * 1.5)))
    if _qwen_backend() == "legacy":
        return (
            f"{_qwen_url()}/tts",
            {
                "texto": texto,
                "temperatura": temperatura,
                "repeticion": repeticion,
                "max_tokens": tope,
            },
        )
    return (
        f"{_qwen_url()}/v1/audio/speech",
        {
            "model": _qwen_ruta_modelo(),
            "input": texto,
            "voice": _texto("CLAPTRAP_QWEN_SPEAKER", "claptrap"),
            "language": _texto("CLAPTRAP_QWEN_LANGUAGE", "Spanish"),
            "task_type": "CustomVoice",
            "temperature": temperatura,
            "repetition_penalty": repeticion,
            "max_new_tokens": tope,
            "response_format": "wav",
        },
    )


def _qwen_bytes(texto: str) -> bytes:
    import urllib.request

    url, payload = _qwen_solicitud(texto)
    peticion = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(peticion, timeout=300) as respuesta:
        datos = respuesta.read()
    if len(datos) < 2000:
        raise ErrorMotor("El TTS de Qwen ha devuelto un audio vacio.")
    return datos


def _qwen_wav(texto: str, carpeta: Path) -> Path:
    """Pide la frase al servidor Qwen3-TTS y la deja en un wav temporal."""
    datos = _qwen_bytes(texto)
    if not carpeta.is_dir():
        raise ErrorMotor("La sesion se ha cerrado durante la sintesis.")
    destino = carpeta / f"qwen_{uuid.uuid4().hex}.wav"
    destino.write_bytes(datos)
    return destino


def _convertir_con_wav(hablar, wav: Path) -> tuple[bytes, str]:
    """Pasa un wav por Seed-VC y devuelve los bytes del resultado."""
    convertido = Path(hablar.convertir_voz(str(wav)))
    try:
        return convertido.read_bytes(), "wav"
    finally:
        convertido.unlink(missing_ok=True)


def frases_relleno() -> list[Path]:
    """Frases ya sintetizadas (con su timbre) para tapar la espera."""
    if not CARPETA_FRASES.is_dir():
        return []
    return sorted(CARPETA_FRASES.glob("*.wav"))


class Relleno:
    """Elige frases de relleno al azar, sin repetir las ultimas.

    Prefiere las frases largas (>= 1.1 s) para no encadenar 4 seguidas mientras
    el modelo piensa; si no hay largas, usa cualquiera.
    """

    def __init__(self, memoria: int = 4, duracion_minima: float = 2.0) -> None:
        self.memoria = memoria
        self.duracion_minima = duracion_minima
        self._usadas: list[str] = []

    def elegir(self) -> Path | None:
        disponibles = frases_relleno()
        if not disponibles:
            return None
        if self.duracion_minima > 0:
            largas = [p for p in disponibles if _duracion_wav(p) >= self.duracion_minima]
            if largas:
                disponibles = largas
        libres = [p for p in disponibles if p.name not in self._usadas] or disponibles
        import random

        elegida = random.choice(libres)
        self._usadas.append(elegida.name)
        self._usadas = self._usadas[-self.memoria:]
        return elegida


@lru_cache(maxsize=256)
def _duracion_wav(ruta: Path) -> float:
    try:
        import soundfile as sf

        return float(sf.info(str(ruta)).duration)
    except Exception:  # noqa: BLE001 -- si no se puede leer, no filtramos
        return 0.0


def _sintetizar_sync(texto: str, voz: str, carpeta: Path) -> tuple[bytes, str]:
    hablar = _importar("hablar")
    carpeta.mkdir(parents=True, exist_ok=True)

    if voz == "voz":
        # Motor actual: Qwen3-TTS afinado (WSL) -> Seed-VC (timbre del juego).
        wav_qwen: Path | None = None
        try:
            wav_qwen = _qwen_wav(texto, carpeta)
        except Exception as e:  # noqa: BLE001 -- si no esta, tiramos de edge-tts
            if not carpeta.is_dir():
                raise ErrorMotor("La sesion se ha cerrado durante la sintesis.") from e
            log.warning("Qwen3-TTS no responde (%s); tiro de edge-tts + Seed-VC", e)
        if wav_qwen is not None:
            try:
                return _convertir_con_wav(hablar, wav_qwen)
            except Exception as e:  # noqa: BLE001 -- mejor su voz sin robot que otra
                log.warning("Seed-VC fallo (%s); devuelvo la voz del modelo sin convertir", e)
                try:
                    return wav_qwen.read_bytes(), "wav"
                finally:
                    wav_qwen.unlink(missing_ok=True)

    mp3 = carpeta / f"tts_{uuid.uuid4().hex}.mp3"
    try:
        hablar.sintetizar(texto, str(mp3))
        if voz == "voz":
            try:
                wav = Path(hablar.convertir_voz(str(mp3)))
            except Exception as e:  # noqa: BLE001 -- nunca devolver edge-tts en crudo
                raise ErrorMotor(
                    "La voz entrenada no esta disponible; no devuelvo una voz distinta."
                ) from e
            try:
                return wav.read_bytes(), "wav"
            finally:
                wav.unlink(missing_ok=True)
        return mp3.read_bytes(), "mp3"
    finally:
        mp3.unlink(missing_ok=True)


def precalentar_voz() -> None:
    """Deja cargados Whisper, Qwen y Seed-VC: sin esto el primer turno tarda ~15 s."""
    import socket

    try:
        modulo_whisper = _importar("transcribir")
        modulo_whisper.cargar_modelo()
        ref = RAIZ / "assets" / "ref" / "claptrap_ref.wav"
        if ref.is_file():
            modulo_whisper.transcribir(str(ref), rapido=True)
        log.info("Whisper precalentado")
    except Exception as e:  # noqa: BLE001
        log.info("no pude precalentar Whisper (%s)", e)

    for intento in range(90):
        try:
            with socket.create_connection(("127.0.0.1", 8757), timeout=5) as s:
                s.sendall(b'{"cargar": true}\n')
                s.settimeout(300)
                s.recv(4096)
            log.info("Seed-VC precalentado")
            break
        except OSError as e:
            if intento == 0:
                log.info("esperando a Seed-VC (%s)", e)
            time.sleep(1)
    else:
        log.info("no pude precalentar Seed-VC")

    # vLLM-Omni arranca mas lento que el servidor antiguo: damos hasta 3 min.
    for intento in range(180):
        try:
            _qwen_bytes("Hola.")
            log.info("Qwen3-TTS precalentado")
            break
        except Exception as e:  # noqa: BLE001
            if intento == 0:
                log.info("esperando a Qwen3-TTS (%s)", e)
            time.sleep(1)
    else:
        log.info("no pude precalentar Qwen3-TTS")


async def sintetizar_frase(texto: str, voz: str, carpeta: Path) -> tuple[bytes, str]:
    """Devuelve (audio, formato) de una frase. `voz`: "rapida" o "voz"."""
    limpio = (texto or "").strip()
    if not limpio:
        raise ErrorMotor("Me has pedido sintetizar una frase vacia.")
    if voz not in VOCES_IDS:
        voz = "voz"
    try:
        datos, formato = await asyncio.to_thread(_sintetizar_sync, limpio, voz, carpeta)
    except ErrorMotor:
        raise
    except Exception as e:
        raise ErrorMotor(f"No he podido generar la voz ({type(e).__name__}).") from e
    if not datos:
        raise ErrorMotor("El TTS ha devuelto un audio vacio.")
    return datos, formato


# ---------------------------------------------------------------------------
#  Troceado por frases del texto que llega en streaming
# ---------------------------------------------------------------------------

_FINALES = ".!?\u2026\n"
_CIERRES = "\"')]}\u00bb"


class DivisorFrases:
    """Acumula tokens y suelta frases completas en cuanto se pueden decir.

    El PRIMER trozo se corta antes (por coma) para que el asistente empiece a hablar
    cuanto antes: "Vaya, jefe," ya es audible mientras llega el resto.
    """

    LARGO_MAX = 220
    MIN_PRIMERO = 12
    MAX_PRIMERO = 70

    def __init__(self) -> None:
        self._buffer = ""
        self._primero_pendiente = True

    def anadir(self, trozo: str) -> list[str]:
        self._buffer += trozo or ""
        frases: list[str] = []
        while True:
            corte = self._buscar_corte()
            if corte is None:
                break
            frase = self._buffer[:corte].strip()
            self._buffer = self._buffer[corte:].lstrip()
            if frase:
                frases.append(frase)
                self._primero_pendiente = False
        if not frases and self._primero_pendiente:
            corte = self._buscar_corte_temprano()
            if corte is not None:
                frase = self._buffer[:corte].strip()
                self._buffer = self._buffer[corte:].lstrip()
                if frase:
                    frases.append(frase)
                    self._primero_pendiente = False
        while len(self._buffer) > self.LARGO_MAX:
            espacio = self._buffer.rfind(" ", 0, self.LARGO_MAX)
            if espacio <= 0:
                break
            frase = self._buffer[:espacio].strip()
            self._buffer = self._buffer[espacio + 1:]
            if frase:
                frases.append(frase)
        return frases

    def _buscar_corte_temprano(self) -> int | None:
        """Primer trozo: corta en la primera coma si ya hay texto suficiente."""
        limite = min(len(self._buffer), self.MAX_PRIMERO)
        for i in range(self.MIN_PRIMERO, limite):
            caracter = self._buffer[i]
            if caracter in ",:;":
                return i + 1
        return None

    def cerrar(self) -> list[str]:
        resto = self._buffer.strip()
        self._buffer = ""
        return [resto] if resto else []

    def _buscar_corte(self) -> int | None:
        for i, caracter in enumerate(self._buffer):
            if caracter not in _FINALES:
                continue
            if caracter == "\n":
                return i + 1
            siguiente = self._buffer[i + 1] if i + 1 < len(self._buffer) else ""
            if siguiente and not (siguiente.isspace() or siguiente in _CIERRES):
                # "3.5", "etc..." (aun quedan puntos) o una palabra a medias:
                # seguimos acumulando hasta que el corte sea limpio.
                continue
            return i + 1
        return None
