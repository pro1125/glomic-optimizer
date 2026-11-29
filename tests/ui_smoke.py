"""Optional end-to-end UI smoke test (needs `pip install playwright && playwright install chromium`).
Loads the real frontend in headless Chromium and routes pywebview calls to the REAL Python Bridge.
Run: python tests/ui_smoke.py [screenshot_dir]"""
import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from playwright.sync_api import sync_playwright
from backend.bridge import Bridge, EXPOSED

PAGES = ["home", "optimizer", "logs", "plans", "wifi", "storage", "games", "settings", "profile", "login"]
shots = sys.argv[1] if len(sys.argv) > 1 else None
bridge = Bridge(tempfile.mkdtemp())
errors = []
INIT = "window.pywebview={api:new Proxy({}, {get:(_,n)=>(...a)=>window.__bridge(n, JSON.stringify(a)).then(JSON.parse)})};"
with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page(viewport={"width": 1280, "height": 820})
    pg.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    pg.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type in ("error",) else None)
    def call(name, a):
        assert name in EXPOSED, name
        return json.dumps(getattr(bridge, name)(*json.loads(a)), default=str)
    pg.expose_function("__bridge", call); pg.add_init_script(INIT)
    root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend", "index.html")
    pg.goto("file://" + root); pg.wait_for_timeout(800)
    for k in PAGES:
        pg.evaluate(f"location.hash='#/{k}'"); pg.wait_for_timeout(900)
        txt = pg.inner_text("#page")
        assert pg.locator("#page h1").count() == 1, f"{k}: no heading"
        assert "Something went wrong" not in txt, f"{k}: error state shown:\n{txt[:300]}"
        if shots:
            os.makedirs(shots, exist_ok=True); pg.screenshot(path=os.path.join(shots, f"{k}.png"))
        print("ok", k)
    # keyboard + nav sanity
    assert pg.locator(".nav-item[aria-current=page]").count() == 1
    b.close()
bad = [e for e in errors if "favicon" not in e]
print("console/page errors:", bad or "none")
sys.exit(1 if bad else 0)
