/* Asistente de voz en el navegador. JavaScript puro, sin build. */
"use strict";

const $ = (id) => document.getElementById(id);

const ui = {
  conversacion: $("conversacion"),
  conexion: $("conexion"),
  estado: document.querySelector(".estado"),
  estadoTexto: $("estadoTexto"),
  botonHablar: $("botonHablar"),
  botonManos: $("botonManos"),
  botonParar: $("botonParar"),
  botonInstalar: $("botonInstalar"),
  selectVoz: $("selectVoz"),
  selectModelo: $("selectModelo"),
  avisoVoz: $("avisoVoz"),
  avisos: $("avisos"),
};

const CLAVE_VOZ = "voicechat.voz3";
const CLAVE_MODELO = "voicechat.modelo";
const SILENCIO_BASE_MS = 500;
const SILENCIO_CONECTOR_MS = 1500;
const PARCIAL_PEDIR_MS = 350;

// WAV de 1 muestra en silencio: sirve para desbloquear el audio en iOS.
const SILENCIO =
  "data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEAgD4AAAB9AAACABAAZGF0YQAAAAA=";

const CANDIDATOS_MIME = [
  "audio/webm;codecs=opus",
  "audio/webm",
  "audio/ogg;codecs=opus",
  "audio/mp4",
  "audio/mpeg",
];

const estado = {
  ws: null,
  reintento: 0,
  grabador: null,
  flujo: null,
  trozos: [],
  quieroGrabar: false,
  descartar: false,
  grabando: false,
  desbloqueado: false,
  cola: [],
  actual: null,
  burbuja: null,
  conectado: false,
  esperandoAudio: false,
  voz: "voz",
  modelo: "",
  instalacion: null,
  backchannel: {
    sonidos: [],
    ultimo: null,
    audio: null,
    reproduciendo: false,
  },
  bufferReal: [],
  realesIniciados: false,
  vad: {
    activo: false,
    ctx: null,
    analizador: null,
    flujo: null,
    datos: null,
    intervalo: null,
    hablando: false,
    ultimoRuido: 0,
    candidatoDesde: 0,
    vozDesde: 0,
    backchannelHecho: false,
    parcialId: 0,
    parcialPedido: false,
    parcialDecision: "",
    parcialEsperaHasta: 0,
    umbral: 0.018,
    umbralHablando: 0.055,
    silencioMs: 750,
  },
};

// ---------------------------------------------------------------------------
//  Pintado
// ---------------------------------------------------------------------------

const TEXTOS_ESTADO = {
  listo: "Listo",
  grabando: "Grabando... suelta para enviar",
  transcribiendo: "Transcribiendo...",
  pensando: "Pensando...",
  hablando: "Hablando...",
  error: "Con problemas",
};

function pintarEstado(valor) {
  const limpio = TEXTOS_ESTADO[valor] ? valor : "listo";
  ui.estado.dataset.estado = limpio;
  ui.estadoTexto.textContent = TEXTOS_ESTADO[limpio];
  ui.botonParar.disabled = !estado.conectado;
  ui.botonHablar.dataset.grabando = estado.grabando ? "si" : "no";
  ui.botonHablar.textContent = estado.grabando
    ? "Te escucho... suelta"
    : "Manten para hablar";
}

function aviso(texto, segundos = 6) {
  const caja = document.createElement("div");
  caja.className = "aviso";
  caja.textContent = texto;
  ui.avisos.appendChild(caja);
  setTimeout(() => caja.remove(), segundos * 1000);
}

function alFondo() {
  const cerca =
    ui.conversacion.scrollHeight -
      ui.conversacion.scrollTop -
      ui.conversacion.clientHeight <
    140;
  if (cerca) {
    ui.conversacion.scrollTop = ui.conversacion.scrollHeight;
  }
}

function burbuja(clase, texto) {
  const nodo = document.createElement("div");
  nodo.className = "turno " + clase;
  nodo.textContent = texto || "";
  ui.conversacion.appendChild(nodo);
  alFondo();
  return nodo;
}

function burbujaTu(texto) {
  burbuja("turno--tu", texto);
}

function burbujaYo() {
  estado.burbuja = burbuja("turno--yo turno--escribiendo", "");
  return estado.burbuja;
}

function burbujaError(texto) {
  burbuja("turno--error", texto);
}

