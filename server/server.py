#!/usr/bin/env python
"""Webapp de chat por voz: FastAPI + WebSocket + estaticos.

Protocolo (resumen; el detalle esta en README.md):

    cliente -> servidor
        binario                    audio grabado (webm/opus, ogg, mp4, wav)
        {"tipo":"config", ...}     voz y modelo
        {"tipo":"cancelar"}        barge-in: corta generacion y reproduccion
        {"tipo":"ping"}            keepalive

    servidor -> cliente
        {"tipo":"transcripcion","texto":...}
        {"tipo":"token","texto":...}
        {"tipo":"audio","formato":"mp3"|"wav","datos":"<base64>"}
        {"tipo":"fin"}
        {"tipo":"error","mensaje":...}
        {"tipo":"estado","valor":"transcribiendo"|"pensando"|"hablando"|"listo"}

Uso:
    python server.py                       # 127.0.0.1:8787
    python server.py --host 0.0.0.0 --port 8899
    python server.py --ssl-certfile cert.pem --ssl-keyfile key.pem
    python server.py --autotest            # prueba ASR + LLM + TTS sin abrir puertos
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import logging
import os
import shutil
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import motor
import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles

log = logging.getLogger("voicechat")

MAX_AUDIO_BYTES = 24 * 1024 * 1024  # 24 MB: sobra para minutos de voz

app = FastAPI(title="Asistente de voz", docs_url=None, redoc_url=None)


# ---------------------------------------------------------------------------
#  Utilidades
# ---------------------------------------------------------------------------

def _extension(datos: bytes) -> str:
    """Adivina el contenedor por la cabecera, para guardar el audio coherente."""
    if datos[:4] == b"RIFF":
        return "wav"
    if datos[:4] == b"OggS":
        return "ogg"
    if datos[:4] == b"\x1aE\xdf\xa3":
        return "webm"
    if datos[4:8] == b"ftyp":
        return "m4a"
    if datos[:3] == b"ID3":
        return "mp3"
    return "webm"


def _duracion_audio(datos: bytes, formato: str) -> float:
    """Duracion en segundos de un audio (0.0 si no se puede leer)."""
    try:
        if formato == "wav":
            import io
            import wave

            with wave.open(io.BytesIO(datos), "rb") as w:
                return float(w.getnframes() / float(w.getframerate()))
        import tempfile

        with tempfile.NamedTemporaryFile(suffix=f".{formato}") as tmp:
            tmp.write(datos)
            tmp.flush()
            import av

            with av.open(tmp.name) as contenedor:
                if contenedor.duration:
                    return float(contenedor.duration / av.time_base)
    except Exception:  # noqa: BLE001
        return 0.0
    return 0.0


def _voz_valida(voz: str) -> bool:
    return voz in motor.VOCES_IDS or voz in motor.ALIAS_VOZ


def _modelo_valido(modelo: str) -> bool:
    a = motor.ajustes()
    return modelo in {m["id"] for m in a.modelos}


# ---------------------------------------------------------------------------
#  Sesion: una pestana del navegador
# ---------------------------------------------------------------------------

class Sesion:
    """Estado de una conexion: historial, config y tarea del turno en curso."""

    def __init__(self, ws: WebSocket) -> None:
        a = motor.ajustes()
        self.ws = ws
        self.voz = "voz"
        self.modelo = a.modelo_defecto
        self.historial: list[dict[str, str]] = []
        self.tarea: asyncio.Task | None = None
        self.hijas: set[asyncio.Task] = set()
        self.cerrada = False
        self.carpeta = motor.CARPETA_TEMP / f"sesion_{uuid.uuid4().hex}"
        self.relleno = motor.Relleno()
        self.audio_real_emitidos = 0
        self.duracion_real_emitida = 0.0
        self.reales_en_cliente = False
        try:
            self.max_rellenos = max(0, int(os.environ.get("CLAPTRAP_MAX_RELLENOS", "3")))
        except ValueError:
            self.max_rellenos = 3

    # -- salida ----------------------------------------------------------
    async def _enviar(self, datos: dict) -> None:
        if self.cerrada:
            return
        try:
            await self.ws.send_json(datos)
        except Exception:  # noqa: BLE001 -- si el navegador se fue, punto
            self.cerrada = True

    async def _error(self, mensaje: str) -> None:
        log.warning("error enviado al cliente: %s", mensaje)
        await self._enviar({"tipo": "error", "mensaje": mensaje})

    # -- entradas --------------------------------------------------------
    async def recibir_texto(self, crudo: str) -> None:
        try:
            datos = json.loads(crudo)
        except ValueError:
            await self._error("Ese mensaje no es JSON y no lo entiendo.")
            return
        if not isinstance(datos, dict):
            return
        tipo = datos.get("tipo")
        if tipo == "config":
            voz = str(datos.get("voz") or "")
            if _voz_valida(voz):
                self.voz = voz
            modelo = str(datos.get("modelo") or "")
            if _modelo_valido(modelo):
                self.modelo = modelo
            await self._enviar(
                {
                    "tipo": "config",
                    "voz": self.voz,
                    "modelo": self.modelo,
                    "modelos": motor.ajustes().modelos,
                    "voces": list(motor.VOCES),
                }
            )
        elif tipo == "cancelar":
            await self.cancelar()
        elif tipo == "reales":
            self.reales_en_cliente = True
        elif tipo == "parcial":
            ident = datos.get("id")
            audio_b64 = datos.get("datos")
            if (
                isinstance(audio_b64, str)
                and audio_b64
                and len(audio_b64) <= int(MAX_AUDIO_BYTES * 1.4)
            ):
                tarea = asyncio.create_task(self._parcial(audio_b64, ident))
                self._registrar(tarea)
        elif tipo == "ping":
            await self._enviar({"tipo": "pong"})

    async def recibir_audio(self, datos: bytes) -> None:
        if not datos:
            await self._error("El audio ha llegado vacio.")
            return
        if len(datos) > MAX_AUDIO_BYTES:
            await self._error("Ese audio es demasiado grande; graba menos rato.")
            return
        if len(datos) < 1200:
            await self._error("El audio es demasiado corto: pulsa, habla y suelta.")
            return
        await self.cancelar(avisar=False)
        self.carpeta.mkdir(parents=True, exist_ok=True)
        ruta = self.carpeta / f"turno_{int(time.time() * 1000)}.{_extension(datos)}"
        ruta.write_bytes(datos)
        self.tarea = asyncio.create_task(self._turno(ruta))

    async def _parcial(self, audio_b64: str, ident: object) -> None:
        """Transcribe una copia del audio para decidir el endpointing (best-effort)."""
        try:
            datos = base64.b64decode(audio_b64)
        except Exception:  # noqa: BLE001
            return
        if len(datos) < 1200 or len(datos) > MAX_AUDIO_BYTES:
            return
        self.carpeta.mkdir(parents=True, exist_ok=True)
        ruta = self.carpeta / f"parcial_{uuid.uuid4().hex}.{_extension(datos)}"
        ruta.write_bytes(datos)
        try:
            texto = await motor.transcribir_audio(ruta, rapido=True)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 -- el parcial es opcional
            log.info("transcripcion parcial fallida: %s", e)
            return
        finally:
            ruta.unlink(missing_ok=True)
        if not self.cerrada:
            await self._enviar({"tipo": "parcial", "id": ident, "texto": texto})

    async def cancelar(self, avisar: bool = True) -> None:
        """Corta generacion, TTS y envio de audio del turno en curso."""
        tareas = [t for t in [self.tarea, *self.hijas] if t and not t.done()]
        for tarea in tareas:
            tarea.cancel()
        if tareas:
            await asyncio.gather(*tareas, return_exceptions=True)
        self.tarea = None
        self.hijas.clear()
        self.reales_en_cliente = False
        if avisar:
            await self._enviar({"tipo": "fin"})

    async def cerrar(self) -> None:
        self.cerrada = True
        await self.cancelar(avisar=False)
        shutil.rmtree(self.carpeta, ignore_errors=True)

    # -- turno completo --------------------------------------------------
    async def _turno(self, ruta: Path) -> None:
        cola: asyncio.Queue = asyncio.Queue()
        consumidor: asyncio.Task | None = None
        consuelo: asyncio.Task | None = None
        try:
            await self._enviar({"tipo": "estado", "valor": "transcribiendo"})
            texto = await motor.transcribir_audio(ruta)
            if not texto:
                await self._error("No te he oido nada, humano. Prueba otra vez.")
                await self._enviar({"tipo": "fin"})
                return
            await self._enviar({"tipo": "transcripcion", "texto": texto})

            self.historial.append({"role": "user", "content": texto})
            tope = motor.ajustes().turnos_historial * 2
            mensajes = [{"role": "system", "content": motor.ajustes().prompt}]
            mensajes += self.historial[-tope:]

            await self._enviar({"tipo": "estado", "valor": "pensando"})
            self.audio_real_emitidos = 0
            self.duracion_real_emitida = 0.0
            self.reales_en_cliente = False
            consuelo = asyncio.create_task(self._relleno_si_tarda())
            self._registrar(consuelo)
            consumidor = asyncio.create_task(self._consumir_audios(cola))
            self._registrar(consumidor)

            divisor = motor.DivisorFrases()
            respuesta = ""
            async for trozo in motor.responder(mensajes, self.modelo):
                respuesta += trozo
                await self._enviar({"tipo": "token", "texto": trozo})
                for frase in divisor.anadir(trozo):
                    self._lanzar_tts(frase, cola)
            for frase in divisor.cerrar():
                self._lanzar_tts(frase, cola)

            await cola.put(None)
            await consumidor

            if respuesta.strip():
                self.historial.append(
                    {"role": "assistant", "content": respuesta.strip()}
                )
                self.historial = self.historial[-tope:]
            await self._enviar({"tipo": "fin"})
        except asyncio.CancelledError:
            raise
        except motor.ErrorMotor as e:
            await self._error(str(e))
            await self._enviar({"tipo": "fin"})
        except Exception as e:
            log.exception("turno fallido")
            await self._error(
                f"Ha fallado algo por dentro ({type(e).__name__}). Sigo aqui."
            )
            if not self.cerrada:
                await self._enviar({"tipo": "fin"})
        finally:
            if consumidor and not consumidor.done():
                consumidor.cancel()
            if consuelo and not consuelo.done():
                consuelo.cancel()
            ruta.unlink(missing_ok=True)

    def _registrar(self, tarea: asyncio.Task) -> None:
        self.hijas.add(tarea)
        tarea.add_done_callback(self.hijas.discard)

    async def _relleno_si_tarda(self, espera: float = 0.25, maximo: int = 60) -> None:
        """Si la respuesta no ha empezado a sonar, encadena frases de relleno.

        No es para tapar un hueco corto: es para que el silencio no se note
        mientras el modelo piensa y se genera la primera frase de verdad. Sigue
        hasta que el cliente avisa de que ya reproduce reales (o termina el
        turno), con un maximo de `max_rellenos` frases largas.
        """
        import soundfile as sf

        await asyncio.sleep(espera)
        for _ in range(min(maximo, self.max_rellenos)):
            if self.voz != "voz":
                return  # con la voz rapida no tiene sentido el relleno de voz
            if self.cerrada or self.reales_en_cliente:
                return
            ruta = self.relleno.elegir()
            if ruta is None:
                return
            try:
                datos = ruta.read_bytes()
                duracion = sf.info(str(ruta)).duration
            except (OSError, RuntimeError):
                return
            await self._enviar({"tipo": "estado", "valor": "hablando"})
            await self._enviar(
                {
                    "tipo": "audio",
                    "formato": "wav",
                    "origen": "relleno",
                    "duracion": round(duracion, 3),
                    "datos": base64.b64encode(datos).decode("ascii"),
                }
            )
            await asyncio.sleep(max(0.25, duracion - 0.15))

    def _lanzar_tts(self, frase: str, cola: asyncio.Queue) -> None:
        tarea = asyncio.create_task(
            motor.sintetizar_frase(frase, self.voz, self.carpeta)
        )
        self._registrar(tarea)
        cola.put_nowait(tarea)

    async def _enviar_audio(self, datos: bytes, formato: str) -> None:
        await self._enviar({"tipo": "estado", "valor": "hablando"})
        await self._enviar(
            {
                "tipo": "audio",
                "formato": formato,
                "origen": "real",
                "duracion": round(_duracion_audio(datos, formato), 3),
                "datos": base64.b64encode(datos).decode("ascii"),
            }
        )

    async def _consumir_audios(self, cola: asyncio.Queue) -> None:
        """Espera las frases en orden y las manda en cuanto estan listas."""
        while True:
            tarea = await cola.get()
            if tarea is None:
                return
            try:
                datos, formato = await tarea
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 -- una frase no tumba el turno
                log.warning("frase sin voz: %s", e)
                await self._error(f"Una frase se ha quedado sin voz ({type(e).__name__}).")
                continue
            dur = _duracion_audio(datos, formato)
            self.audio_real_emitidos += 1
            self.duracion_real_emitida += dur
            await self._enviar_audio(datos, formato)


# ---------------------------------------------------------------------------
#  Rutas HTTP
# ---------------------------------------------------------------------------

@app.get("/salud")
async def salud() -> dict[str, object]:
    a = motor.ajustes()
    return {
        "ok": True,
        "servicio": "claptrap-voicechat",
        "hora": time.strftime("%Y-%m-%d %H:%M:%S"),
        "clave_openrouter": bool(a.clave_openrouter),
    }


@app.get("/api/info")
async def info() -> dict[str, object]:
    a = motor.ajustes()
    return {
        "modelos": a.modelos,
        "modelo_defecto": a.modelo_defecto,
        "voces": list(motor.VOCES),
        "clave_openrouter": bool(a.clave_openrouter),
    }


@app.get("/api/backchannels")
async def backchannels() -> dict[str, object]:
    """Lista de sonidos cortos disponibles en assets/backchannels/."""
    carpeta = motor.RAIZ / "assets" / "backchannels"
    if not carpeta.is_dir():
        return {"sonidos": []}
    sonidos = sorted(carpeta.glob("backchannel_*.wav"))
    return {"sonidos": [f"/assets/backchannels/{p.name}" for p in sonidos]}


def _montar_web() -> None:
    """Cuelga los estaticos en la raiz. Se llama al final, despues de las rutas.

    Ojo: un Mount en "/" se come cualquier scope que venga despues, incluido el
    WebSocket, asi que este montaje tiene que ser el ultimo registro de la app.
    """
    bc = motor.RAIZ / "assets" / "backchannels"
    app.mount(
        "/assets/backchannels",
        StaticFiles(directory=str(bc), check_dir=False),
        name="backchannels",
    )
    web = motor.CARPETA_WEB
    if not web.is_dir():
        log.error("no existe la carpeta web: %s", web)
        return
    app.mount("/", StaticFiles(directory=str(web), html=True), name="web")


@app.websocket("/ws")
async def websocket_voz(ws: WebSocket) -> None:
    await ws.accept()
    sesion = Sesion(ws)
    try:
        while True:
            mensaje = await ws.receive()
            if mensaje.get("type") == "websocket.disconnect":
                break
            binario = mensaje.get("bytes")
            if binario is not None:
                await sesion.recibir_audio(binario)
                continue
            texto = mensaje.get("text")
            if texto:
                await sesion.recibir_texto(texto)
    except WebSocketDisconnect:
        pass
    except Exception:
        log.exception("websocket roto")
    finally:
        await sesion.cerrar()


_montar_web()


# ---------------------------------------------------------------------------
#  Autotest: ASR + LLM + TTS sin abrir puertos
# ---------------------------------------------------------------------------

def _imprimir(etiqueta: str, valor: object = "") -> None:
    print(f"[{etiqueta}] {valor}".rstrip())


async def _generar_audio_prueba() -> tuple[Path, str]:
    """Saca un mp3 con edge-tts; si no hay red, tira de un wav de referencia."""
    frase = "Hola, esto es una prueba de la webapp de voz."
    try:
        datos, _formato = await motor.sintetizar_frase(frase, "rapida", motor.CARPETA_TEMP)
    except motor.ErrorMotor as e:
        referencia = motor.RAIZ / "assets" / "ref" / "claptrap_ref.wav"
        if referencia.is_file():
            _imprimir("aviso", f"edge-tts no va ({e}); uso {referencia.name}")
            return referencia, "referencia local"
        raise
    destino = motor.CARPETA_TEMP / "autotest.mp3"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(datos)
    return destino, frase


async def autotest() -> int:
    """Prueba de humo de los tres motores. Devuelve 0 si todo va, 1 si algo peta."""
    a = motor.ajustes()
    print("== Autotest de voicechat ==")
    _imprimir("config", f"modelo {a.modelo_defecto} | voz {a.voz_edge}")
    _imprimir(
        "config",
        "clave OpenRouter " + ("configurada" if a.clave_openrouter else "SIN CONFIGURAR"),
    )

    # 1) Audio de prueba
    try:
        audio, origen = await _generar_audio_prueba()
    except Exception as e:  # noqa: BLE001
        _imprimir("ASR", f"no hay audio de prueba: {e}")
        audio = None
        origen = "ninguno"
    if audio is not None:
        _imprimir("audio", f"{origen} -> {audio.name} ({audio.stat().st_size} bytes)")
        # 2) ASR
        try:
            texto = await motor.transcribir_audio(audio)
            _imprimir("ASR", texto or "(silencio, no he entendido nada)")
        except Exception as e:  # noqa: BLE001
            _imprimir("ASR", f"FALLO: {e}")
        if audio.name == "autotest.mp3":
            audio.unlink(missing_ok=True)

    # 3) LLM + 4) TTS
    if not a.clave_openrouter:
        _imprimir("LLM", "saltado: no hay OPENROUTER_API_KEY en el .env")
        _imprimir("TTS", "saltado: sin respuesta del modelo no hay frase que decir")
        return 0
    try:
        respuesta = ""
        divisor = motor.DivisorFrases()
        frases: list[str] = []
        async for trozo in motor.responder(
            [{"role": "user", "content": "Di 'prueba superada' y nada mas."}],
            a.modelo_defecto,
            max_tokens=300,
        ):
            respuesta += trozo
            frases += divisor.anadir(trozo)
        frases += divisor.cerrar()
        _imprimir("LLM", (respuesta.strip() or "(respuesta vacia)")[:200])
    except Exception as e:  # noqa: BLE001
        _imprimir("LLM", f"FALLO: {e}")
        _imprimir("TTS", "saltado: el modelo no ha contestado")
        return 1

    if not frases:
        _imprimir("TTS", "saltado: el modelo no devolvio ninguna frase completa")
        return 1
    try:
        datos, formato = await motor.sintetizar_frase(
            frases[0], "rapida", motor.CARPETA_TEMP
        )
        _imprimir("TTS", f"{formato} de {len(datos)} bytes para: {frases[0][:80]}")
    except Exception as e:  # noqa: BLE001
        _imprimir("TTS", f"FALLO: {e}")
        return 1
    print("== Autotest terminado OK ==")
    return 0


# ---------------------------------------------------------------------------
#  Arranque
# ---------------------------------------------------------------------------

def _argumentos(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Chat por voz del asistente (webapp local).")
    ap.add_argument("--host", default="127.0.0.1", help="Interfaz de escucha.")
    ap.add_argument("--port", type=int, default=8787, help="Puerto (por defecto 8787).")
    ap.add_argument("--ssl-certfile", default=None, help="Certificado PEM para HTTPS.")
    ap.add_argument("--ssl-keyfile", default=None, help="Clave PEM para HTTPS.")
    ap.add_argument(
        "--autotest",
        action="store_true",
        help="Prueba ASR + LLM + TTS y sale, sin abrir puertos.",
    )
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _argumentos(argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    # Traza a fichero: la webapp suele correr sin consola y luego no hay quien
    # averigue por que una frase salio con la voz rapida.
    try:
        motor.CARPETA_TEMP.mkdir(parents=True, exist_ok=True)
        registro = motor.CARPETA_TEMP / "voicechat.log"
        manejador = logging.FileHandler(registro, encoding="utf-8")
        manejador.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
        )
        logging.getLogger().addHandler(manejador)
    except OSError:
        pass
    motor.CARPETA_TEMP.mkdir(parents=True, exist_ok=True)
    restos = motor.limpiar_temporales()
    if restos:
        log.info("limpiados %s restos de sesiones viejas", restos)

    # Precalentado en segundo plano: Qwen y Seed-VC cargados antes del 1er turno.
    import threading

    threading.Thread(target=motor.precalentar_voz, daemon=True).start()

    if args.autotest:
        try:
            return asyncio.run(autotest())
        except KeyboardInterrupt:
            return 130

    esquema = "https" if args.ssl_certfile else "http"
    print(f"Asistente de voz en {esquema}://{args.host}:{args.port}  (Ctrl+C para parar)")
    print(f"Web estatica: {motor.CARPETA_WEB}")
    if not motor.ajustes().clave_openrouter:
        print("AVISO: falta OPENROUTER_API_KEY; el chat no podra responder.")
    try:
        uvicorn.run(
            app,
            host=args.host,
            port=args.port,
            ssl_certfile=args.ssl_certfile,
            ssl_keyfile=args.ssl_keyfile,
            log_level="info",
        )
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
