"""
Paso previo: mira cómo carga la página y guarda evidencia en data/debug/.
Sirve para comprobar que el contenido es dinámico y para ajustar DETALLE_REGEX.

Uso:
    python scraper/inspect_site.py                      # listado de una marca de prueba
    python scraper/inspect_site.py <URL de un anuncio>  # inspecciona un anuncio
"""
import json
import sys
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

from config import DETALLE_RE, LISTADO_URL, USER_AGENT

OUT = Path("data/debug")
OUT.mkdir(parents=True, exist_ok=True)


def main():
    url = sys.argv[1] if len(sys.argv) > 1 else LISTADO_URL.format(marca="nissan")
    xhr = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        page = browser.new_page(user_agent=USER_AGENT)

        def on_response(r):
            if r.request.resource_type in ("xhr", "fetch"):
                xhr.append((r.url, r.status))
                try:
                    body = r.text()
                    if body.strip().startswith(("{", "[")):
                        idx = len(xhr)
                        (OUT / f"xhr_{idx:02d}.json").write_text(body[:300000], encoding="utf-8")
                except Exception:
                    pass

        page.on("response", on_response)
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        try:
            page.wait_for_load_state("networkidle", timeout=15000)
        except Exception:
            pass

        n_antes = len(page.eval_on_selector_all("a[href]", "e => e.map(x => x.href)"))
        for _ in range(4):
            page.mouse.wheel(0, 4000)
            page.wait_for_timeout(1500)
        enlaces = page.eval_on_selector_all("a[href]", "e => e.map(x => x.href)")

        (OUT / "pagina.html").write_text(page.content(), encoding="utf-8")
        page.screenshot(path=str(OUT / "pagina.png"), full_page=False)
        browser.close()

    print(f"\nURL inspeccionada: {url}")
    print(f"Enlaces antes de hacer scroll: {n_antes} | después: {len(enlaces)}")
    print("(Si aumentan, hay carga dinámica por desplazamiento: úsalo como evidencia para el informe.)")

    print(f"\nPeticiones XHR/fetch detectadas: {len(xhr)}")
    for u, s in xhr[:25]:
        print(f"  [{s}] {u[:140]}")

    candidatos = sorted({urlparse(h).path for h in enlaces if any(c.isdigit() for c in urlparse(h).path)})
    print(f"\nRutas con dígitos ({len(candidatos)}), primeras 25:")
    for c in candidatos[:25]:
        coincide = "SI " if DETALLE_RE.search(c) else "no "
        print(f"  {coincide} {c}")
    print("\n'SI' = lo reconoce DETALLE_REGEX como anuncio. Si ninguna ruta de anuncio dice SI, ajusta DETALLE_REGEX.")
    print(f"Archivos guardados en {OUT}/ (pagina.html, pagina.png, xhr_*.json)")


if __name__ == "__main__":
    main()