function anadirToken(texto) {
  if (!estado.burbuja) {
    burbujaYo();
  }
  estado.burbuja.textContent += texto;
  estado.burbuja.classList.add("turno--escribiendo");
  alFondo();
}

function cerrarBurbuja() {
  if (estado.burbuja) {
    estado.burbuja.classList.remove("turno--escribiendo");
  }
  estado.burbuja = null;
}

// ---------------------------------------------------------------------------
//  Audio de vuelta
// ---------------------------------------------------------------------------

function base64ABytes(b64) {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i += 1) {
    bytes[i] = bin.charCodeAt(i);
  }
  return bytes;
}

function desbloquearAudio() {
  if (estado.desbloqueado) {
    return;
  }
  const prueba = new Audio(SILENCIO);
  const resultado = prueba.play();
  if (resultado && typeof resultado.catch === "function") {
    resultado.catch(() => {});
  }
  estado.desbloqueado = true;
}

function crearUrlAudio(b64, formato) {
  const tipo = formato === "wav" ? "audio/wav" : "audio/mpeg";
  const blob = new Blob([base64ABytes(b64)], { type: tipo });
  return URL.createObjectURL(blob);
}

function iniciarReales() {
  if (estado.grabando || estado.bufferReal.length === 0) {
    return;
  }
  estado.realesIniciados = true;
  pararReproduccion(); // los reales mandan: fuera rellenos actuales/encolados
  for (const item of estado.bufferReal.splice(0)) {
    estado.cola.push(crearUrlAudio(item.b64, item.formato));
  }
  reproducirSiguiente();
}

function soltarRealesAlFin() {
  if (estado.bufferReal.length > 0) {
    iniciarReales();
  }
}

function reiniciarAudioTurno() {
  pararReproduccion();
  estado.bufferReal.length = 0;
  estado.realesIniciados = false;
}

function encolarAudio(b64, formato, origen, duracion) {
  if (estado.grabando) {
    return; // barge-in: mientras hablas, lo que llegue tarde se descarta
  }
  if (origen === "relleno") {
    if (!LogicaVoz.aceptarRelleno({ realesIniciados: estado.realesIniciados })) {
      return; // ya arrancaron los reales
    }
    pararBackchannel();
    estado.cola.push(crearUrlAudio(b64, formato));
    reproducirSiguiente();
    return;
  }
  if (estado.voz !== "voz") {
    pararBackchannel();
    estado.cola.push(crearUrlAudio(b64, formato));
    reproducirSiguiente();
    return;
  }
  if (estado.realesIniciados) {
    pararBackchannel();
    estado.cola.push(crearUrlAudio(b64, formato));
    reproducirSiguiente();
    return;
  }
  estado.bufferReal.push({ b64, formato, duracion: Number(duracion) || 0 });
  const duracionBufferMs = estado.bufferReal.reduce(
    (total, item) => total + (item.duracion || 0) * 1000,
    0,
  );
  if (LogicaVoz.debeSoltarReales(estado.bufferReal.length, false, duracionBufferMs)) {
    iniciarReales();
  }
}

function reproducirSiguiente() {
  if (estado.actual || estado.cola.length === 0) {
    return;
  }
  pararBackchannel();
  const url = estado.cola.shift();
  const audio = new Audio(url);
  estado.actual = { audio, url };
  const liberar = () => {
    if (!estado.actual || estado.actual.audio !== audio) {
      return;
    }
    URL.revokeObjectURL(url);
    estado.actual = null;
    reproducirSiguiente();
  };
  audio.onended = liberar;
  audio.onerror = liberar;
  const intento = audio.play();
  if (intento && typeof intento.catch === "function") {
    intento.catch(() => {
      if (estado.actual && estado.actual.audio === audio) {
        aviso("El navegador ha bloqueado el audio: toca la pantalla y vuelve a hablar.");
      }
      liberar();
    });
  }
  pintarEstado("hablando");
}

function pararReproduccion() {
  pararBackchannel();
  if (estado.actual) {
    const { audio, url } = estado.actual;
    audio.onended = null;
    audio.onerror = null;
    try {
      audio.pause();
      audio.currentTime = 0;
    } catch (e) {
      /* da igual, se tira igualmente */
    }
    URL.revokeObjectURL(url);
    estado.actual = null;
  }
  estado.cola.forEach((url) => URL.revokeObjectURL(url));
  estado.cola.length = 0;
}

