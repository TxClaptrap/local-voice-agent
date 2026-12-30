"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const Logica = require("../server/web/logica.js");

test("elegirBackchannel no repite el ultimo", () => {
  const sonidos = ["a.wav", "b.wav", "c.wav"];
  for (let i = 0; i < 20; i += 1) {
    const elegido = Logica.elegirBackchannel(sonidos, "b.wav", () => i / 20);
    assert.ok(elegido);
    assert.notEqual(elegido, "b.wav");
    assert.ok(sonidos.includes(elegido));
  }
});

test("elegirBackchannel con un solo sonido lo devuelve", () => {
  assert.equal(Logica.elegirBackchannel(["a.wav"], "a.wav", () => 0), "a.wav");
});

test("elegirBackchannel sin sonidos devuelve null", () => {
  assert.equal(Logica.elegirBackchannel([], null, () => 0), null);
  assert.equal(Logica.elegirBackchannel(null, null, () => 0), null);
});

test("umbralVad usa el alto si habla el asistente o suena un backchannel", () => {
  const base = { umbral: 0.018, umbralHablando: 0.055 };
  assert.equal(
    Logica.umbralVad({ ...base, asistenteHablando: true, backchannelSonando: false }),
    0.055,
  );
  assert.equal(
    Logica.umbralVad({ ...base, asistenteHablando: false, backchannelSonando: true }),
    0.055,
  );
  assert.equal(
    Logica.umbralVad({ ...base, asistenteHablando: false, backchannelSonando: false }),
    0.018,
  );
});

test("debeSoltarReales exige 2 trozos con colchon o fin con uno", () => {
  assert.equal(Logica.debeSoltarReales(0, false, 0), false);
  assert.equal(Logica.debeSoltarReales(1, false, 9999), false);
  assert.equal(Logica.debeSoltarReales(2, false, 3110), false);
  assert.equal(Logica.debeSoltarReales(2, false, 7499), false);
  assert.equal(Logica.debeSoltarReales(2, false, 7500), true);
  assert.equal(Logica.debeSoltarReales(3, false, 7500), true);
  assert.equal(Logica.debeSoltarReales(0, true, 0), false);
  assert.equal(Logica.debeSoltarReales(1, true, 100), true);
});

test("aceptarRelleno solo antes de iniciar los reales", () => {
  assert.equal(Logica.aceptarRelleno({ realesIniciados: false }), true);
  assert.equal(Logica.aceptarRelleno({ realesIniciados: true }), false);
});

test("silencioObjetivoMs espera 1.5 s con conector y 500 ms si esta acabada", () => {
  assert.equal(Logica.silencioObjetivoMs("quiero que"), 1500);
  assert.equal(Logica.silencioObjetivoMs("voy a ir, pero"), 1500);
  assert.equal(Logica.silencioObjetivoMs("porque"), 1500);
  assert.equal(Logica.silencioObjetivoMs("aunque"), 1500);
  assert.equal(Logica.silencioObjetivoMs("si"), 1500);
  assert.equal(Logica.silencioObjetivoMs("¿Y?"), 1500);
  assert.equal(Logica.silencioObjetivoMs("hola"), 500);
  assert.equal(Logica.silencioObjetivoMs("hola."), 500);
  assert.equal(Logica.silencioObjetivoMs(""), 500);
  assert.equal(Logica.esConector("que"), true);
  assert.equal(Logica.esConector("qué"), false);
});

test("10 turnos de 2 s disparan backchannel sin repetir consecutivo", () => {
  const sonidos = ["a.wav", "b.wav", "c.wav", "d.wav", "e.wav", "f.wav"];
  let ultimo = null;
  let disparos = 0;
  let repetidos = 0;
  for (let turno = 0; turno < 10; turno += 1) {
    let ya = false;
    for (let ms = 0; ms <= 2000; ms += 60) {
      if (
        Logica.debeDispararBackchannel({
          msVoz: ms,
          asistenteHablando: false,
          yaDisparado: ya,
        })
      ) {
        ya = true;
        const elegido = Logica.elegirBackchannel(sonidos, ultimo, () => (turno * 0.17) % 1);
        if (elegido === ultimo) {
          repetidos += 1;
        }
        ultimo = elegido;
        disparos += 1;
      }
    }
  }
  assert.equal(disparos, 10);
  assert.equal(repetidos, 0);
});

test("debeDispararBackchannel exige 1.5 s, silencio del asistente y no repetir en el turno", () => {
  const base = { asistenteHablando: false, yaDisparado: false };
  assert.equal(Logica.debeDispararBackchannel({ ...base, msVoz: 1499 }), false);
  assert.equal(Logica.debeDispararBackchannel({ ...base, msVoz: 1500 }), true);
  assert.equal(
    Logica.debeDispararBackchannel({ ...base, msVoz: 2000, asistenteHablando: true }),
    false,
  );
  assert.equal(
    Logica.debeDispararBackchannel({ ...base, msVoz: 2000, yaDisparado: true }),
    false,
  );
});
