"""
Mi Nube Local - Servidor de Archivos HTTP en Red Local (LAN)
Transferencia directa por streaming (hasta 10 GB), clasificación automática y vista previa universal.
"""

import ctypes
import io
import mimetypes
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
import zipfile
from datetime import datetime
from pathlib import Path
from typing import List, Optional
from urllib.parse import unquote

import qrcode
import uvicorn
from fastapi import FastAPI, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from pydantic import BaseModel
from starlette.background import BackgroundTask

# --- 1. CONFIGURACIÓN DE RUTAS Y LÍMITES ---
MAX_UPLOAD_BYTES = 10 * 1024 * 1024 * 1024  # 10 GB
CHUNK_SIZE = 4 * 1024 * 1024  # 4 MB por bloque para no saturar la RAM
MAX_TEXT_PREVIEW_BYTES = 2 * 1024 * 1024  # 2 MB máximo para vista previa de código/texto


def resource_path(relative_path: str) -> str:
    try:
        base_path = sys._MEIPASS  # type: ignore[attr-defined]
    except Exception:
        base_path = os.path.abspath(".")
    return os.path.join(base_path, relative_path)


if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    BASE_DIR = Path(__file__).resolve().parent

app = FastAPI(title="Mi Nube Local")
CARPETA = BASE_DIR / "archivos"

SUBCARPETAS = ["Imagenes", "Documentos", "Videos", "Audios", "Otros"]
for sub in SUBCARPETAS:
    (CARPETA / sub).mkdir(parents=True, exist_ok=True)


class RenameRequest(BaseModel):
    categoria: str
    oldName: str
    newName: str


class MoveRequest(BaseModel):
    origenCategoria: str
    destinoCategoria: str
    nombre: str


class FileRef(BaseModel):
    categoria: str
    nombre: str


class BatchDeleteRequest(BaseModel):
    archivos: List[FileRef]


class BatchMoveRequest(BaseModel):
    destinoCategoria: str
    archivos: List[FileRef]


class OpenFolderRequest(BaseModel):
    categoria: Optional[str] = None
    nombre: Optional[str] = None


# --- 2. CLASIFICACIÓN AUTOMÁTICA Y SEGURIDAD ---
EXT_DOCUMENTOS = {
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
    ".txt", ".csv", ".md", ".rtf", ".odt", ".ods", ".odp", ".json", ".xml", ".log"
}
EXT_IMAGENES = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".bmp", ".ico", ".tiff", ".heic", ".heif"}
EXT_VIDEOS = {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".webm", ".flv", ".m4v"}
EXT_AUDIOS = {".mp3", ".wav", ".ogg", ".flac", ".aac", ".m4a", ".wma"}


def clasificar_archivo(nombre: str, mime: str) -> str:
    ext = Path(nombre).suffix.lower()
    if mime.startswith("image/") or ext in EXT_IMAGENES:
        return "Imagenes"
    if mime.startswith("video/") or ext in EXT_VIDEOS:
        return "Videos"
    if mime.startswith("audio/") or ext in EXT_AUDIOS:
        return "Audios"
    if (
        mime == "application/pdf"
        or mime.startswith("text/")
        or "document" in mime
        or "sheet" in mime
        or "presentation" in mime
        or ext in EXT_DOCUMENTOS
    ):
        return "Documentos"
    return "Otros"


def obtener_ip_local() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"


def validar_categoria(categoria: str) -> str:
    if categoria not in SUBCARPETAS:
        raise HTTPException(status_code=400, detail="Categoría de carpeta no válida")
    return categoria


def resolver_ruta_segura(categoria: str, nombre: str) -> Path:
    cat = validar_categoria(categoria)
    nombre_limpio = os.path.basename(nombre)
    if not nombre_limpio or nombre_limpio in {".", ".."}:
        raise HTTPException(status_code=400, detail="Nombre de archivo no válido")

    carpeta_cat = (CARPETA / cat).resolve()
    ruta = (carpeta_cat / nombre_limpio).resolve()
    if ruta.parent != carpeta_cat:
        raise HTTPException(status_code=403, detail="Acceso denegado")
    return ruta


def sanitizar_nombre_subida(nombre: str) -> str:
    base = os.path.basename(nombre)
    limpio = re.sub(r"[^\w\s\.\-\(\)\[\]áéíóúÁÉÍÓÚñÑ]", "_", base).strip()
    return limpio or f"archivo_{int(time.time())}"


