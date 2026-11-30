"""KedaiKopi — main entry point."""
import os
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from fastapi import FastAPI, UploadFile, File, Request
from fastapi.responses import HTMLResponse, JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
import db
from rp import router as rp_router
from imagegen import router as imagegen_router
from imagegen import list_gallery_images, set_image_starred
from library import router as library_router

ALLOWED_BG_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp"}
MAX_BG_SIZE = 10 * 1024 * 1024  # 10 MB

app = FastAPI(title="KedaiKopi")


@app.middleware("http")
async def static_always_revalidate(request, call_next):
    """Static assets must revalidate on every load.

    Without this the browser applies heuristic freshness to /static/*
    (10% of the file's age) and can serve a mix of old and new scripts
    after a push — e.g. a new rp.js calling a function only the new
    messages.js has, which kills the message handler at runtime. With
    no-cache every reload asks the ETag and gets a cheap 304 when
    nothing changed, or the fresh file when it did — never a mix.
    """
    response = await call_next(request)
    if request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response



@app.get("/")
async def index():
    """Serve the main HTML page with cache-busting headers."""
    html_path = db.STATIC_DIR / "index.html"
    return HTMLResponse(
        html_path.read_text(encoding="utf-8"),
        headers={"Cache-Control": "no-cache, no-store, must-revalidate",
                 "Pragma": "no-cache", "Expires": "0"}
    )


@app.post("/api/bg-upload")
async def api_bg_upload(file: UploadFile = File(...)):
    """Upload a background image to the server, return a URL.
    Replaces localStorage data-URL storage that was limited to ~5MB total."""
    if not file.content_type or file.content_type.lower() not in ALLOWED_BG_TYPES:
        return JSONResponse({"error": "Unsupported file type"}, status_code=400)
    contents = await file.read()
    if len(contents) > MAX_BG_SIZE:
        return JSONResponse({"error": "File too large (max 10MB)"}, status_code=400)
    ext = {"image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif", "image/webp": ".webp"}.get(file.content_type.lower(), ".bin")
    filename = f"bg_{uuid.uuid4().hex}{ext}"
    dest = db.UPLOAD_DIR / filename
    dest.write_bytes(contents)
    return JSONResponse({"url": f"/api/bg/{filename}"})


@app.get("/api/bg/{filename}")
async def api_bg_serve(filename: str):
    """Serve a background image from the uploads directory."""
    safe = Path(filename).name
    file = db.UPLOAD_DIR / safe
    if not file.exists():
        return JSONResponse({"error": "Image not found"}, status_code=404)
    return FileResponse(file)


@app.delete("/api/bg/{filename}")
async def api_bg_delete(filename: str):
    """Delete a background image from disk."""
    safe = Path(filename).name
    file = db.UPLOAD_DIR / safe
    if not file.exists():
        return JSONResponse({"error": "Image not found"}, status_code=404)
    try:
        file.unlink()
        return JSONResponse({"deleted": True, "filename": safe})
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


@app.post("/api/images/{filename}/to-background")
async def api_image_to_background(filename: str):
    """Move a generated image to the background pool by renaming it with bg_ prefix.
    Also renames the sidecar JSON metadata. Returns the new bg URL."""
    safe = Path(filename).name
    src = db.UPLOAD_DIR / safe
    if not src.exists():
        return JSONResponse({"error": "Image not found"}, status_code=404)
    ext = src.suffix or ".png"
    new_name = f"bg_{uuid.uuid4().hex}{ext}"
    dest = db.UPLOAD_DIR / new_name
    try:
        src.rename(dest)
        # Rename sidecar JSON if it exists
        meta_src = db.UPLOAD_DIR / (safe + ".json")
        if meta_src.exists():
            meta_dest = db.UPLOAD_DIR / (new_name + ".json")
            meta_src.rename(meta_dest)
        return JSONResponse({"url": f"/api/bg/{new_name}", "filename": new_name})
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


@app.get("/api/images")
async def api_list_images(request: Request):
    """List gallery images with sidecar metadata.

    ?session_id=N → only images generated in that session (gallery scoping
    Razif asked for); no param → every image, including unattributed ones.
    ?starred=1 → only starred favourites (composes with the session filter)."""
    raw = request.query_params.get("session_id")
    session_id = None
    if raw not in (None, ""):
        try:
            session_id = int(raw)
        except (ValueError, TypeError):
            session_id = None
    raw_star = request.query_params.get("starred")
    starred = None
    if raw_star not in (None, ""):
        starred = raw_star not in ("0", "false", "False")
    return JSONResponse({"images": list_gallery_images(session_id, starred=starred)})


@app.post("/api/images/{filename}/star")
async def api_star_image(filename: str, request: Request):
    """Star/unstar a gallery image. Body: {"starred": true|false}."""
    try:
        body = await request.json()
    except Exception:
        body = {}
    starred = bool((body or {}).get("starred"))
    ok = set_image_starred(filename, starred)
    if not ok:
        return JSONResponse({"success": False, "error": "Image not found"}, status_code=404)
    return JSONResponse({"success": True, "starred": starred})


@app.delete("/api/images/{filename}")
async def api_delete_image(filename: str):
    """Delete an uploaded image and its sidecar metadata from disk."""
    safe = Path(filename).name
    file = db.UPLOAD_DIR / safe
    if not file.exists():
        return JSONResponse({"error": "Image not found"}, status_code=404)
    try:
        file.unlink()
        # Also delete sidecar JSON if it exists
        meta_file = db.UPLOAD_DIR / (safe + ".json")
        if meta_file.exists():
            meta_file.unlink()
        return JSONResponse({"deleted": True, "filename": safe})
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


app.include_router(rp_router)
app.include_router(imagegen_router)
app.include_router(library_router)

if db.STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(db.STATIC_DIR)), name="static")


if __name__ == "__main__":
    import uvicorn
    _srv = db._cfg.get("server", {})
    _host = os.environ.get("KEDAIKOPI_HOST", _srv.get("host", "0.0.0.0"))
    _port = int(os.environ.get("KEDAIKOPI_PORT", _srv.get("port", 7864)))
    uvicorn.run(app, host=_host, port=_port, ws_max_size=16 * 1024 * 1024)  # 16MB WS limit
