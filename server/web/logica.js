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

  function debeSoltarReales(cantidad, esFin, duracionMs = 0, minimoMs = 7500) {
    if (cantidad <= 0) {
      return false;
    }
    if (esFin) {
      return true;
    }
    return cantidad >= 2 && duracionMs >= minimoMs;
  }

  function aceptarRelleno({ realesIniciados }) {
    return !realesIniciados;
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

  function silencioObjetivoMs(texto, { baseMs = 500, conectorMs = 1500 } = {}) {
    return esConector(texto) ? conectorMs : baseMs;
  }

  return {
    elegirBackchannel,
    umbralVad,
    debeDispararBackchannel,
    debeSoltarReales,
    aceptarRelleno,
    ultimaPalabra,
    esConector,
    silencioObjetivoMs,
  };
});
