# Certificados locales para HTTPS

El repositorio **no incluye certificados ni claves privadas**: cada instalación
genera los suyos para la IP de su red local. La webapp usa HTTPS porque el
micrófono del navegador solo funciona en contexto seguro (HTTPS o `localhost`).

Los ficheros que generes aquí están ignorados por git; solo se versiona este
README.

## 1. Crear la CA local

```bash
cd certs
openssl req -x509 -newkey rsa:2048 -nodes \
  -keyout ca.key -out ca.crt -days 3650 \
  -subj "/C=ES/O=Local Voice Agent/CN=Local Voice Agent CA"
```

Guarda `ca.crt` para instalarlo en el móvil. `ca.key` es la llave maestra de tu
confianza local: **no la compartas**.

## 2. Crear el certificado del servidor

Sustituye `<IP-DEL-PC>` por la IP local del PC (por ejemplo `192.168.1.50`):

```bash
cat > san.cnf <<'EOF'
[v3_req]
subjectAltName=DNS:localhost,IP:127.0.0.1,IP:<IP-DEL-PC>
basicConstraints=CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
EOF

openssl req -newkey rsa:2048 -nodes \
  -keyout server.key -out server.csr \
  -subj "/C=ES/O=Local Voice Agent/CN=local-voice-agent.local"

openssl x509 -req -in server.csr -CA ca.crt -CAkey ca.key -CAcreateserial \
  -out server.crt -days 825 -sha256 -extfile san.cnf -extensions v3_req
```

Los servicios systemd esperan `certs/server.crt` y `certs/server.key`.

## 3. Instalar la CA en el móvil

**Android:** Ajustes > Seguridad > Cifrado y credenciales > Instalar un
certificado > Certificado de CA > elegir `ca.crt`.

**iPhone / iPad:** envía `ca.crt` al móvil, instala el perfil y activa la
confianza total en Ajustes > General > Información > Ajustes de confianza de
certificados.

Después abre `https://<IP-DEL-PC>:8899` y añade la PWA a la pantalla de inicio.
Si cambias de red o de IP, añade la nueva IP al SAN y regenera `server.crt`.

## Seguridad

- Las claves privadas (`*.key`) no se versionan ni se comparten.
- La webapp no tiene login: úsala solo en tu red local o VPN.
- Para revocar la CA, bórrala del almacén del móvil y del PC.
