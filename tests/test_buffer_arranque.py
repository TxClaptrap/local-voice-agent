import asyncio
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

import server  # noqa: E402


class FakeWS:
    def __init__(self):
        self.mensajes = []

    async def send_json(self, datos):
        self.mensajes.append(datos)


class TestAudioOrigen(unittest.IsolatedAsyncioTestCase):
    async def test_consumir_audios_emite_real_sin_esperar_al_segundo(self):
        ws = FakeWS()
        sesion = server.Sesion(ws)
        cola: asyncio.Queue = asyncio.Queue()
        bucle = asyncio.get_running_loop()
        t1 = bucle.create_future()
        t1.set_result((b"audio1", "wav"))
        cola.put_nowait(t1)
        await asyncio.sleep(0.01)
        # El consumidor sigue esperando; ya debe haber mandado el primer real.
        consumidor = asyncio.create_task(sesion._consumir_audios(cola))
        await asyncio.sleep(0.05)
        audios = [m for m in ws.mensajes if m.get("tipo") == "audio"]
        self.assertEqual(len(audios), 1)
        self.assertEqual(audios[0]["origen"], "real")
        self.assertIn("duracion", audios[0])
        cola.put_nowait(None)
        await consumidor

    async def test_relleno_marca_origen_y_para_con_dos_reales_y_colchon(self):
        ws = FakeWS()
        sesion = server.Sesion(ws)
        with tempfile.NamedTemporaryFile(suffix=".wav") as tmp:
            import soundfile as sf
            import numpy as np

            sf.write(tmp.name, np.zeros(2400, dtype="float32"), 24000)
            sesion.relleno.elegir = lambda: Path(tmp.name)
            sesion.voz = "voz"
            sesion.audio_real_emitidos = 0
            sesion.duracion_real_emitida = 0.0
            await sesion._relleno_si_tarda(espera=0.0, maximo=1)
            audios = [m for m in ws.mensajes if m.get("tipo") == "audio"]
            self.assertEqual(len(audios), 1)
            self.assertEqual(audios[0]["origen"], "relleno")

            # 2 reales pero poco audio: sigue mandando relleno
            ws_poco = FakeWS()
            sesion_poco = server.Sesion(ws_poco)
            sesion_poco.relleno.elegir = lambda: Path(tmp.name)
            sesion_poco.voz = "voz"
            sesion_poco.audio_real_emitidos = 2
            sesion_poco.duracion_real_emitida = 1.0
            await sesion_poco._relleno_si_tarda(espera=0.0, maximo=1)
            self.assertEqual(
                len([m for m in ws_poco.mensajes if m.get("tipo") == "audio"]), 1
            )

        ws2 = FakeWS()
        sesion2 = server.Sesion(ws2)
        sesion2.voz = "voz"
        sesion2.audio_real_emitidos = 2
        sesion2.duracion_real_emitida = 7.5
        sesion2.relleno.elegir = lambda: (_ for _ in ()).throw(AssertionError("no debe elegir"))
        await sesion2._relleno_si_tarda(espera=0.0, maximo=5)
        self.assertEqual([m for m in ws2.mensajes if m.get("tipo") == "audio"], [])


if __name__ == "__main__":
    unittest.main()