function pararBackchannel() {
  const bc = estado.backchannel;
  if (bc.audio) {
    const audio = bc.audio;
    audio.onended = null;
    audio.onerror = null;
    try {
      audio.pause();
    } catch (e) {
      /* da igual */
    }
    bc.audio = null;
  }
  bc.reproduciendo = false;
}

function reproducirBackchannel() {
  const bc = estado.backchannel;
  const url = LogicaVoz.elegirBackchannel(bc.sonidos, bc.ultimo);
  if (!url) {
    return;
  }
  bc.ultimo = url;
  const audio = new Audio(url);
  bc.audio = audio;
  bc.reproduciendo = true;
  const soltar = () => {
    if (bc.audio === audio) {
      bc.audio = null;
      bc.reproduciendo = false;
    }
  };
  audio.onended = soltar;
  audio.onerror = soltar;
  const intento = audio.play();
  if (intento && typeof intento.catch === "function") {
    intento.catch(soltar);
  }
}

async function cargarBackchannels() {
  try {
    const respuesta = await fetch("./api/backchannels", { cache: "no-store" });
    if (!respuesta.ok) {
      return;
    }
    const datos = await respuesta.json();
    if (Array.isArray(datos.sonidos)) {
      estado.backchannel.sonidos = datos.sonidos;
    }
  } catch (e) {
    /* sin backchannels se sigue funcionando igual */
  }
}

// ---------------------------------------------------------------------------
//  WebSocket
// ---------------------------------------------------------------------------

function urlSocket() {
  const esquema = location.protocol === "https:" ? "wss://" : "ws://";
  return esquema + location.host + "/ws";
}

function enviarJson(datos) {
  if (estado.ws && estado.ws.readyState === WebSocket.OPEN) {
    estado.ws.send(JSON.stringify(datos));
    return true;
  }
  return false;
}

function enviarConfig() {
  enviarJson({ tipo: "config", voz: estado.voz, modelo: estado.modelo });
}

function pintarConexion(conectado, texto) {
  estado.conectado = conectado;
  ui.conexion.dataset.estado = conectado ? "si" : "no";
  ui.conexion.textContent = texto;
  pintarEstado(estado.grabando ? "grabando" : "listo");
}

function conectar() {
  pintarConexion(false, "conectando...");
  let ws;
  try {
    ws = new WebSocket(urlSocket());
  } catch (e) {
    programarReintento();
    return;
  }
  estado.ws = ws;
  ws.binaryType = "arraybuffer";

  ws.onopen = () => {
    estado.reintento = 0;
    pintarConexion(true, "conectado");
    enviarConfig();
  };

  ws.onclose = () => {
    pintarConexion(false, "sin conexion");
    programarReintento();
  };

  ws.onerror = () => {
    pintarConexion(false, "sin conexion");
  };

  ws.onmessage = (evento) => {
    if (typeof evento.data !== "string") {
      return;
    }
    let datos;
    try {
      datos = JSON.parse(evento.data);
    } catch (e) {
      return;
    }
    gestionarMensaje(datos);
  };
}

function programarReintento() {
  estado.reintento = Math.min(estado.reintento + 1, 5);
  const espera = 500 * estado.reintento;
  pintarConexion(false, "reintentando en " + Math.round(espera / 1000) + "s");
  setTimeout(conectar, espera);
}

function gestionarMensaje(datos) {
  switch (datos.tipo) {
    case "transcripcion":
      cerrarBurbuja();
      burbujaTu(datos.texto || "(no te he entendido)");
      break;
    case "token":
      anadirToken(datos.texto || "");
      break;
    case "audio":
      cerrarBurbuja();
      encolarAudio(datos.datos, datos.formato, datos.origen, datos.duracion);
      break;
    case "parcial":
      gestionarParcial(datos);
      break;
    case "estado":
      if (datos.valor === "transcribiendo" || datos.valor === "pensando") {
        pintarEstado(datos.valor);
      } else if (datos.valor === "hablando" && !estado.grabando) {
        pintarEstado("hablando");
      }
      break;
    case "fin":
      cerrarBurbuja();
      // Si estas grabando, el "fin" es del turno anterior: no toques el estado.
      if (!estado.grabando) {
        soltarRealesAlFin();
        if (!estado.actual && estado.cola.length === 0) {
          pintarEstado("listo");
        }
      }
      break;
    case "error":
      aviso(datos.mensaje || "Ha fallado algo.", 9);
      burbujaError(datos.mensaje || "Ha fallado algo.");
      break;
    case "config":
      aplicarConfigServidor(datos);
      break;
    default:
      break;
  }
}

