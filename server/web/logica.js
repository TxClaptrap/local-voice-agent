/* Logica pura del cliente de voz: se puede probar con Node (tests/). */
(function (root, factory) {
  const api = factory();
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.LogicaVoz = api;
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  function elegirBackchannel(sonidos, ultimo, azar) {
    if (!Array.isArray(sonidos) || sonidos.length === 0) {
      return null;
    }
    const candidatos = sonidos.filter((s) => s !== ultimo);
    const lista = candidatos.length ? candidatos : sonidos;
    const r = typeof azar === "function" ? azar() : Math.random();
    const indice = Math.min(lista.length - 1, Math.floor(r * lista.length));
    return lista[Math.max(0, indice)];
  }

  function umbralVad({ asistenteHablando, backchannelSonando, umbral, umbralHablando }) {
    return asistenteHablando || backchannelSonando ? umbralHablando : umbral;
  }

  function debeDispararBackchannel({
    msVoz,
    asistenteHablando,
    yaDisparado,
    minimoMs = 1500,
  }) {
    return Boolean(
      !asistenteHablando && !yaDisparado && msVoz >= minimoMs,
    );
  }

  function debeSoltarReales(cantidad, esFin, duracionMs = 0, minimoMs = 2500) {
    if (cantidad <= 0) {
      return false;
    }
    if (esFin) {
      return true;
    }
    return cantidad >= 2 || duracionMs >= minimoMs;
  }

  function aceptarRelleno({ realesIniciados }) {
    return !realesIniciados;
  }

  function pareceVoz({
    rms,
    bandaVoz,
    bandaBajaVoz = bandaVoz,
    bandaAlta,
    bandaBaja = 0,
    umbral,
    umbralBanda = 0.008,
    ratioMinimo = 0.7,
    ratioFormanteMinimo = 0.9,
  }) {
    if (!(rms >= umbral)) {
      return false;
    }
    if (!(bandaVoz >= umbralBanda)) {
      return false;
    }
    const ratio = bandaVoz / (bandaAlta + 0.005);
    if (ratio < ratioMinimo) {
      return false;
    }
    const ratioFormante = bandaBajaVoz / (bandaAlta + 0.005);
    if (ratioFormante < ratioFormanteMinimo) {
      return false;
    }
    if (bandaBaja > bandaVoz * 1.5) {
      return false;
    }
    return true;
  }

  function debeIniciarGrabacion({
    msCandidato,
    asistenteHablando,
    minimoMs = 220,
    minimoHablandoMs = 300,
  }) {
    return msCandidato >= (asistenteHablando ? minimoHablandoMs : minimoMs);
  }

  function umbralRuido(muestras, { minimo = 0.010, maximo = 0.03, factor = 3 } = {}) {
    const validas = (Array.isArray(muestras) ? muestras : [])
      .filter((valor) => Number.isFinite(valor) && valor >= 0)
      .sort((a, b) => a - b);
    if (validas.length === 0) {
      return minimo;
    }
    const indice = Math.max(
      0,
      Math.min(validas.length - 1, Math.floor(validas.length * 0.2)),
    );
    return Math.max(minimo, Math.min(maximo, validas[indice] * factor));
  }

  function esTransicionRellenoReal(actual, cola) {
    return Boolean(
      actual &&
        actual.origen === "relleno" &&
        Array.isArray(cola) &&
        cola.length > 0 &&
        cola[0].origen === "real",
    );
  }

  function normalizarPalabras(texto) {
    return String(texto || "")
      .toLowerCase()
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/[^a-z0-9\s]/g, " ")
      .split(/\s+/)
      .filter(Boolean);
  }

  function pareceEco(textoAsr, textoAsistente) {
    const asr = normalizarPalabras(textoAsr);
    const asistente = new Set(normalizarPalabras(textoAsistente));
    if (asr.length < 4 || asistente.size === 0) {
      return false;
    }
    const coincidencias = asr.filter((palabra) => asistente.has(palabra)).length;
    return coincidencias / asr.length >= 0.7;
  }

  const CONECTORES = new Set(["y", "pero", "porque", "aunque", "que", "si"]);

  function limpiarPalabra(palabra) {
    return String(palabra || "")
      .toLowerCase()
      .replace(/[.,;:!?¡¿"'()\[\]{}«»…-]/g, "");
  }

  function ultimaPalabra(texto) {
    const partes = String(texto || "").trim().split(/\s+/);
    for (let i = partes.length - 1; i >= 0; i -= 1) {
      const limpia = limpiarPalabra(partes[i]);
      if (limpia) {
        return limpia;
      }
    }
    return "";
  }

  function esConector(texto) {
    return CONECTORES.has(ultimaPalabra(texto));
  }

  function silencioObjetivoMs(
    texto,
    { baseMs = 900, conectorMs = 1800, pausaMs = 1300, sinTextoMs = 1300 } = {},
  ) {
    const limpio = String(texto || "").trim();
    if (!limpio) {
      return sinTextoMs;
    }
    if (esConector(limpio)) {
      return conectorMs;
    }
    if (/[.!?…]$/.test(limpio)) {
      return baseMs;
    }
    return pausaMs;
  }

  return {
    elegirBackchannel,
    umbralVad,
    debeDispararBackchannel,
    debeSoltarReales,
    aceptarRelleno,
    pareceVoz,
    debeIniciarGrabacion,
    umbralRuido,
    esTransicionRellenoReal,
    pareceEco,
    ultimaPalabra,
    esConector,
    silencioObjetivoMs,
  };
});
