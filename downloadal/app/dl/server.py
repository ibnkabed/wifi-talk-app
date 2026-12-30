"""The local server behind the window: the page and its JSON API, on 127.0.0.1 only.

Every API call carries the session secret the page was given, so no other page on this PC can start an install
or read the window's questions.
"""
from __future__ import annotations

import os
import secrets
import subprocess
import sys
import threading
import webbrowser

from .lang import ui_language
from .paths import STATIC, VERSION, support


def build_app(manager, window=None, secret: str | None = None, background=None):
    from fastapi import Body, FastAPI, Request
    from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
    from fastapi.staticfiles import StaticFiles

    secret = secret or secrets.token_urlsafe(24)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    lang = ui_language()

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if request.url.path.startswith("/api/") and not secrets.compare_digest(request.headers.get("x-dl", ""), secret):
            return JSONResponse({"error": "forbidden"}, 403)
        return await call_next(request)

    def view(**extra) -> dict:
        return {**manager.state(), "lang": lang, "version": VERSION, **extra}

    @app.get("/api/state")
    def state():
        return view()

    @app.post("/api/devices")
    def devices():
        manager.refresh_devices()
        return view()

    @app.post("/api/search")
    def search():
        """«Look for iPhones»: when none is seen, Apple's device service is started again and they are looked for."""
        if not manager.refresh_devices() and not manager.busy():
            def look():
                manager.find_and_wait()
                if window and sys.platform != "darwin":      # Apple Devices took the focus, so the flyout hid itself
                    window.show()
            threading.Thread(target=look, name="look", daemon=True).start()
        return view()

    @app.post("/api/install")
    def install(body: dict = Body(...)):
        apple_id = str(body.get("apple_id") or "").strip()
        if "@" not in apple_id:
            return JSONResponse(view(error="apple-id"), 400)
        error = manager.install(str(body.get("app")), str(body.get("udid")), apple_id, bool(body.get("remember", True)),
                                paid=bool(body.get("paid")))
        return JSONResponse(view(error=error), 409 if error else 200)

    @app.post("/api/answer")
    def answer(body: dict = Body(...)):
        allowed = {k: body[k] for k in ("password", "code", "sms", "devices", "resend", "abort") if k in body}
        manager.answer(allowed)
        return view()

    @app.post("/api/cancel")
    def cancel():
        manager.cancel()
        return view()

    @app.post("/api/renew")
    def renew():
        manager.renew_now(force=True)
        return view()

    @app.post("/api/forget")
    def forget(body: dict = Body(...)):
        error = manager.forget_app(str(body.get("app")), str(body.get("udid")))
        return JSONResponse(view(error=error), 409 if error else 200)

    @app.post("/api/add-file")
    def add_file():
        """Asks the user for an IPA file (the window's own file dialog) and adds it."""
        picked = window.pick_ipa() if window and hasattr(window, "pick_ipa") else None
        if not picked:
            return view()
        added, error = manager.add_file(picked)
        return JSONResponse(view(error=error, added=added and added["key"]), 400 if error else 200)

    @app.post("/api/remove")
    def remove(body: dict = Body(...)):
        error = manager.remove_app(str(body.get("app")))
        return JSONResponse(view(error=error), 409 if error else 200)

    @app.post("/api/open-downloads")
    def open_downloads():
        try:
            if sys.platform == "darwin":
                subprocess.Popen(["open", str(manager.library.watch)])   # noqa: S603, S607 - the Downloads folder
            else:
                os.startfile(str(manager.library.watch))   # noqa: S606 - the user's own Downloads folder
        except OSError:
            pass
        return view()

    @app.post("/api/support")
    def open_support():
        webbrowser.open(support(lang))
        return view()

    @app.post("/api/sign-out")
    def sign_out():
        manager.sign_out()
        return view()

    @app.post("/api/settings")
    def settings(body: dict = Body(...)):
        if "autostart" in body:
            manager.save_settings(autostart=bool(body["autostart"]))
        if "auto_renew" in body:
            manager.save_settings(auto_renew=bool(body["auto_renew"]))
        if "renew_every_days" in body:
            manager.save_settings(renew_every_days=body["renew_every_days"])
        if background:
            background(manager)
        return view()

    @app.post("/api/window/show")
    def show():
        if window:
            window.show()
        return {"ok": True}

    @app.post("/api/window/height")
    def height(body: dict = Body(...)):
        if window and hasattr(window, "fit"):
            try:
                window.fit(int(body.get("height")))
            except (TypeError, ValueError):
                pass
        return {"ok": True}

    @app.post("/api/window/hide")
    def hide():
        if window:
            window.hide()
        return {"ok": True}

    @app.get("/", response_class=HTMLResponse)
    def index():
        page = (STATIC / "index.html").read_text(encoding="utf-8")
        return page.replace("{{OS}}", "mac" if sys.platform == "darwin" else "win").replace("{{SECRET}}", secret).replace("{{LANG}}", lang).replace("{{DIR}}", "rtl" if lang == "ar" else "ltr")

    @app.get("/icon/{key}")
    def icon(key: str):
        path = manager.library.icon(key)
        if path is None:
            return JSONResponse({"error": "no icon"}, 404)
        return FileResponse(str(path), media_type="image/png", headers={"Cache-Control": "no-cache"})

    app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")
    return app