// ---------------------------------------------------------------------------
//  Grabacion push-to-talk
// ---------------------------------------------------------------------------

function mimeElegido() {
  if (typeof MediaRecorder === "undefined") {
    return "";
  }
  for (const tipo of CANDIDATOS_MIME) {
    if (MediaRecorder.isTypeSupported(tipo)) {
      return tipo;
    }
  }
  return "";
}

function enviarAudio(blob) {
  if (!blob || blob.size < 1200) {
    aviso("No se ha grabado nada. Manten un momento mas y vuelve a probar.");
    pintarEstado("listo");
    return;
  }
  if (!estado.ws || estado.ws.readyState !== WebSocket.OPEN) {
    aviso("No hay conexion con el servidor, no puedo enviar el audio.");
    pintarEstado("listo");
    return;
  }
  estado.bufferReal.length = 0;
  estado.realesIniciados = false;
  reiniciarParcial();
  estado.ws.send(blob);
  pintarEstado("transcribiendo");
}

async function empezarGrabacion() {
  if (estado.grabando) {
    return;
  }
  estado.quieroGrabar = true;
  desbloquearAudio();
  reiniciarAudioTurno();
  reiniciarParcial();
  enviarJson({ tipo: "cancelar" });

  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    aviso("Este navegador no da acceso al microfono. Prueba con Chrome o Safari.");
    return;
  }
  let flujo;
  try {
    flujo = await navigator.mediaDevices.getUserMedia({
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
        channelCount: 1,
      },
    });
  } catch (e) {
    aviso("No puedo abrir el microfono (" + (e.name || e.message || "error") + ").");
    return;
  }
  if (!estado.quieroGrabar) {
    flujo.getTracks().forEach((pista) => pista.stop());
    return;
  }

  let grabador;
  try {
    const mime = mimeElegido();
    grabador = mime ? new MediaRecorder(flujo, { mimeType: mime }) : new MediaRecorder(flujo);
  } catch (e) {
    flujo.getTracks().forEach((pista) => pista.stop());
    aviso("El navegador no sabe grabar audio con MediaRecorder.");
    return;
  }

  estado.flujo = flujo;
  estado.grabador = grabador;
  estado.trozos = [];
  estado.grabando = true;

  grabador.ondataavailable = (evento) => {
    if (evento.data && evento.data.size > 0) {
      estado.trozos.push(evento.data);
    }
  };
  grabador.onstop = () => {
    const tipo = grabador.mimeType || "audio/webm";
    const blob = new Blob(estado.trozos, { type: tipo });
    estado.trozos = [];
    if (estado.flujo) {
      estado.flujo.getTracks().forEach((pista) => pista.stop());
      estado.flujo = null;
    }
    estado.grabador = null;
    estado.grabando = false;
    if (estado.descartar) {
      estado.descartar = false; // nos han dado a "Parar": esto no se envia
      pintarEstado("listo");
      return;
    }
    enviarAudio(blob);
  };

  grabador.start(250);
  pintarEstado("grabando");
  if (navigator.vibrate) {
    navigator.vibrate(20);
  }
}

function pararGrabacion() {
  estado.quieroGrabar = false;
  reiniciarParcial();
  if (!estado.grabando || !estado.grabador) {
    return;
  }
  try {
    estado.grabador.stop();
  } catch (e) {
    estado.grabando = false;
    pintarEstado("listo");
  }
}

function pararTodo() {
  estado.quieroGrabar = false;
  reiniciarParcial();
  if (estado.grabando && estado.grabador) {
    estado.descartar = true; // corta en seco: este audio no se envia
    try {
      estado.grabador.stop();
    } catch (e) {
      estado.grabando = false;
      estado.descartar = false;
    }
  }
  reiniciarAudioTurno();
  enviarJson({ tipo: "cancelar" });
  cerrarBurbuja();
  pintarEstado("listo");
}

// ---------------------------------------------------------------------------
//  Manos libres: VAD en el navegador
// ---------------------------------------------------------------------------

function vadPintar(activo) {
  if (!ui.botonManos) {
    return;
  }
  ui.botonManos.classList.toggle("activo", activo);
  ui.botonManos.textContent = activo ? "Manos libres ON" : "Manos libres";
}

