"""
Worker v2: lee los DATOS ESTRUCTURADOS (schema.org / JSON-LD) que el LISTADO público ya trae.

- NO entra a las fichas individuales: tienen verificación de seguridad y no se intenta evadir.
- Si el sitio muestra una verificación en el listado, el worker se detiene (estado 'bloqueado').
- Guarda en raw.anuncio con UPSERT (sin duplicados), en el mismo formato que usa etl/clean.py.

Uso:
    python scraper/worker_listado.py --probar                   # diagnóstico (no guarda nada)
    python scraper/worker_listado.py --marcas nissan --visible  # prueba corta
    python scraper/worker_listado.py                            # todas las marcas
"""
import argparse
import json
import random
import re
import time
from urllib.parse import urlparse

from config import (BASE_URL, BOTONES_MAS, DB, FUENTE, MARCAS, PAUSA_MAX,
                    PAUSA_MIN, USER_AGENT)

LISTADO = BASE_URL + "/usados/-/autos?ots={marca}"
ID_RE = re.compile(r"/vehicle/[^?#]*?/(\d{6,8})/?$")
VEHICLE_RE = re.compile(r'\{\s*"@type"\s*:\s*"Vehicle"')

# ciudad (como aparece en la URL) -> (Ciudad, Provincia)
CIUDADES = {
    "santo-domingo": ("Santo Domingo", "Santo Domingo de los Tsáchilas"),
    "quito": ("Quito", "Pichincha"), "sangolqui": ("Sangolquí", "Pichincha"),
    "cayambe": ("Cayambe", "Pichincha"),
    "guayaquil": ("Guayaquil", "Guayas"), "duran": ("Durán", "Guayas"),
    "daule": ("Daule", "Guayas"), "samborondon": ("Samborondón", "Guayas"),
    "milagro": ("Milagro", "Guayas"),
    "cuenca": ("Cuenca", "Azuay"), "ambato": ("Ambato", "Tungurahua"),
    "manta": ("Manta", "Manabí"), "portoviejo": ("Portoviejo", "Manabí"),
    "machala": ("Machala", "El Oro"), "loja": ("Loja", "Loja"),
    "riobamba": ("Riobamba", "Chimborazo"), "ibarra": ("Ibarra", "Imbabura"),
    "otavalo": ("Otavalo", "Imbabura"), "esmeraldas": ("Esmeraldas", "Esmeraldas"),
    "latacunga": ("Latacunga", "Cotopaxi"), "quevedo": ("Quevedo", "Los Ríos"),
    "babahoyo": ("Babahoyo", "Los Ríos"), "la-libertad": ("La Libertad", "Santa Elena"),
    "salinas": ("Salinas", "Santa Elena"), "santa-elena": ("Santa Elena", "Santa Elena"),
    "azogues": ("Azogues", "Cañar"), "tulcan": ("Tulcán", "Carchi"),
    "puyo": ("Puyo", "Pastaza"), "tena": ("Tena", "Napo"), "macas": ("Macas", "Morona Santiago"),
    "guaranda": ("Guaranda", "Bolívar"), "zamora": ("Zamora", "Zamora Chinchipe"),
    "lago-agrio": ("Lago Agrio", "Sucumbíos"), "orellana": ("Orellana", "Orellana"),
}
_CIUDADES_ORDEN = sorted(CIUDADES, key=len, reverse=True)


class Bloqueado(Exception):
    pass


# ---------------------------------------------------------------- extracción (sin navegador)
def id_de_url(url):
    m = ID_RE.search(urlparse(url or "").path)
    return m.group(1) if m else None


def ciudad_de_url(url):
    """'.../autos-nissan-frontier-cuenca-2020/1984201' -> ('Cuenca', 'Azuay')."""
    partes = urlparse(url or "").path.strip("/").split("/")
    if len(partes) < 2:
        return None, None
    m = re.match(r"^autos-(.+)-(\d{4})$", partes[1])
    if not m:
        return None, None
    medio = m.group(1)
    for clave in _CIUDADES_ORDEN:
        if medio == clave or medio.endswith("-" + clave):
            return CIUDADES[clave]
    return None, None


