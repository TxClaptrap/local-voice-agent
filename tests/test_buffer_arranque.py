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

    async def test_relleno_marca_origen_y_solo_para_si_cliente_tiene_reales(self):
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

            # Con un real ya emitido pero sin aviso "reales", sigue tapando.
            ws_real = FakeWS()
            sesion_real = server.Sesion(ws_real)
            sesion_real.relleno.elegir = lambda: Path(tmp.name)
            sesion_real.voz = "voz"
            sesion_real.audio_real_emitidos = 1
            sesion_real.duracion_real_emitida = 1.0
            await sesion_real._relleno_si_tarda(espera=0.0, maximo=1)
            self.assertEqual(
                len([m for m in ws_real.mensajes if m.get("tipo") == "audio"]), 1
            )

    async def test_relleno_maximo_tres_frases_y_para_si_cliente_ya_tiene_reales(self):
        ws = FakeWS()
        sesion = server.Sesion(ws)
        with tempfile.NamedTemporaryFile(suffix=".wav") as tmp:
            import soundfile as sf
            import numpy as np

            sf.write(tmp.name, np.zeros(2400, dtype="float32"), 24000)
            sesion.relleno.elegir = lambda: Path(tmp.name)
            sesion.voz = "voz"
            await sesion._relleno_si_tarda(espera=0.0, maximo=5)
            audios = [m for m in ws.mensajes if m.get("tipo") == "audio"]
            self.assertEqual(len(audios), 3)

        ws2 = FakeWS()
        sesion2 = server.Sesion(ws2)
        sesion2.relleno.elegir = lambda: (_ for _ in ()).throw(AssertionError("no debe elegir"))
        sesion2.voz = "voz"
        sesion2.reales_en_cliente = True
        await sesion2._relleno_si_tarda(espera=0.0, maximo=5)
        self.assertEqual([m for m in ws2.mensajes if m.get("tipo") == "audio"], [])

    async def test_cliente_avisa_reales_y_corta_rellenos(self):
        ws = FakeWS()
        sesion = server.Sesion(ws)
        self.assertFalse(sesion.reales_en_cliente)
        await sesion.recibir_texto('{"tipo": "reales"}')
        self.assertTrue(sesion.reales_en_cliente)


if __name__ == "__main__":
    unittest.main()