async function vadArrancar() {
  if (estado.vad.activo) {
    return;
  }
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    aviso("Este navegador no da microfono; usa el boton de hablar.");
    return;
  }
  desbloquearAudio();
  let flujo;
  try {
    flujo = await navigator.mediaDevices.getUserMedia({
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
        channelCount: 1,
      },
    });
  } catch (e) {
    aviso("No puedo abrir el microfono (" + (e.name || e.message || "error") + ").");
    return;
  }
  const Ctx = window.AudioContext || window.webkitAudioContext;
  if (!Ctx) {
    flujo.getTracks().forEach((p) => p.stop());
    aviso("Este navegador no soporta analisis de audio; usa el boton.");
    return;
  }
  const ctx = new Ctx();
  const fuente = ctx.createMediaStreamSource(flujo);
  const analizador = ctx.createAnalyser();
  analizador.fftSize = 1024;
  fuente.connect(analizador);

  estado.vad.flujo = flujo;
  estado.vad.ctx = ctx;
  estado.vad.analizador = analizador;
  estado.vad.datos = new Float32Array(analizador.fftSize);
  estado.vad.hablando = false;
  estado.vad.ultimoRuido = 0;
  estado.vad.candidatoDesde = 0;
  estado.vad.vozDesde = 0;
  estado.vad.backchannelHecho = false;
  estado.vad.parcialId += 1;
  estado.vad.parcialPedido = false;
  estado.vad.parcialDecision = "";
  estado.vad.parcialEsperaHasta = 0;
  estado.vad.activo = true;
  estado.vad.intervalo = setInterval(vadTick, 60);
  vadPintar(true);
  aviso("Manos libres activado: habla y te escucho solo.", 4);
}

function vadParar() {
  if (estado.vad.intervalo) {
    clearInterval(estado.vad.intervalo);
  }
  if (estado.vad.ctx) {
    try {
      estado.vad.ctx.close();
    } catch (e) {
      /* da igual */
    }
  }
  if (estado.vad.flujo) {
    estado.vad.flujo.getTracks().forEach((p) => p.stop());
  }
  estado.vad.parcialId += 1;
  estado.vad = Object.assign(estado.vad, {
    activo: false,
    ctx: null,
    analizador: null,
    flujo: null,
    datos: null,
    intervalo: null,
    hablando: false,
    parcialPedido: false,
    parcialDecision: "",
    parcialEsperaHasta: 0,
  });
  vadPintar(false);
}

function reiniciarParcial() {
  const v = estado.vad;
  v.parcialId += 1;
  v.parcialPedido = false;
  v.parcialDecision = "";
  v.parcialEsperaHasta = 0;
}

function pedirParcial() {
  const v = estado.vad;
  if (v.parcialPedido || !estado.grabador || !estado.trozos.length) {
    return false;
  }
  const tipo = estado.grabador.mimeType || "audio/webm";
  const blob = new Blob(estado.trozos, { type: tipo });
  if (blob.size < 1200 || blob.size > 24 * 1024 * 1024) {
    return false;
  }
  v.parcialPedido = true;
  v.parcialDecision = "";
  const id = ++v.parcialId;
  v.parcialEsperaHasta = v.ultimoRuido + SILENCIO_CONECTOR_MS; // tope si no vuelve
  const fallar = () => {
    if (estado.vad.parcialId === id) {
      estado.vad.parcialPedido = false;
      estado.vad.parcialDecision = "esperar";
      estado.vad.parcialEsperaHasta = estado.vad.ultimoRuido + 750;
    }
  };
  blob
    .arrayBuffer()
    .then((buffer) => {
      if (estado.vad.parcialId !== id) {
        return;
      }
      const bytes = new Uint8Array(buffer);
      let binario = "";
      const paso = 0x8000;
      for (let i = 0; i < bytes.length; i += paso) {
        binario += String.fromCharCode.apply(null, bytes.subarray(i, i + paso));
      }
      if (!enviarJson({ tipo: "parcial", id, datos: btoa(binario) })) {
        fallar();
      }
    })
    .catch(fallar);
  return true;
}

function gestionarParcial(datos) {
  const v = estado.vad;
  if (!v.activo || !v.hablando || !estado.grabando) {
    return;
  }
  if (datos.id !== v.parcialId || v.parcialDecision) {
    return;
  }
  const texto = String(datos.texto || "").trim();
  if (!texto) {
    v.parcialDecision = "esperar";
    v.parcialEsperaHasta = v.ultimoRuido + 750;
    return;
  }
  if (LogicaVoz.esConector(texto)) {
    v.parcialDecision = "esperar";
    v.parcialEsperaHasta =
      v.ultimoRuido + LogicaVoz.silencioObjetivoMs(texto, {
        baseMs: SILENCIO_BASE_MS,
        conectorMs: SILENCIO_CONECTOR_MS,
      });
  } else {
    v.parcialDecision = "cerrar";
  }
}