@app.exception_handler(Exception)
async def internal_server_error_handler(request, exc):
    return JSONResponse(
        status_code=500,
        content={"mensaje": "Error Interno del Servidor (500)", "detalle": str(exc)},
    )


# --- 3. ENDPOINTS ---
@app.get("/", response_class=HTMLResponse)
async def inicio() -> str:
    with open(resource_path("index.html"), "r", encoding="utf-8") as f:
        return f.read()


@app.get("/ip")
async def get_ip() -> str:
    return obtener_ip_local()


@app.get("/storage")
async def get_storage() -> dict:
    total, usado, libre = shutil.disk_usage(CARPETA)
    return {
        "total": total,
        "usado": usado,
        "libre": libre,
        "porcentajeUsado": round((usado / total) * 100, 1) if total > 0 else 0,
    }


@app.get("/qr")
async def get_qr() -> Response:
    ip = obtener_ip_local()
    url = f"http://{ip}:8000"
    img = qrcode.make(url)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return Response(content=buf.getvalue(), media_type="image/png")


@app.get("/files")
async def listar() -> list[dict]:
    archivos: list[dict] = []

    for suelto in list(CARPETA.iterdir()):
        if suelto.is_file():
            mime_s, _ = mimetypes.guess_type(suelto)
            cat_destino = clasificar_archivo(suelto.name, mime_s or "")
            destino = CARPETA / cat_destino / suelto.name
            if destino.exists():
                destino = CARPETA / cat_destino / f"{suelto.stem}_{int(time.time())}{suelto.suffix}"
            suelto.rename(destino)

    for cat in SUBCARPETAS:
        carpeta_cat = CARPETA / cat
        carpeta_cat.mkdir(parents=True, exist_ok=True)
        for item in carpeta_cat.iterdir():
            if item.is_file():
                mime, _ = mimetypes.guess_type(item)
                stat = item.stat()
                archivos.append({
                    "nombre": item.name,
                    "categoria": cat,
                    "tamano": stat.st_size,
                    "mime": mime or "application/octet-stream",
                    "modificado": stat.st_mtime,
                })
    return archivos


@app.post("/upload")
async def subir(request: Request) -> dict:
    raw_filename = request.headers.get("X-File-Name")
    if raw_filename:
        nombre_original = unquote(raw_filename)
        nombre_seguro = sanitizar_nombre_subida(nombre_original)
        mime_detectado = request.headers.get("X-File-Type") or mimetypes.guess_type(nombre_seguro)[0] or ""
        categoria = clasificar_archivo(nombre_seguro, mime_detectado)

        carpeta_destino = CARPETA / categoria
        carpeta_destino.mkdir(parents=True, exist_ok=True)
        destino = carpeta_destino / nombre_seguro

        if destino.exists():
            sufijo = datetime.now().strftime("%H%M%S")
            destino = carpeta_destino / f"{destino.stem}_{sufijo}{destino.suffix}"

        bytes_escritos = 0
        try:
            with open(destino, "wb") as buffer:
                async for chunk in request.stream():
                    if not chunk:
                        continue
                    bytes_escritos += len(chunk)
                    if bytes_escritos > MAX_UPLOAD_BYTES:
                        raise HTTPException(
                            status_code=413,
                            detail="El archivo supera el límite máximo permitido de 10 GB",
                        )
                    buffer.write(chunk)
        except BaseException:
            if destino.exists():
                destino.unlink()
            raise

        if bytes_escritos == 0:
            if destino.exists():
                destino.unlink()
            raise HTTPException(status_code=400, detail="El archivo llegó vacío (0 bytes)")

        return {
            "mensaje": f'"{destino.name}" guardado en {categoria}',
            "archivos": [{"nombre": destino.name, "categoria": categoria}],
        }

    form = await request.form(max_part_size=MAX_UPLOAD_BYTES, max_files=500)
    files = form.getlist("files")
    if not files:
        raise HTTPException(status_code=400, detail="No se recibieron archivos")

    subidos = []
    for item in files:
        if not isinstance(item, UploadFile) or not item.filename:
            continue
        nombre_seguro = sanitizar_nombre_subida(item.filename)
        mime_detectado = item.content_type or mimetypes.guess_type(nombre_seguro)[0] or ""
        categoria = clasificar_archivo(nombre_seguro, mime_detectado)
        carpeta_destino = CARPETA / categoria
        carpeta_destino.mkdir(parents=True, exist_ok=True)
        destino = carpeta_destino / nombre_seguro
        if destino.exists():
            sufijo = datetime.now().strftime("%H%M%S")
            destino = carpeta_destino / f"{destino.stem}_{sufijo}{destino.suffix}"

        with open(destino, "wb") as buffer:
            while True:
                chunk = await item.read(CHUNK_SIZE)
                if not chunk:
                    break
                buffer.write(chunk)
        await item.close()
        subidos.append({"nombre": destino.name, "categoria": categoria})

    return {
        "mensaje": f"{len(subidos)} archivo(s) clasificado(s) y guardado(s)",
        "archivos": subidos,
    }


