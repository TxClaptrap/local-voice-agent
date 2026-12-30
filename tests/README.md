# Pruebas y banco de medidas

## Banco por WebSocket

Simula `N` turnos contra el servidor real y saca la tabla de latencias, huecos
y posibles cortes:

```bash
.venv/bin/python tests/bench_ws.py --turnos 10 --barge-in 1
```

Si no se pasan audios genera preguntas con edge-tts y las cachea en
`temp/bench/` (ignorado por git). Para usar audios propios:

```bash
.venv/bin/python tests/bench_ws.py --turnos 10 --audios pregunta1.mp3 pregunta2.mp3
```

Columnas:

- `asr_s`: de enviar el audio a recibir `transcripcion`.
- `1er_sonido_s`: hasta el primer `audio` (relleno o real).
- `1a_frase_real_s`: hasta el primer `audio` que no es un relleno de
  `assets/frases/`.
- `huecos>300ms`: huecos simulados de la cola de reproducción del navegador.
- `corte`: 1 si la transcripción se come palabras del final del texto enviado.

El barge-in de este banco mide el lado servidor (`cancelar` -> `fin` y audios
posteriores). La medida de parada del `<audio>` en el cliente se hace en las
pruebas de navegador/cliente.
