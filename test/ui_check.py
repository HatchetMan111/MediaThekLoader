#!/usr/bin/env python3
"""UI-/PWA-Check für MediathekLoader mit Playwright (Chromium).

Aufruf:
    python3 test/ui_check.py [BASE_URL]

Prüft alle Tabs bei 320–1920 px auf horizontale Überläufe, Input-Schriftgröße
(≥16 px auf Touch), Touch-Ziele (≥40 px), Konsolenfehler sowie Manifest, Icons,
Service Worker und (auf localhost/HTTPS) die Offline-App-Shell.
Ohne Argument wird http://127.0.0.1:8780 geprüft.
"""
from __future__ import annotations

import sys

try:
    from playwright.sync_api import sync_playwright
except Exception as exc:  # noqa: BLE001
    print(f"Playwright fehlt ({exc}) – bitte `pip install playwright` und `playwright install chromium`.")
    sys.exit(2)

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8780").rstrip("/")
TABS = ["downloads", "top", "gallery", "files", "watch", "settings"]
MOBILE = [(320, 568), (360, 740), (375, 812), (390, 844), (414, 896), (430, 932)]
OTHER = [(768, 1024), (1024, 768), (1280, 800), (1440, 900), (1920, 1080)]

PROBLEMS: list[str] = []


def check_layout(page, label: str, width: int) -> None:
    page.wait_for_timeout(350)
    info = page.evaluate("""() => {
        const de = document.documentElement, b = document.body, vw = window.innerWidth;
        window.scrollTo(300, 0);
        const sx = window.scrollX;
        window.scrollTo(0, 0);
        const over = [];
        for (const el of document.querySelectorAll('body *')) {
            const cs = getComputedStyle(el);
            if (cs.display === 'none' || cs.visibility === 'hidden' || el.classList.contains('skip-link')) continue;
            const r = el.getBoundingClientRect();
            if (r.width === 0 || r.height === 0) continue;
            let p = el.parentElement, inScroller = false;
            while (p) {
                const ps = getComputedStyle(p);
                if (ps.overflowX === 'auto' || ps.overflowX === 'scroll') { inScroller = true; break; }
                p = p.parentElement;
            }
            if (inScroller) continue;
            if (r.right > vw + 1 || r.left < -1) {
                over.push({tag: el.tagName, cls: (el.className || '').toString().slice(0, 50),
                           left: Math.round(r.left), right: Math.round(r.right)});
            }
        }
        const smallInputs = [];
        if (window.matchMedia('(pointer: coarse)').matches || vw <= 860) {
            for (const el of document.querySelectorAll('input:not([type=checkbox]):not([type=radio]), select, textarea')) {
                const cs = getComputedStyle(el), r = el.getBoundingClientRect();
                if (cs.display === 'none' || r.width === 0 || r.height === 0) continue;
                if (parseFloat(cs.fontSize) < 16) smallInputs.push({tag: el.tagName, type: el.type, fs: cs.fontSize});
            }
        }
        const smallTargets = [];
        if (vw <= 860) {
            for (const el of document.querySelectorAll('button, a, summary')) {
                const cs = getComputedStyle(el), r = el.getBoundingClientRect();
                if (cs.display === 'none' || cs.visibility === 'hidden' || r.width === 0 || r.height === 0) continue;
                if (el.closest('.statline') || el.closest('.tabs') || el.classList.contains('skip-link')) continue;
                if (r.height < 38 || r.width < 24) {
                    smallTargets.push({tag: el.tagName, cls: (el.className || '').toString().slice(0, 40),
                                       h: Math.round(r.height), w: Math.round(r.width)});
                }
            }
        }
        return {scrollW: de.scrollWidth, bodyW: b.scrollWidth, vw, sx,
                overflowX: getComputedStyle(de).overflowX,
                overscroll: getComputedStyle(de).overscrollBehaviorX,
                over: over.slice(0, 5), smallInputs, smallTargets: smallTargets.slice(0, 5)};
    }""")
    if info["scrollW"] > info["vw"] + 0.5 or info["bodyW"] > info["vw"] + 0.5:
        PROBLEMS.append(f"{label} {width}px: horizontaler Scroll ({info['scrollW']}>{info['vw']}) {info['over']}")
    if info["sx"] != 0:
        PROBLEMS.append(f"{label} {width}px: scrollX={info['sx']}")
    if info["over"]:
        PROBLEMS.append(f"{label} {width}px: Überläufer {info['over']}")
    if info["smallInputs"]:
        PROBLEMS.append(f"{label} {width}px: Inputs <16px {info['smallInputs']}")
    if info["smallTargets"]:
        PROBLEMS.append(f"{label} {width}px: kleine Touch-Ziele {info['smallTargets']}")
    if info["overflowX"] != "clip" or info["overscroll"] != "none":
        PROBLEMS.append(f"{label} {width}px: overflow-x={info['overflowX']} overscroll={info['overscroll']}")