@app.post("/rename")
async def renombrar(payload: RenameRequest) -> dict:
    ruta_actual = resolver_ruta_segura(payload.categoria, payload.oldName)
    if not ruta_actual.is_file():
        raise HTTPException(status_code=404, detail="Archivo no encontrado")

    nuevo_nombre = sanitizar_nombre_subida(payload.newName)
    nueva_ruta = resolver_ruta_segura(payload.categoria, nuevo_nombre)

    if nueva_ruta.exists():
        raise HTTPException(status_code=409, detail="Ya existe un archivo con ese nombre en esta carpeta")

    ruta_actual.rename(nueva_ruta)
    return {"mensaje": "Archivo renombrado", "nuevoNombre": nuevo_nombre}


@app.post("/move")
async def mover_archivo(payload: MoveRequest) -> dict:
    ruta_origen = resolver_ruta_segura(payload.origenCategoria, payload.nombre)
    if not ruta_origen.is_file():
        raise HTTPException(status_code=404, detail="Archivo no encontrado")

    if payload.origenCategoria == payload.destinoCategoria:
        return {"mensaje": "El archivo ya está en esa carpeta"}

    ruta_destino = resolver_ruta_segura(payload.destinoCategoria, payload.nombre)
    if ruta_destino.exists():
        raise HTTPException(status_code=409, detail="Ya existe un archivo con ese nombre en la carpeta destino")

    ruta_origen.rename(ruta_destino)
    return {"mensaje": f"Movido a {payload.destinoCategoria}"}


@app.post("/batch-move")
async def mover_lote(payload: BatchMoveRequest) -> dict:
    destino_cat = validar_categoria(payload.destinoCategoria)
    movidos = 0
    for item in payload.archivos:
        if item.categoria == destino_cat:
            continue
        ruta_origen = resolver_ruta_segura(item.categoria, item.nombre)
        if not ruta_origen.is_file():
            continue
        ruta_destino = resolver_ruta_segura(destino_cat, item.nombre)
        if ruta_destino.exists():
            sufijo = datetime.now().strftime("%H%M%S")
            ruta_destino = resolver_ruta_segura(destino_cat, f"{ruta_origen.stem}_{sufijo}{ruta_origen.suffix}")
        ruta_origen.rename(ruta_destino)
        movidos += 1
    return {"mensaje": f"{movidos} archivo(s) movido(s) a {destino_cat}"}


@app.post("/batch-delete")
async def eliminar_lote(payload: BatchDeleteRequest) -> dict:
    eliminados = 0
    for item in payload.archivos:
        ruta = resolver_ruta_segura(item.categoria, item.nombre)
        if ruta.is_file():
            ruta.unlink()
            eliminados += 1
    return {"mensaje": f"{eliminados} archivo(s) eliminado(s)"}


@app.post("/open-folder")
async def abrir_carpeta_local(payload: OpenFolderRequest) -> dict:
    objetivo = CARPETA.resolve()
    seleccionar_archivo = False

    if payload.categoria and payload.categoria in SUBCARPETAS:
        if payload.nombre:
            ruta_archivo = resolver_ruta_segura(payload.categoria, payload.nombre)
            if ruta_archivo.is_file():
                objetivo = ruta_archivo
                seleccionar_archivo = True
        else:
            objetivo = (CARPETA / payload.categoria).resolve()

    try:
        if os.name == "nt":
            if seleccionar_archivo:
                subprocess.Popen(["explorer", "/select,", str(objetivo)])
            else:
                os.startfile(str(objetivo))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            cmd = ["open", "-R", str(objetivo)] if seleccionar_archivo else ["open", str(objetivo)]
            subprocess.Popen(cmd)
        else:
            carpeta_abrir = objetivo.parent if seleccionar_archivo else objetivo
            subprocess.Popen(["xdg-open", str(carpeta_abrir)])
        return {"mensaje": "Carpeta abierta en el equipo servidor"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"No se pudo abrir el explorador: {e}")