def vehiculos_en_html(html):
    """Devuelve {codigo: objeto Vehicle} con todos los anuncios que trae el HTML."""
    limpio = html.replace('\\"', '"')
    dec = json.JSONDecoder()
    out = {}
    for m in VEHICLE_RE.finditer(limpio):
        try:
            obj, _ = dec.raw_decode(limpio, m.start())
        except ValueError:
            continue
        aid = id_de_url(obj.get("url", ""))
        if aid:
            out[aid] = obj
    return out


def _valor(d):
    return d.get("value") if isinstance(d, dict) else d


def a_registro(v, marca_busqueda=None):
    """Convierte un Vehicle de schema.org al formato de raw.anuncio.datos que lee clean.py."""
    brand = v.get("brand")
    brand = brand.get("name") if isinstance(brand, dict) else brand
    offers = v.get("offers")
    if isinstance(offers, list):
        offers = offers[0] if offers else {}
    precio = (offers or {}).get("price")
    km = _valor(v.get("mileageFromOdometer"))
    ciudad, provincia = ciudad_de_url(v.get("url"))

    ficha = {"Marca": brand, "Modelo": v.get("model"), "Año": v.get("vehicleModelDate"),
             "Kilometraje": km, "Precio": precio, "Ciudad": ciudad, "Provincia": provincia}
    ficha = {k: str(x) for k, x in ficha.items() if x not in (None, "")}
    return {
        "titulo": v.get("name") or "",
        "texto": f"{km} km" if km not in (None, "") else "",
        "ficha": ficha,
        "json_ld": [json.dumps(v, ensure_ascii=False)],
        "meta": [],
        "origen": "listado-json-ld",
        "marca_busqueda": marca_busqueda,
    }


# ---------------------------------------------------------------- navegación
def pausa():
    time.sleep(random.uniform(PAUSA_MIN, PAUSA_MAX))


def cargar(page, url):
    page.goto(url, wait_until="domcontentloaded", timeout=60000)
    try:
        page.wait_for_load_state("networkidle", timeout=15000)
    except Exception:
        pass


def avanzar(page):
    """Pulsa 'siguiente'/'ver más' si existe; si no, hace scroll."""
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


def parece_bloqueo(page):
    try:
        t = (page.title() + " " + page.inner_text("body")[:800]).lower()
    except Exception:
        return False
    return any(s in t for s in ("just a moment", "captcha", "verifying you are human",
                                "verificación de seguridad", "verificando"))


def recorrer(page, url, max_pasos):
    cargar(page, url)
    vistos, sin_nuevos = {}, 0
    for _ in range(max_pasos + 1):
        nuevos = vehiculos_en_html(page.content())
        antes = len(vistos)
        vistos.update(nuevos)
        sin_nuevos = sin_nuevos + 1 if len(vistos) == antes else 0
        if sin_nuevos >= 2:
            break
        avanzar(page)
        page.wait_for_timeout(1800)
    if not vistos and parece_bloqueo(page):
        raise Bloqueado(url)
    return vistos


# ---------------------------------------------------------------- modo diagnóstico
def probar(args):
    from playwright.sync_api import sync_playwright
    m = (args.marcas or ["nissan"])[0]
    variantes = [
        ("base", f"{BASE_URL}/usados/-/autos?ots={m}"),
        ("base + page=2", f"{BASE_URL}/usados/-/autos?ots={m}&page=2"),
        ("base + pagina=2", f"{BASE_URL}/usados/-/autos?ots={m}&pagina=2"),
        ("año 2020 (solo)", f"{BASE_URL}/usados/-/autos/-/-/-/2020"),
        ("año 2020 + marca", f"{BASE_URL}/usados/-/autos/-/-/-/2020?ots={m}"),
        ("año 2020 + page=2", f"{BASE_URL}/usados/-/autos/-/-/-/2020?page=2"),
    ]
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not args.visible)
        page = browser.new_page(user_agent=USER_AGENT)
        base_ids = set()
        print(f"{'variante':<20} {'anuncios':>8} {'nuevos vs base':>15}  ejemplo")
        for nombre, url in variantes:
            pausa()
            try:
                cargar(page, url)
                vs = vehiculos_en_html(page.content())
            except Exception as e:
                print(f"{nombre:<20} error: {e}")
                continue
            if nombre == "base":
                base_ids = set(vs)
            ej = next(iter(vs.values()), {}).get("name", "-")
            print(f"{nombre:<20} {len(vs):>8} {len(set(vs) - base_ids):>15}  {ej}")
            if not vs and parece_bloqueo(page):
                print("  -> el sitio muestra una verificación de seguridad. Se detiene la prueba.")
                break

        # ¿avanzar (siguiente / ver más / scroll) trae más anuncios en la misma página?
        pausa()
        cargar(page, variantes[0][1])
        antes = len(vehiculos_en_html(page.content()))
        accion = avanzar(page)
        page.wait_for_timeout(2500)
        despues = len(vehiculos_en_html(page.content()))
        print(f"\nAvanzar en el listado base: acción={accion} | anuncios antes={antes} después={despues}")
        browser.close()


