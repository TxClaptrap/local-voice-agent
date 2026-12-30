import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

import motor  # noqa: E402


def _wav(ruta: Path, segundos: float) -> None:
    with wave.open(str(ruta), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(16000)
        f.writeframes(b"\0\0" * int(16000 * segundos))


class TestRellenoDuracion(unittest.TestCase):
    def test_relleno_prefiere_frases_largas(self):
        with tempfile.TemporaryDirectory() as tmp:
            carpeta = Path(tmp)
            corta = carpeta / "corta.wav"
            larga = carpeta / "larga.wav"
            _wav(corta, 0.6)
            _wav(larga, 1.5)
            with mock.patch.object(motor, "CARPETA_FRASES", carpeta):
                for _ in range(10):
                    elegida = motor.Relleno(duracion_minima=1.1).elegir()
                    self.assertEqual(elegida, larga)

    def test_relleno_sin_largas_cae_a_cualquiera(self):
        with tempfile.TemporaryDirectory() as tmp:
            carpeta = Path(tmp)
            corta = carpeta / "corta.wav"
            _wav(corta, 0.6)
            with mock.patch.object(motor, "CARPETA_FRASES", carpeta):
                elegida = motor.Relleno(duracion_minima=1.1).elegir()
                self.assertEqual(elegida, corta)


if __name__ == "__main__":
    unittest.main()
