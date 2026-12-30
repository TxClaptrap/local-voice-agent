import os
import sys
import unittest
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

from fastapi.testclient import TestClient  # noqa: E402

import motor  # noqa: E402
import server  # noqa: E402


class TestBackchannelsServidor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(server.app)
        # Los wav de backchannels no se versionan: el test crea el suyo.
        carpeta = motor.RAIZ / "assets" / "backchannels"
        carpeta.mkdir(parents=True, exist_ok=True)
        cls.wav = carpeta / f"backchannel_test_{os.getpid()}.wav"
        with wave.open(str(cls.wav), "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(16000)
            f.writeframes(b"\0\0" * 8000)
        cls.addClassCleanup(lambda: cls.wav.unlink(missing_ok=True))

    def test_api_backchannels_devuelve_lista(self):
        r = self.client.get("/api/backchannels")
        self.assertEqual(r.status_code, 200)
        datos = r.json()
        self.assertIn("sonidos", datos)
        self.assertIsInstance(datos["sonidos"], list)
        self.assertTrue(any(u.endswith(self.wav.name) for u in datos["sonidos"]))

    def test_estatico_backchannel_es_wav(self):
        r = self.client.get("/api/backchannels")
        url = next(
            u for u in r.json()["sonidos"] if u.endswith(self.wav.name)
        )
        audio = self.client.get(url)
        self.assertEqual(audio.status_code, 200)
        self.assertEqual(audio.content[:4], b"RIFF")
        self.assertGreater(len(audio.content), 2000)


if __name__ == "__main__":
    unittest.main()