@app.get("/download/{categoria}/{nombre}")
async def descargar(categoria: str, nombre: str) -> FileResponse:
    ruta = resolver_ruta_segura(categoria, nombre)
    if not ruta.is_file():
        raise HTTPException(status_code=404, detail="Archivo no encontrado")
    mime, _ = mimetypes.guess_type(ruta)
    return FileResponse(ruta, filename=ruta.name, media_type=mime or "application/octet-stream")


@app.get("/download-zip")
async def descargar_zip(categoria: Optional[str] = Query(default=None)) -> FileResponse:
    carpetas_a_incluir = [validar_categoria(categoria)] if categoria else SUBCARPETAS

    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".zip")
    tmp_path = tmp.name
    tmp.close()

    total_archivos = 0
    with zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for cat in carpetas_a_incluir:
            carpeta_cat = CARPETA / cat
            if carpeta_cat.is_dir():
                for item in carpeta_cat.iterdir():
                    if item.is_file():
                        arcname = item.name if categoria else f"{cat}/{item.name}"
                        zf.write(item, arcname=arcname)
                        total_archivos += 1

    if total_archivos == 0:
        os.unlink(tmp_path)
        raise HTTPException(status_code=404, detail="No hay archivos para comprimir")

    nombre_zip = f"NubeLocal_{categoria}.zip" if categoria else "NubeLocal_Completa.zip"
    return FileResponse(
        tmp_path,
        filename=nombre_zip,
        media_type="application/zip",
        background=BackgroundTask(lambda: os.path.exists(tmp_path) and os.unlink(tmp_path)),
    )


@app.get("/preview/{categoria}/{nombre}")
async def previsualizar(categoria: str, nombre: str) -> FileResponse:
    ruta = resolver_ruta_segura(categoria, nombre)
    if not ruta.is_file():
        raise HTTPException(status_code=404, detail="Archivo no encontrado")
    mime, _ = mimetypes.guess_type(ruta)
    return FileResponse(
        ruta,
        filename=ruta.name,
        media_type=mime or "application/octet-stream",
        content_disposition_type="inline",
    )


@app.get("/preview-text/{categoria}/{nombre}")
async def previsualizar_texto(categoria: str, nombre: str) -> dict:
    ruta = resolver_ruta_segura(categoria, nombre)
    if not ruta.is_file():
        raise HTTPException(status_code=404, detail="Archivo no encontrado")

    tamano = ruta.stat().st_size
    truncado = tamano > MAX_TEXT_PREVIEW_BYTES
    with open(ruta, "rb") as f:
        crudo = f.read(MAX_TEXT_PREVIEW_BYTES)

    texto = crudo.decode("utf-8", errors="replace")
    return {
        "contenido": texto,
        "truncado": truncado,
        "tamano": tamano,
    }


@app.delete("/files/{categoria}/{nombre}")
async def eliminar_archivo(categoria: str, nombre: str) -> dict[str, str]:
    ruta = resolver_ruta_segura(categoria, nombre)
    if not ruta.is_file():
        raise HTTPException(status_code=404, detail="Archivo no encontrado")
    ruta.unlink()
    return {"mensaje": f"Archivo {ruta.name} eliminado"}


@app.post("/shutdown")
async def apagar_servidor():
    threading.Timer(0.5, lambda: os._exit(0)).start()
    return {"mensaje": "Apagando servidor..."}


# --- 4. BLOQUE DE EJECUCIÓN ---
if __name__ == "__main__":
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")

    if os.name == "nt" and ctypes.windll.kernel32.GetConsoleWindow():
        ctypes.windll.kernel32.SetConsoleTitleW("Mi Nube Local - Servidor HTTP Activo")

    def abrir_navegador():
        time.sleep(1.5)
        webbrowser.open("http://localhost:8000")

    threading.Thread(target=abrir_navegador, daemon=True).start()

    uvicorn.run(
        app,
        host="0.0.0.0",
        port=8000,
        log_level="warning",
        access_log=False,
        timeout_keep_alive=600,
        log_config=None,
    )