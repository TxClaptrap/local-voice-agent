import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

import motor  # noqa: E402


class TestAlucinacionesWhisper(unittest.TestCase):
    def test_detecta_frases_tipicas_de_whisper(self):
        for texto in (
            "¡Suscríbete al canal!",
            "Suscribete al canal",
            "¡No olvides suscribirte!",
            "Gracias por ver el vídeo.",
            "Gracias por ver este video",
            "Subtítulos realizados por la comunidad",
            "Subtitulos hechos por Amara.org",
        ):
            self.assertTrue(motor.es_alucinacion(texto), texto)

    def test_no_descarta_frases_normales(self):
        for texto in (
            "Hola, ¿qué tal estás?",
            "Gracias por ver la película, me gusta mucho.",
            "Vamos a ver una película de miedo.",
            "¿Quieres que te suscriba a la revista?",
            "",
            "   ",
        ):
            self.assertFalse(motor.es_alucinacion(texto), texto)


class TestTranscribirFiltraAlucinacion(unittest.IsolatedAsyncioTestCase):
    async def test_transcribir_audio_devuelve_vacio_si_es_alucinacion(self):
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            tmp.write(b"\0" * 4096)
            ruta = Path(tmp.name)
        try:
            with mock.patch.object(
                motor, "_transcribir_sync", return_value="¡Suscríbete al canal!"
            ):
                texto = await motor.transcribir_audio(ruta)
            self.assertEqual(texto, "")

            with mock.patch.object(
                motor, "_transcribir_sync", return_value="Hola, ¿qué tal?"
            ):
                texto = await motor.transcribir_audio(ruta)
            self.assertEqual(texto, "Hola, ¿qué tal?")
        finally:
            ruta.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
