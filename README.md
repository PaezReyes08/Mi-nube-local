# ☁️ Mi Nube Local

[![Apoyar en Ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/paezreyes08)

Servidor de archivos HTTP ligero y de alto rendimiento para redes locales (LAN). Permite transferir, organizar y compartir archivos entre tu PC con Windows y tus dispositivos móviles o tabletas sin depender de internet ni cables.

---

## 📥 Descarga Rápida (Windows)

No necesitas instalar Python ni configurar dependencias para usar el programa:

1. Ve a la sección de **[Releases](https://github.com/PaezReyes08/Mi-nube-local/releases/latest)**.
2. Descarga el archivo **`MiNubeLocal.exe`**.
3. Ejecútalo directamente (si Windows SmartScreen muestra un aviso por ser una aplicación independiente, haz clic en **Más información** -> **Ejecutar de todas formas**).

---

## ✨ Características Principales

* **Transferencia ultrarrápida por Wi-Fi / LAN:** Aprovecha la velocidad máxima de tu red local sin consumir datos móviles ni subir archivos a servidores externos.
* **Acceso multiplataforma:** Funciona desde cualquier navegador web en Android, iOS, Windows, macOS o Linux.
* **Conexión instantánea por QR:** Genera un código QR en pantalla para abrir tu nube local desde el celular con un solo escaneo.
* **Ejecutable portable:** Todo empaquetado en un único archivo `.exe` listo para usar.

---

## 🚀 Cómo usarlo

1. Abre **`MiNubeLocal.exe`** en tu computadora con Windows.
2. Selecciona la carpeta que deseas compartir en tu red local.
3. Escanea el código QR con tu teléfono (asegúrate de estar conectado a la misma red Wi-Fi) o ingresa la dirección IP local que muestra la aplicación en tu navegador.
4. Sube, descarga o explora tus archivos al instante.

---

## 🛠️ Ejecución desde el código fuente (Opcional)

Si eres desarrollador y deseas modificar o ejecutar el proyecto desde Python:

```bash
git clone [https://github.com/PaezReyes08/Mi-nube-local.git](https://github.com/PaezReyes08/Mi-nube-local.git)
cd Mi-nube-local
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python main.py
