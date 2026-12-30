/* Service worker minimo: cachea los estaticos y NO toca /ws ni /api. */
"use strict";

const CACHE = "voicechat-v11";
const ESTATICOS = [
  "./",
  "./index.html",
  "./logica.js",
  "./app.js",
  "./style.css",
  "./manifest.webmanifest",
  "./iconos/icono-192.png",
  "./iconos/icono-512.png",
];

self.addEventListener("install", (evento) => {
  evento.waitUntil(
    caches
      .open(CACHE)
      .then((cache) => cache.addAll(ESTATICOS))
      .catch(() => undefined)
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (evento) => {
  evento.waitUntil(
    caches
      .keys()
      .then((claves) =>
        Promise.all(claves.filter((clave) => clave !== CACHE).map((clave) => caches.delete(clave))),
      )
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (evento) => {
  const peticion = evento.request;
  if (peticion.method !== "GET") {
    return;
  }
  const url = new URL(peticion.url);
  if (url.origin !== self.location.origin) {
    return;
  }
  // El socket, la config y la salud van siempre a la red.
  if (
    url.pathname.startsWith("/ws") ||
    url.pathname.startsWith("/api/") ||
    url.pathname === "/salud"
  ) {
    return;
  }

  evento.respondWith(
    // Red primero (asi las mejoras llegan sin pelearse con la cache), y si no
    // hay red, lo guardado. Antes era al reves y el movil se quedaba clavado
    // con versiones viejas del JS y del CSS.
    fetch(peticion)
      .then((respuesta) => {
        if (respuesta && respuesta.status === 200 && respuesta.type === "basic") {
          const copia = respuesta.clone();
          caches.open(CACHE).then((cache) => cache.put(peticion, copia));
        }
        return respuesta;
      })
      .catch(() =>
        caches.match(peticion).then((guardado) => guardado || caches.match("./index.html")),
      ),
  );
});
