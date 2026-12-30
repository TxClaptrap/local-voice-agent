import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "asr"))

import transcribir  # noqa: E402


class FakeModelo:
    def __init__(self):
        self.kwargs = {}

    def transcribe(self, ruta, **kwargs):
        self.kwargs = kwargs
        return [], None


class TestAsrOpciones(unittest.TestCase):
    def test_vad_filter_desactivado_y_sin_contexto_previo(self):
        fake = FakeModelo()
        with mock.patch.object(transcribir, "cargar_modelo", return_value=fake):
            transcribir.transcribir("x.wav", rapido=False)
        self.assertFalse(fake.kwargs.get("vad_filter"))
        self.assertFalse(fake.kwargs.get("condition_on_previous_text"))
        self.assertEqual(fake.kwargs.get("beam_size"), 5)
        self.assertEqual(fake.kwargs.get("language"), "es")

    def test_rapido_usa_beam_1(self):
        fake = FakeModelo()
        with mock.patch.object(transcribir, "cargar_modelo", return_value=fake):
            transcribir.transcribir("x.wav", rapido=True)
        self.assertEqual(fake.kwargs.get("beam_size"), 1)
        self.assertFalse(fake.kwargs.get("vad_filter"))


if __name__ == "__main__":
    unittest.main()
