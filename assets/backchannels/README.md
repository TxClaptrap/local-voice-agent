# Backchannels

Aquí van los sonidos cortos ("mmm", "ya", "claro"...) que suenan mientras el
usuario habla, generados con la cadena real (Qwen3-TTS + Seed-VC) y validados
con Whisper. **No se distribuyen con el repositorio**: son audio derivado de tu
propia voz.

Para generarlos:

```bash
.venv/bin/python tools/gen_backchannels.py
```

Los `.wav` de esta carpeta están ignorados por git.
