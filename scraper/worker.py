"""
Worker de scraping dinámico: Patiotuerca Ecuador (autos usados).

- Abre el listado de cada marca con Playwright (contenido que carga con JavaScript).
- Avanza con botones "ver más"/"siguiente" o con desplazamiento hasta que no aparecen anuncios nuevos.
- Entra a cada anuncio y guarda lo capturado tal cual en raw.anuncio (UPSERT: sin duplicados).
- Registra cada ejecución en raw.scrape_run.

Uso:
    python scraper/worker.py                          # todas las marcas
    python scraper/worker.py --marcas nissan kia      # solo algunas
    python scraper/worker.py --max-detalles 50        # prueba corta
"""
import argparse
import random
import re
import time
from urllib.parse import urlparse

import psycopg2
from psycopg2.extras import Json
from playwright.sync_api import sync_playwright

from config import (BOTONES_MAS, DB, DETALLE_RE, FUENTE, LISTADO_URL, MARCAS,
                    PAUSA_MAX, PAUSA_MIN, USER_AGENT)

JS_FICHA = """
() => {
  const out = {};
  document.querySelectorAll('dl').forEach(dl => {
    dl.querySelectorAll('dt').forEach(dt => {
      const dd = dt.nextElementSibling;
      if (dd) out[dt.innerText.trim()] = dd.innerText.trim();
    });
  });
  document.querySelectorAll('tr').forEach(tr => {
    const c = tr.querySelectorAll('th,td');
    if (c.length === 2) out[c[0].innerText.trim()] = c[1].innerText.trim();
  });
  return out;
}
"""


class BloqueoError(Exception):
    """El sitio muestra una verificación de seguridad que no se resuelve sola."""


def hay_verificacion(page):
    try:
        t = (page.title() or "").lower()
        cuerpo = page.inner_text("body")[:600].lower()
    except Exception:
        return False
    return ("un momento" in t or "just a moment" in t
            or "verificación de seguridad" in cuerpo or "verifying you are human" in cuerpo)


def esperar_sin_verificacion(page, segundos=25):
    """Espera (sin eludir nada) a que la página termine de cargar. Si la verificación sigue, lanza BloqueoError."""
    for _ in range(segundos):
        if not hay_verificacion(page):
            return
        page.wait_for_timeout(1000)
    raise BloqueoError("verificación de seguridad del sitio sin resolver")


def pausa():
    time.sleep(random.uniform(PAUSA_MIN, PAUSA_MAX))


def enlaces_de_anuncios(page):
    """Devuelve {codigo: url} de los anuncios visibles en el listado."""
    hrefs = page.eval_on_selector_all("a[href]", "els => els.map(e => e.href)")
    out = {}
    for h in hrefs:
        ruta = urlparse(h).path
        m = DETALLE_RE.search(ruta)
        if m:
            out[m.group(1)] = h.split("#")[0].split("?")[0]
    return out


def intentar_avanzar(page):
    """Pulsa un botón/enlace de 'ver más' o 'siguiente' si existe. Si no, hace scroll."""
    for patron in BOTONES_MAS:
        rx = re.compile(patron, re.I)
        for rol in ("button", "link"):
            loc = page.get_by_role(rol, name=rx)
            if loc.count() and loc.first.is_visible():
                try:
                    loc.first.click(timeout=4000)
                    return "clic"
                except Exception:
                    pass
    page.mouse.wheel(0, 5000)
    return "scroll"


def recorrer_listado(page, marca, max_pasos):
    url = LISTADO_URL.format(marca=marca.replace(" ", "+"))
    page.goto(url, wait_until="domcontentloaded", timeout=60000)
    try:
        page.wait_for_load_state("networkidle", timeout=15000)
    except Exception:
        pass

    vistos = {}
    sin_nuevos = 0
    for paso in range(max_pasos):
        nuevos = enlaces_de_anuncios(page)
        antes = len(vistos)
        vistos.update(nuevos)
        sin_nuevos = sin_nuevos + 1 if len(vistos) == antes else 0
        if sin_nuevos >= 2:
            break
        intentar_avanzar(page)
        page.wait_for_timeout(1800)
    return vistos


