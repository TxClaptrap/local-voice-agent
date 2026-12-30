import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

import motor  # noqa: E402


class TestMotorQwenBackend(unittest.TestCase):
    def _env(self, **extra):
        base = {
            "CLAPTRAP_QWEN_URL": "http://127.0.0.1:8760",
            "CLAPTRAP_QWEN_CKPT": "models/qwen_ft/checkpoint-epoch-4",
            "CLAPTRAP_QWEN_TEMP": "0.6",
            "CLAPTRAP_QWEN_REP": "1.10",
            "CLAPTRAP_QWEN_SPEAKER": "claptrap",
            "CLAPTRAP_QWEN_LANGUAGE": "Spanish",
        }
        base.update(extra)
        return mock.patch.dict(os.environ, base, clear=False)

    def test_payload_vllm_openai_speech(self):
        with self._env(CLAPTRAP_QWEN_BACKEND="vllm"):
            url, payload = motor._qwen_solicitud("Hola.")
        self.assertEqual(url, "http://127.0.0.1:8760/v1/audio/speech")
        self.assertEqual(payload["input"], "Hola.")
        self.assertEqual(payload["voice"], "claptrap")
        self.assertEqual(payload["language"], "Spanish")
        self.assertEqual(payload["task_type"], "CustomVoice")
        self.assertEqual(payload["temperature"], 0.6)
        self.assertEqual(payload["repetition_penalty"], 1.10)
        self.assertEqual(payload["max_new_tokens"], 96)
        self.assertEqual(payload["response_format"], "wav")
        self.assertTrue(os.path.isabs(payload["model"]))
        self.assertTrue(payload["model"].endswith("models/qwen_ft/checkpoint-epoch-4"))

    def test_payload_legacy_tts(self):
        with self._env(CLAPTRAP_QWEN_BACKEND="legacy"):
            url, payload = motor._qwen_solicitud("Hola.")
        self.assertEqual(url, "http://127.0.0.1:8760/tts")
        self.assertEqual(payload["texto"], "Hola.")
        self.assertEqual(payload["temperatura"], 0.6)
        self.assertEqual(payload["repeticion"], 1.10)
        self.assertEqual(payload["max_tokens"], 96)


if __name__ == "__main__":
    unittest.main()