def open_tab(page, tab: str) -> None:
    page.goto(f"{BASE}/?tab={tab}", wait_until="domcontentloaded")
    page.wait_for_timeout(700)
    if tab == "top":
        page.wait_for_selector(".topgrid, .warnbox, .empty", timeout=20000)


def check_pwa(page) -> None:
    try:
        manifest = page.evaluate("""async () => {
            const link = document.querySelector('link[rel=manifest]');
            if (!link) return {error: 'kein Manifest-Link'};
            const r = await fetch(link.href);
            return {status: r.status, json: await r.json()};
        }""")
        if manifest.get("error") or manifest.get("status") != 200:
            PROBLEMS.append(f"PWA: Manifest nicht ladbar {manifest}")
            return
        j = manifest["json"]
        if j.get("display") != "standalone" or not j.get("name") or not j.get("start_url"):
            PROBLEMS.append(f"PWA: Manifest-Felder unvollständig {j.get('name')}")
        sizes = {i.get("sizes") for i in j.get("icons", [])}
        if not {"192x192", "512x512"} <= sizes:
            PROBLEMS.append(f"PWA: Icon-Größen unvollständig {sizes}")
        if not any(i.get("purpose") == "maskable" for i in j.get("icons", [])):
            PROBLEMS.append("PWA: maskable Icon fehlt")
        if page.evaluate("'serviceWorker' in navigator") and page.url.startswith(("http://localhost", "http://127.0.0.1", "https://")):
            sw = page.evaluate("""async () => {
                const reg = await Promise.race([
                    navigator.serviceWorker.ready,
                    new Promise((_, rej) => setTimeout(() => rej(new Error('timeout')), 8000))
                ]);
                return reg.active ? 'ready' : 'inactive';
            }""")
            if sw != "ready":
                PROBLEMS.append(f"PWA: Service Worker nicht aktiv ({sw})")
    except Exception as exc:  # noqa: BLE001
        PROBLEMS.append(f"PWA-Check fehlgeschlagen: {exc}")


def main() -> int:
    console_errors: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for mobile, sizes in ((True, MOBILE), (False, OTHER)):
            for w, h in sizes:
                opts = {"viewport": {"width": w, "height": h}}
                if mobile:
                    opts.update({"is_mobile": True, "has_touch": True, "device_scale_factor": 3})
                ctx = browser.new_context(**opts)
                page = ctx.new_page()
                page.on("pageerror", lambda e: console_errors.append(f"pageerror: {e}"))
                page.on("console", lambda m: console_errors.append(f"console: {m.text}")
                        if m.type == "error" and "ERR_INTERNET_DISCONNECTED" not in m.text else None)
                for tab in TABS:
                    open_tab(page, tab)
                    check_layout(page, tab, w)
                if w == 1440:
                    open_tab(page, "downloads")
                    check_pwa(page)
                    ctx.set_offline(True)
                    page.reload(wait_until="domcontentloaded")
                    page.wait_for_timeout(1200)
                    shell = page.evaluate("""() => ({
                        brand: document.body.innerText.includes('MediathekLoader'),
                        empty: document.body.innerText.trim().length < 20,
                        offline: !!document.querySelector('.offlinebar') || document.body.innerText.includes('Offline')
                    })""")
                    if shell["empty"] or not shell["brand"]:
                        PROBLEMS.append(f"Offline: keine App-Shell sichtbar ({shell})")
                    if not shell["offline"]:
                        PROBLEMS.append("Offline: keine klare Offline-Meldung")
                    ctx.set_offline(False)
                ctx.close()
        browser.close()

    if console_errors:
        PROBLEMS.extend(console_errors[:10])
    print(f"Geprüft: {len(MOBILE) + len(OTHER)} Viewports × {len(TABS)} Tabs gegen {BASE}")
    if PROBLEMS:
        print(f"FEHLER ({len(PROBLEMS)}):")
        for x in PROBLEMS:
            print(" -", x)
        return 1
    print("UI/PWA-Check grün.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
