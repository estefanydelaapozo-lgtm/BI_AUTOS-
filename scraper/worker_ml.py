"""
Worker de captura desde la API oficial de Mercado Libre Ecuador (sitio MEC), categoría Vehículos.

Reglas que respeta (consigna de la actividad):
- Usa la API pública documentada por Mercado Libre (https://developers.mercadolibre.com.ec), no
  automatiza el sitio web ni intenta saltarse protecciones.
- Si la API responde 401/403 (sin permiso) o 429 (límite de uso), el worker SE DETIENE y registra la
  ejecución como 'bloqueado'. No reintenta en bucle ni cambia de credenciales o de red.
- Pausas entre solicitudes y paginación limitada (la API restringe el desplazamiento por consulta).
- No guarda datos del vendedor (nombre, contacto, reputación): solo características del vehículo.
- Guarda en raw.anuncio con UPSERT (sin duplicados), en el mismo formato que lee etl/clean.py.

Credenciales (opcionales según lo que exija la API; van en .env, nunca en el repositorio):
    ML_CLIENT_ID, ML_CLIENT_SECRET   -> se pide un token con el flujo client_credentials

Uso:
    python scraper/worker_ml.py --probar                   # 1 solicitud, muestra qué devuelve; no guarda
    python scraper/worker_ml.py --marcas nissan kia        # prueba corta
    python scraper/worker_ml.py                            # todas las marcas de config.py
"""
import argparse
import random
import sys
import time

import requests

from config import (DB, MARCAS, ML_API, ML_CATEGORIA, ML_CLIENT_ID, ML_CLIENT_SECRET,
                    ML_CONDICION_USADO, ML_FUENTE, ML_MAX_OFFSET, ML_SITE, PAUSA_MAX, PAUSA_MIN,
                    USER_AGENT)

PAGINA = 50  # máximo de resultados por solicitud


class Bloqueado(Exception):
    """La API negó el acceso o el límite de uso: se detiene la ejecución."""


# ---------------------------------------------------------------- acceso a la API
def obtener_token():
    if not (ML_CLIENT_ID and ML_CLIENT_SECRET):
        return None
    r = requests.post(f"{ML_API}/oauth/token", timeout=30,
                      headers={"accept": "application/json", "content-type": "application/x-www-form-urlencoded"},
                      data={"grant_type": "client_credentials", "client_id": ML_CLIENT_ID,
                            "client_secret": ML_CLIENT_SECRET})
    if r.status_code != 200:
        raise Bloqueado(f"no se pudo obtener token ({r.status_code}): {r.text[:200]}")
    return r.json().get("access_token")


def pausa():
    time.sleep(random.uniform(PAUSA_MIN, PAUSA_MAX))


def buscar(sesion, token, texto, offset):
    params = {"category": ML_CATEGORIA, "q": texto, "limit": PAGINA, "offset": offset,
              "ITEM_CONDITION": ML_CONDICION_USADO}
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    r = sesion.get(f"{ML_API}/sites/{ML_SITE}/search", params=params, headers=headers, timeout=30)
    if r.status_code in (401, 403, 429):
        raise Bloqueado(f"la API respondió {r.status_code} ({r.reason}). Se detiene: no se intenta eludir.")
    r.raise_for_status()
    return r.json()


# ---------------------------------------------------------------- transformación
def _attr(item, *ids):
    """Valor de un atributo del anuncio (p. ej. BRAND, MODEL, VEHICLE_YEAR, KILOMETERS)."""
    for a in item.get("attributes") or []:
        if a.get("id") in ids:
            struct = a.get("value_struct")
            if isinstance(struct, dict) and struct.get("number") is not None:
                return struct["number"]
            return a.get("value_name")
    return None


def _lugar(item, clave):
    loc = item.get("location") or item.get("seller_address") or {}
    v = loc.get(clave)
    return v.get("name") if isinstance(v, dict) else v


def a_registro(item, consulta):
    """Convierte un resultado de la API al formato de raw.anuncio.datos que lee clean.py.
    Solo características del vehículo y precio; nada del vendedor."""
    if item.get("currency_id") not in (None, "USD"):
        return None
    ficha = {
        "Marca": _attr(item, "BRAND"), "Modelo": _attr(item, "MODEL"),
        "Año": _attr(item, "VEHICLE_YEAR", "YEAR"), "Kilometraje": _attr(item, "KILOMETERS"),
        "Precio": item.get("price"),
        "Transmisión": _attr(item, "TRANSMISSION"), "Combustible": _attr(item, "FUEL_TYPE"),
        "Carrocería": _attr(item, "VEHICLE_BODY_TYPE", "BODY_TYPE"),
        "Ciudad": _lugar(item, "city"), "Provincia": _lugar(item, "state"),
    }
    ficha = {k: str(v) for k, v in ficha.items() if v not in (None, "")}
    return {
        "titulo": item.get("title") or "", "texto": "", "ficha": ficha, "json_ld": [], "meta": [],
        "origen": "api-mercadolibre", "marca_busqueda": consulta,
    }