function vadTick() {
  const v = estado.vad;
  if (!v.activo || !v.analizador) {
    return;
  }
  v.analizador.getFloatTimeDomainData(v.datos);
  let suma = 0;
  for (let i = 0; i < v.datos.length; i += 1) {
    suma += v.datos[i] * v.datos[i];
  }
  const rms = Math.sqrt(suma / v.datos.length);
  const ahora = performance.now();
  const asistenteHablando = Boolean(estado.actual) || estado.cola.length > 0;
  const umbral = LogicaVoz.umbralVad({
    asistenteHablando,
    backchannelSonando: estado.backchannel.reproduciendo,
    umbral: v.umbral,
    umbralHablando: v.umbralHablando,
  });

  if (rms > umbral) {
    v.ultimoRuido = ahora;
    if (v.parcialPedido || v.parcialDecision || v.parcialEsperaHasta) {
      reiniciarParcial();
    }
    if (!v.candidatoDesde) {
      v.candidatoDesde = ahora;
    }
    // pide 180 ms de voz seguida para no dispararse con un golpe de mesa
    if (!v.hablando && !estado.grabando && ahora - v.candidatoDesde > 180) {
      v.hablando = true;
      v.vozDesde = v.candidatoDesde;
      v.backchannelHecho = false;
      empezarGrabacion(); // hace barge-in y corta la reproduccion
    }
    if (
      v.hablando &&
      LogicaVoz.debeDispararBackchannel({
        msVoz: ahora - v.vozDesde,
        asistenteHablando,
        yaDisparado: v.backchannelHecho,
      })
    ) {
      v.backchannelHecho = true;
      reproducirBackchannel();
    }
  } else {
    v.candidatoDesde = 0;
    if (v.hablando && !estado.backchannel.reproduciendo) {
      const silencio = ahora - v.ultimoRuido;
      if (!v.parcialPedido && !v.parcialDecision && silencio >= PARCIAL_PEDIR_MS) {
        if (!pedirParcial()) {
          v.parcialDecision = "esperar";
          v.parcialEsperaHasta = v.ultimoRuido + 750;
        }
      }
      const decidido =
        (v.parcialDecision === "cerrar" && silencio >= SILENCIO_BASE_MS) ||
        ((v.parcialDecision === "esperar" ||
          (v.parcialPedido && !v.parcialDecision)) &&
          ahora >= v.parcialEsperaHasta);
      if (decidido) {
        v.hablando = false;
        v.backchannelHecho = false;
        reiniciarParcial();
        if (estado.grabando) {
          pararGrabacion();
        }
      }
    }
  }
}

// ---------------------------------------------------------------------------
//  Ajustes (voz y modelo)
// ---------------------------------------------------------------------------

function rellenarSelect(select, opciones, valor) {
  select.innerHTML = "";
  opciones.forEach((opcion) => {
    const nodo = document.createElement("option");
    nodo.value = opcion.id;
    nodo.textContent = opcion.nombre;
    select.appendChild(nodo);
  });
  if (valor) {
    select.value = valor;
  }
}

function actualizarAvisoVoz() {
  const opcion = (estado.opcionesVoz || []).find((v) => v.id === estado.voz);
  const texto = opcion && opcion.aviso ? opcion.aviso : "";
  ui.avisoVoz.textContent = texto;
  ui.avisoVoz.hidden = !texto;
}

function aplicarConfigServidor(datos) {
  if (Array.isArray(datos.voces) && datos.voces.length) {
    estado.opcionesVoz = datos.voces;
    rellenarSelect(ui.selectVoz, datos.voces, estado.voz);
  }
  if (Array.isArray(datos.modelos) && datos.modelos.length) {
    estado.opcionesModelo = datos.modelos;
    const elegido = datos.modelos.some((m) => m.id === estado.modelo)
      ? estado.modelo
      : datos.modelo_defecto || datos.modelos[0].id;
    estado.modelo = elegido;
    rellenarSelect(ui.selectModelo, datos.modelos, elegido);
  }
  if (datos.voz) {
    estado.voz = datos.voz;
    ui.selectVoz.value = datos.voz;
  }
  actualizarAvisoVoz();
}

