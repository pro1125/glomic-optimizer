"""Glomic Game Optimizer V2.0 - desktop entry point (pywebview shell)."""
import os
import sys

from backend.bridge import Bridge


def resource_path(rel: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel)


class _Dialogs:
    def __init__(self):
        self.window = None

    def _pick(self, kind, **kw):
        import webview
        dlg = getattr(getattr(webview, "FileDialog", None), kind.upper(), None) or getattr(webview, kind.upper() + "_DIALOG")
        r = self.window.create_file_dialog(dlg, **kw)
        if not r:
            return None
        return r if isinstance(r, str) else r[0]

    def save(self, default_name, types):
        return self._pick("save", save_filename=default_name, file_types=types)

    def open(self, types):
        return self._pick("open", file_types=types)


def _setup_logging():
    """Write warnings/errors (including pywebview's) to startup.log in the data folder, so a problem on someone else's
    computer can be diagnosed from one small file. Contains no passwords or tokens."""
    import logging
    try:
        from backend import config
        path = os.path.join(str(config.data_dir()), "startup.log")
        logging.basicConfig(filename=path, level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
        logging.getLogger("glomic").warning("Glomic starting: python %s on %s", sys.version.split()[0], sys.platform)
    except Exception:
        pass


def _selftest(window, out_path):
    """CI check for the built app: wait for the page to connect to the backend, record the result, then quit."""
    import json
    import threading
    import time
    result = {"ok": False}
    try:
        deadline = time.time() + 60
        while time.time() < deadline:
            try:
                if window.evaluate_js("window.__glomicBooted === true"):
                    result = {"ok": True, "waited_s": round(60 - (deadline - time.time()), 1)}
                    break
            except Exception as e:  # page not ready yet
                result["last_error"] = str(e)[:200]
            time.sleep(0.5)
        if not result["ok"]:
            for key, js in (("bridge", "typeof window.pywebview"), ("functions", "window.pywebview && window.pywebview.api ? Object.keys(window.pywebview.api).length : -1"),
                            ("page_text", "document.body ? document.body.innerText.slice(0, 500) : ''")):
                try:
                    result[key] = window.evaluate_js(js)
                except Exception as e:
                    result[key] = "error: " + str(e)[:150]
    finally:
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(result, f)
        threading.Timer(0.5, lambda: os._exit(0 if result.get("ok") else 1)).start()


def main():
    import webview
    _setup_logging()
    dialogs = _Dialogs()
    bridge = Bridge(dialogs=dialogs)
    window = webview.create_window(
        "Glomic Game Optimizer V2.0", resource_path(os.path.join("frontend", "index.html")), js_api=bridge,
        width=1280, height=820, min_size=(980, 640), background_color="#0e0f14")
    dialogs.window = window
    window.events.closing += lambda: bridge._shutdown()
    icon = resource_path(os.path.join("assets", "GlomicGameOptimizerApp.ico"))
    # On macOS the Dock/app icon comes from the .app bundle (.icns), so no window icon is passed.
    use_icon = sys.platform != "darwin" and os.path.isfile(icon)
    selftest_out = os.environ.get("GLOMIC_SELFTEST")
    start_kw = {"icon": icon if use_icon else None, "debug": bool(os.environ.get("GLOMIC_DEBUG"))}
    if selftest_out:
        webview.start(_selftest, (window, selftest_out), **start_kw)
    else:
        webview.start(**start_kw)


if __name__ == "__main__":
    main()