# ---------------------------------------------------------------- modo diagnóstico
def probar(consulta):
    sesion = requests.Session()
    token = obtener_token()
    print(f"Token: {'sí' if token else 'no (sin credenciales en .env)'}")
    datos = buscar(sesion, token, consulta, 0)
    res = datos.get("results", [])
    total = (datos.get("paging") or {}).get("total")
    print(f"Consulta '{consulta}': {len(res)} resultados en esta página | total reportado: {total}")
    for it in res[:3]:
        reg = a_registro(it, consulta)
        print(" -", it.get("id"), reg["ficha"] if reg else "(no USD, se omite)")
    print("\nSi esto funciona, ejecuta el worker completo. Si responde 401/403/429, no insistas: avísale al docente.")


# ---------------------------------------------------------------- ejecución normal
UPSERT = """
INSERT INTO raw.anuncio (anuncio_id, fuente, url, datos, run_id_primero, run_id_ultimo)
VALUES (%s, %s, %s, %s, %s, %s)
ON CONFLICT (anuncio_id) DO UPDATE SET
    url = EXCLUDED.url, datos = EXCLUDED.datos, ultima_captura = now(),
    n_capturas = raw.anuncio.n_capturas + 1, run_id_ultimo = EXCLUDED.run_id_ultimo
RETURNING (xmax = 0) AS insertado;
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--marcas", nargs="*", default=None)
    ap.add_argument("--probar", action="store_true", help="1 solicitud de diagnóstico; no guarda nada")
    args = ap.parse_args()
    marcas = args.marcas or MARCAS

    if args.probar:
        try:
            return probar(marcas[0])
        except Bloqueado as b:
            sys.exit(f"ACCESO NEGADO: {b}")

    import psycopg2
    from psycopg2.extras import Json

    conn = psycopg2.connect(**DB)
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute("INSERT INTO raw.scrape_run (fuente) VALUES (%s) RETURNING run_id", (ML_FUENTE,))
    run_id = cur.fetchone()[0]
    print(f"== Ejecución {run_id} (API de Mercado Libre, categoría {ML_CATEGORIA}) ==")

    leidos = nuevos = actualizados = errores = 0
    estado = "ok"
    try:
        sesion = requests.Session()
        token = obtener_token()
        for marca in marcas:
            for offset in range(0, ML_MAX_OFFSET, PAGINA):
                pausa()
                try:
                    datos = buscar(sesion, token, marca, offset)
                except Bloqueado as b:
                    print(f"ACCESO NEGADO: {b}")
                    estado, errores = "bloqueado", errores + 1
                    raise
                except Exception as e:
                    print(f"[{marca}] error en offset {offset}: {e}")
                    errores += 1
                    break
                res = datos.get("results", [])
                if not res:
                    break
                for it in res:
                    reg = a_registro(it, marca)
                    if not reg or not it.get("id"):
                        continue
                    cur.execute(UPSERT, (it["id"], ML_FUENTE, it.get("permalink"), Json(reg), run_id, run_id))
                    ins = cur.fetchone()[0]
                    leidos += 1
                    nuevos += 1 if ins else 0
                    actualizados += 0 if ins else 1
                if len(res) < PAGINA:
                    break
            print(f"[{marca}] acumulado: leídos {leidos}, nuevos {nuevos}, actualizados {actualizados}")
    except Bloqueado:
        pass
    except KeyboardInterrupt:
        estado = "interrumpido"
    finally:
        cur.execute("""UPDATE raw.scrape_run SET finalizado_en=now(), leidos=%s, nuevos=%s,
                       actualizados=%s, errores=%s, estado=%s WHERE run_id=%s""",
                    (leidos, nuevos, actualizados, errores, estado, run_id))
        conn.close()
    print(f"\nResumen ejecución {run_id}: leídos {leidos} | nuevos {nuevos} | "
          f"actualizados {actualizados} | errores {errores} | estado {estado}")


if __name__ == "__main__":
    main()
