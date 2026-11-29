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


def main():
    import webview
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
    webview.start(icon=icon if use_icon else None, debug=bool(os.environ.get("GLOMIC_DEBUG")))


if __name__ == "__main__":
    main()