# ---------------------------------------------------------------- ejecución normal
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
    ap.add_argument("--marcas", nargs="*", default=None)
    ap.add_argument("--anios", nargs="*", type=int, default=[],
                    help="además del listado por marca, recorre marca+año (solo si --probar confirmó que funciona)")
    ap.add_argument("--max-pasos", type=int, default=15, help="avances por listado")
    ap.add_argument("--visible", action="store_true")
    ap.add_argument("--probar", action="store_true", help="diagnóstico: no guarda nada")
    args = ap.parse_args()

    if args.probar:
        return probar(args)

    import psycopg2
    from psycopg2.extras import Json
    from playwright.sync_api import sync_playwright

    marcas = args.marcas or MARCAS
    conn = psycopg2.connect(**DB)
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute("INSERT INTO raw.scrape_run (fuente) VALUES (%s) RETURNING run_id", (FUENTE,))
    run_id = cur.fetchone()[0]
    print(f"== Ejecución {run_id} (lectura del listado, sin entrar a fichas) ==")

    leidos = nuevos = actualizados = errores = 0
    estado = "ok"
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=not args.visible)
            page = browser.new_page(user_agent=USER_AGENT)
            for marca in marcas:
                urls = [LISTADO.format(marca=marca.replace(" ", "+"))]
                urls += [f"{BASE_URL}/usados/-/autos/-/-/-/{a}?ots={marca.replace(' ', '+')}" for a in args.anios]
                for url in urls:
                    pausa()
                    try:
                        vs = recorrer(page, url, args.max_pasos)
                    except Bloqueado as b:
                        print(f"BLOQUEO en {b}: verificación de seguridad sin resolver. "
                              "Se detiene la ejecución (no se intenta eludir).")
                        errores += 1
                        estado = "bloqueado"
                        raise
                    except Exception as e:
                        print(f"[{marca}] error en {url}: {e}")
                        errores += 1
                        continue
                    for codigo, v in vs.items():
                        datos = a_registro(v, marca)
                        cur.execute(UPSERT, (codigo, FUENTE, v.get("url"), Json(datos), run_id, run_id))
                        ins = cur.fetchone()[0]
                        leidos += 1
                        nuevos += 1 if ins else 0
                        actualizados += 0 if ins else 1
                    print(f"[{marca}] {url.replace(BASE_URL, '')} -> {len(vs)} anuncios | "
                          f"acumulado: leídos {leidos}, nuevos {nuevos}, actualizados {actualizados}")
            browser.close()
    except Bloqueado:
        pass
    except KeyboardInterrupt:
        estado = "interrumpido"
    finally:
        cur.execute(
            """UPDATE raw.scrape_run SET finalizado_en = now(), leidos=%s, nuevos=%s,
               actualizados=%s, errores=%s, estado=%s WHERE run_id=%s""",
            (leidos, nuevos, actualizados, errores, estado, run_id))
        conn.close()

    print(f"\nResumen ejecución {run_id}: leídos {leidos} | nuevos {nuevos} | "
          f"actualizados {actualizados} | errores {errores} | estado {estado}")


if __name__ == "__main__":
    main()
