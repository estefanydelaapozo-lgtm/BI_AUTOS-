"""
Lectura del datamart (dwh.fact_anuncio) compartida por el dashboard, el entrenamiento y la API.

Todo el sistema consulta el datamart, no la tabla de datos originales.
Para pruebas sin base de datos se puede definir DATAMART_CSV=ruta.csv (mismas columnas).
"""
import os
import sys
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "scraper"))

COLUMNAS = ["anuncio_id", "marca", "modelo", "anio", "kilometraje", "precio_usd", "transmision",
            "combustible", "carroceria", "ciudad", "provincia", "url", "fuente",
            "primera_captura", "ultima_captura"]


def _conectar():
    import psycopg2
    from config import DB
    return psycopg2.connect(**DB)


def _consulta(sql):
    conn = _conectar()
    try:
        cur = conn.cursor()
        cur.execute(sql)
        cols = [d[0] for d in cur.description]
        return pd.DataFrame(cur.fetchall(), columns=cols)
    finally:
        conn.close()


def leer_datamart():
    """DataFrame con todos los anuncios válidos del datamart."""
    csv = os.getenv("DATAMART_CSV")
    if csv:
        df = pd.read_csv(csv, parse_dates=["primera_captura", "ultima_captura"])
    else:
        df = _consulta(f"SELECT {', '.join(COLUMNAS)} FROM dwh.fact_anuncio")
    df["precio_usd"] = pd.to_numeric(df["precio_usd"], errors="coerce")
    df["anio"] = pd.to_numeric(df["anio"], errors="coerce")
    df["kilometraje"] = pd.to_numeric(df["kilometraje"], errors="coerce")
    for c in ("primera_captura", "ultima_captura"):
        df[c] = pd.to_datetime(df[c], utc=True, errors="coerce")
    return df


def leer_corridas():
    """Historial del worker (raw.scrape_run). Vacío si se usa DATAMART_CSV."""
    if os.getenv("DATAMART_CSV"):
        return pd.DataFrame()
    return _consulta("""SELECT run_id, iniciado_en, finalizado_en, leidos, nuevos, actualizados,
                               errores, estado FROM raw.scrape_run ORDER BY run_id DESC LIMIT 20""")


def leer_rechazados():
    """Registros descartados por motivo (dwh.rechazado)."""
    if os.getenv("DATAMART_CSV"):
        return pd.DataFrame()
    return _consulta("SELECT motivo, count(*) AS registros FROM dwh.rechazado GROUP BY motivo ORDER BY 2 DESC")
