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
  const base = { umbral: 0.018, umbralHablando: 0.045 };
  assert.equal(
    Logica.umbralVad({ ...base, asistenteHablando: true, backchannelSonando: false }),
    0.045,
  );
  assert.equal(
    Logica.umbralVad({ ...base, asistenteHablando: false, backchannelSonando: true }),
    0.045,
  );
  assert.equal(
    Logica.umbralVad({ ...base, asistenteHablando: false, backchannelSonando: false }),
    0.018,
  );
});

test("debeSoltarReales suelta con 2 trozos o 1 de 2,5 s (o al fin)", () => {
  assert.equal(Logica.debeSoltarReales(0, false, 0), false);
  assert.equal(Logica.debeSoltarReales(1, false, 0), false);
  assert.equal(Logica.debeSoltarReales(1, false, 2499), false);
  assert.equal(Logica.debeSoltarReales(1, false, 2500), true);
  assert.equal(Logica.debeSoltarReales(2, false, 1000), true);
  assert.equal(Logica.debeSoltarReales(2, false, 3110), true);
  assert.equal(Logica.debeSoltarReales(0, true, 0), false);
  assert.equal(Logica.debeSoltarReales(1, true, 100), true);
  assert.equal(Logica.debeSoltarReales(1, false, 500, 500), true);
});

test("aceptarRelleno solo antes de iniciar los reales", () => {
  assert.equal(Logica.aceptarRelleno({ realesIniciados: false }), true);
  assert.equal(Logica.aceptarRelleno({ realesIniciados: true }), false);
});

test("silencioObjetivoMs espera mas si la frase no ha terminado o es un conector", () => {
  assert.equal(Logica.silencioObjetivoMs("quiero que"), 1800);
  assert.equal(Logica.silencioObjetivoMs("voy a ir, pero"), 1800);
  assert.equal(Logica.silencioObjetivoMs("porque"), 1800);
  assert.equal(Logica.silencioObjetivoMs("aunque"), 1800);
  assert.equal(Logica.silencioObjetivoMs("si"), 1800);
  assert.equal(Logica.silencioObjetivoMs("¿Y?"), 1800);
  assert.equal(Logica.silencioObjetivoMs("hola."), 900);
  assert.equal(Logica.silencioObjetivoMs("hola"), 1300);
  assert.equal(Logica.silencioObjetivoMs("¿Que tal?"), 900);
  assert.equal(Logica.silencioObjetivoMs(""), 1300);
  assert.equal(Logica.silencioObjetivoMs("quiero que", { conectorMs: 2000 }), 2000);
  assert.equal(Logica.esConector("que"), true);
  assert.equal(Logica.esConector("qué"), false);
});

test("pareceVoz distingue voz de tos, respiracion y silencio", () => {
  const base = {
    umbral: 0.018,
    umbralBanda: 0.008,
    ratioMinimo: 0.7,
    ratioFormanteMinimo: 0.9,
  };
  assert.equal(
    Logica.pareceVoz({
      ...base,
      rms: 0.06,
      bandaVoz: 0.05,
      bandaBajaVoz: 0.06,
      bandaAlta: 0.01,
      bandaBaja: 0.005,
    }),
    true,
  );
  // voz con sibilantes: banda alta fuerte pero los formantes siguen mandando
  assert.equal(
    Logica.pareceVoz({
      ...base,
      rms: 0.05,
      bandaVoz: 0.03,
      bandaBajaVoz: 0.035,
      bandaAlta: 0.03,
      bandaBaja: 0.01,
    }),
    true,
  );
  // tos: transitorio con mas energia en altas que en voz
  assert.equal(
    Logica.pareceVoz({
      ...base,
      rms: 0.09,
      bandaVoz: 0.04,
      bandaBajaVoz: 0.035,
      bandaAlta: 0.06,
      bandaBaja: 0.01,
    }),
    false,
  );
  // respiracion fuerte: sibilante y sin formantes
  assert.equal(
    Logica.pareceVoz({
      ...base,
      rms: 0.03,
      bandaVoz: 0.012,
      bandaBajaVoz: 0.012,
      bandaAlta: 0.03,
      bandaBaja: 0.02,
    }),
    false,
  );
  // respiracion de ruido blanco: plano, sin formantes
  assert.equal(
    Logica.pareceVoz({
      ...base,
      rms: 0.04,
      bandaVoz: 0.03,
      bandaBajaVoz: 0.03,
      bandaAlta: 0.03,
      bandaBaja: 0.01,
    }),
    false,
  );
  assert.equal(
    Logica.pareceVoz({
      ...base,
      rms: 0.005,
      bandaVoz: 0.03,
      bandaBajaVoz: 0.03,
      bandaAlta: 0.01,
      bandaBaja: 0.01,
    }),
    false,
  );
});

test("debeIniciarGrabacion exige mas tiempo si el asistente esta hablando", () => {
  assert.equal(
    Logica.debeIniciarGrabacion({ msCandidato: 219, asistenteHablando: false }),
    false,
  );
  assert.equal(
    Logica.debeIniciarGrabacion({ msCandidato: 220, asistenteHablando: false }),
    true,
  );
  assert.equal(
    Logica.debeIniciarGrabacion({ msCandidato: 299, asistenteHablando: true }),
    false,
  );
  assert.equal(
    Logica.debeIniciarGrabacion({ msCandidato: 300, asistenteHablando: true }),
    true,
  );
});

test("umbralRuido calibra entre minimo y maximo", () => {
  assert.equal(Logica.umbralRuido([]), 0.010);
  assert.equal(Logica.umbralRuido([0.002, 0.003, 0.0025, 0.004]), 0.010);
  assert.equal(Logica.umbralRuido([0.01, 0.012, 0.009, 0.011, 0.0105]), 0.03);
  assert.equal(Logica.umbralRuido([0.08, 0.09, 0.1, 0.085]), 0.03);
});

test("esTransicionRellenoReal detecta relleno seguido de real", () => {
  assert.equal(
    Logica.esTransicionRellenoReal({ origen: "relleno" }, [{ origen: "real" }]),
    true,
  );
  assert.equal(
    Logica.esTransicionRellenoReal({ origen: "real" }, [{ origen: "real" }]),
    false,
  );
  assert.equal(
    Logica.esTransicionRellenoReal({ origen: "relleno" }, [{ origen: "relleno" }]),
    false,
  );
  assert.equal(Logica.esTransicionRellenoReal({ origen: "relleno" }, []), false);
  assert.equal(Logica.esTransicionRellenoReal(null, [{ origen: "real" }]), false);
});

test("pareceEco detecta cuando el microfono capta la voz del asistente", () => {
  const asistente =
    "Tambien era un tipo tan raro que se clavo una aguja en el ojo para experimentar.";
  assert.equal(
    Logica.pareceEco(
      "también era un tipo tan raro que se clavó una aguja en el ojo",
      asistente,
    ),
    true,
  );
  assert.equal(Logica.pareceEco("para, espera un momento", asistente), false);
  assert.equal(Logica.pareceEco("hola", "hola que tal estas"), false);
  assert.equal(Logica.pareceEco("", asistente), false);
  assert.equal(Logica.pareceEco("en el ojo", asistente), false);
  assert.equal(Logica.pareceEco("una aguja en el ojo", asistente), true);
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
