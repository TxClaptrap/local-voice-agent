import asyncio
import base64
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

import server  # noqa: E402


class FakeWS:
    def __init__(self):
        self.mensajes = []

    async def send_json(self, datos):
        self.mensajes.append(datos)


class TestParcialEndpointing(unittest.IsolatedAsyncioTestCase):
    async def test_parcial_responde_texto_sin_tocar_el_turno(self):
        ws = FakeWS()
        sesion = server.Sesion(ws)
        datos = b"RIFF" + b"\0" * 4000
        peticion = json.dumps({
            "tipo": "parcial",
            "id": 7,
            "datos": base64.b64encode(datos).decode("ascii"),
        })
        llamadas = []

        async def falso_transcribir(*args, **kwargs):
            llamadas.append(kwargs)
            return "quiero que"

        with mock.patch.object(server.motor, "transcribir_audio", side_effect=falso_transcribir):
            await sesion.recibir_texto(peticion)
            await asyncio.sleep(0.05)
            hijas = list(sesion.hijas)
            if hijas:
                await asyncio.gather(*hijas)
        parciales = [m for m in ws.mensajes if m.get("tipo") == "parcial"]
        self.assertEqual(parciales, [{"tipo": "parcial", "id": 7, "texto": "quiero que"}])
        self.assertTrue(llamadas and llamadas[0].get("rapido") is True)
        self.assertIsNone(sesion.tarea)


if __name__ == "__main__":
    unittest.main()
