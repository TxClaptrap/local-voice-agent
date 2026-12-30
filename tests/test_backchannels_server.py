import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402


class TestBackchannelsServidor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(server.app)

    def test_api_backchannels_devuelve_lista(self):
        r = self.client.get("/api/backchannels")
        self.assertEqual(r.status_code, 200)
        datos = r.json()
        self.assertIn("sonidos", datos)
        self.assertIsInstance(datos["sonidos"], list)
        self.assertTrue(any(u.endswith(".wav") for u in datos["sonidos"]))

    def test_estatico_backchannel_es_wav(self):
        r = self.client.get("/api/backchannels")
        url = r.json()["sonidos"][0]
        audio = self.client.get(url)
        self.assertEqual(audio.status_code, 200)
        self.assertEqual(audio.content[:4], b"RIFF")
        self.assertGreater(len(audio.content), 2000)


if __name__ == "__main__":
    unittest.main()