def extraer_detalle(page, url):
    page.goto(url, wait_until="domcontentloaded", timeout=60000)
    try:
        page.wait_for_load_state("networkidle", timeout=10000)
    except Exception:
        pass
    esperar_sin_verificacion(page)
    return {
        "titulo": page.title(),
        "texto": page.inner_text("body")[:20000],
        "ficha": page.evaluate(JS_FICHA),
        "json_ld": page.eval_on_selector_all(
            'script[type="application/ld+json"]', "els => els.map(e => e.textContent)"),
        "meta": page.eval_on_selector_all(
            'meta[property^="og:"], meta[name="description"]',
            "els => els.map(e => [e.getAttribute('property') || e.getAttribute('name'), e.getAttribute('content')])"),
    }


UPSERT = """
INSERT INTO raw.anuncio (anuncio_id, fuente, url, datos, run_id_primero, run_id_ultimo)
VALUES (%s, %s, %s, %s, %s, %s)
ON CONFLICT (anuncio_id) DO UPDATE SET
    url = EXCLUDED.url,
    datos = EXCLUDED.datos,
    ultima_captura = now(),
    n_capturas = raw.anuncio.n_capturas + 1,
    run_id_ultimo = EXCLUDED.run_id_ultimo
RETURNING (xmax = 0) AS insertado;
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--marcas", nargs="*", default=MARCAS)
    ap.add_argument("--max-pasos", type=int, default=15, help="avances por listado")
    ap.add_argument("--max-detalles", type=int, default=400, help="anuncios por ejecución")
    ap.add_argument("--visible", action="store_true", help="mostrar el navegador")
    args = ap.parse_args()

    conn = psycopg2.connect(**DB)
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute("INSERT INTO raw.scrape_run (fuente) VALUES (%s) RETURNING run_id", (FUENTE,))
    run_id = cur.fetchone()[0]
    print(f"== Ejecución {run_id} ==")

    leidos = nuevos = actualizados = errores = 0
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=not args.visible)
            page = browser.new_page(user_agent=USER_AGENT)

            for marca in args.marcas:
                if leidos >= args.max_detalles:
                    break
                try:
                    anuncios = recorrer_listado(page, marca, args.max_pasos)
                except Exception as e:
                    print(f"[{marca}] error en listado: {e}")
                    errores += 1
                    continue
                print(f"[{marca}] anuncios encontrados: {len(anuncios)}")

                for codigo, url in anuncios.items():
                    if leidos >= args.max_detalles:
                        break
                    pausa()
                    try:
                        datos = extraer_detalle(page, url)
                        datos["marca_busqueda"] = marca
                        cur.execute(UPSERT, (codigo, FUENTE, url, Json(datos), run_id, run_id))
                        insertado = cur.fetchone()[0]
                        leidos += 1
                        nuevos += 1 if insertado else 0
                        actualizados += 0 if insertado else 1
                    except BloqueoError as e:
                        errores += 1
                        print(f"  BLOQUEO en {url}: {e}. Se detiene la ejecución (no se intenta eludir).")
                        raise
                    except Exception as e:
                        errores += 1
                        print(f"  error en {url}: {e}")
                print(f"  acumulado -> leídos {leidos} | nuevos {nuevos} | actualizados {actualizados}")
            browser.close()
        estado = "ok"
    except KeyboardInterrupt:
        estado = "interrumpido"
    except BloqueoError:
        estado = "bloqueado"
    finally:
        cur.execute(
            """UPDATE raw.scrape_run SET finalizado_en = now(), leidos=%s, nuevos=%s,
               actualizados=%s, errores=%s, estado=%s WHERE run_id=%s""",
            (leidos, nuevos, actualizados, errores, estado, run_id))
        conn.close()

    print(f"\nResumen ejecución {run_id}: leídos {leidos} | nuevos {nuevos} | "
          f"actualizados {actualizados} | errores {errores}")
    print("Segunda ejecución: 'nuevos' debe bajar y 'actualizados' subir, sin duplicar filas.")


if __name__ == "__main__":
    main()