async function cargarInfo() {
  try {
    const respuesta = await fetch("./api/info", { cache: "no-store" });
    if (!respuesta.ok) {
      throw new Error("estado " + respuesta.status);
    }
    const info = await respuesta.json();
    estado.opcionesVoz = info.voces || [];
    estado.opcionesModelo = info.modelos || [];
    const vozGuardada = localStorage.getItem(CLAVE_VOZ);
    if (vozGuardada && estado.opcionesVoz.some((v) => v.id === vozGuardada)) {
      estado.voz = vozGuardada;
    }
    const modeloGuardado = localStorage.getItem(CLAVE_MODELO);
    if (modeloGuardado && estado.opcionesModelo.some((m) => m.id === modeloGuardado)) {
      estado.modelo = modeloGuardado;
    } else {
      estado.modelo = info.modelo_defecto || (estado.opcionesModelo[0] || {}).id || "";
    }
    rellenarSelect(ui.selectVoz, estado.opcionesVoz, estado.voz);
    rellenarSelect(ui.selectModelo, estado.opcionesModelo, estado.modelo);
    actualizarAvisoVoz();
    if (!info.clave_openrouter) {
      aviso("El servidor no tiene OPENROUTER_API_KEY: el modelo no podra contestar.", 10);
    }
  } catch (e) {
    aviso("No puedo leer la configuracion del servidor. Sigo con los valores por defecto.");
  }
}

// ---------------------------------------------------------------------------
//  Eventos
// ---------------------------------------------------------------------------

function atarEventos() {
  ui.botonHablar.addEventListener("pointerdown", (evento) => {
    evento.preventDefault();
    desbloquearAudio();
    if (ui.botonHablar.setPointerCapture) {
      try {
        ui.botonHablar.setPointerCapture(evento.pointerId);
      } catch (e) {
        /* sin captura seguimos igual */
      }
    }
    empezarGrabacion();
  });

  // Con captura del puntero, soltar fuera del boton tambien llega aqui.
  ["pointerup", "pointercancel"].forEach((nombre) => {
    ui.botonHablar.addEventListener(nombre, () => pararGrabacion());
  });

  ui.botonHablar.addEventListener("contextmenu", (evento) => evento.preventDefault());

  ui.botonParar.addEventListener("click", pararTodo);

  if (ui.botonManos) {
    ui.botonManos.addEventListener("click", () => {
      if (estado.vad.activo) {
        vadParar();
        pararTodo();
        aviso("Manos libres desactivado.", 3);
      } else {
        vadArrancar();
      }
    });
  }

  document.addEventListener("keydown", (evento) => {
    if (evento.code === "Space" && !evento.repeat && evento.target === document.body) {
      evento.preventDefault();
      empezarGrabacion();
    }
  });

  document.addEventListener("keyup", (evento) => {
    if (evento.code === "Space" && evento.target === document.body) {
      evento.preventDefault();
      pararGrabacion();
    }
  });

  ui.selectVoz.addEventListener("change", () => {
    estado.voz = ui.selectVoz.value;
    localStorage.setItem(CLAVE_VOZ, estado.voz);
    actualizarAvisoVoz();
    enviarConfig();
  });

  ui.selectModelo.addEventListener("change", () => {
    estado.modelo = ui.selectModelo.value;
    localStorage.setItem(CLAVE_MODELO, estado.modelo);
    enviarConfig();
  });

  window.addEventListener("beforeinstallprompt", (evento) => {
    evento.preventDefault();
    estado.instalacion = evento;
    ui.botonInstalar.hidden = false;
  });

  ui.botonInstalar.addEventListener("click", async () => {
    if (!estado.instalacion) {
      return;
    }
    estado.instalacion.prompt();
    await estado.instalacion.userChoice;
    estado.instalacion = null;
    ui.botonInstalar.hidden = true;
  });

  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      pararTodo();
    }
  });
}

function registrarServiceWorker() {
  if (!("serviceWorker" in navigator)) {
    return;
  }
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("./sw.js").catch(() => {
      /* sin PWA se sigue pudiendo usar la web */
    });
  });
}

async function arrancar() {
  atarEventos();
  pintarEstado("listo");
  await cargarInfo();
  await cargarBackchannels();
  conectar();
  registrarServiceWorker();
}

arrancar();
