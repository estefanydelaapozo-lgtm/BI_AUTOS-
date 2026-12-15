"""
Limpieza y validación: raw.anuncio -> dwh.fact_anuncio (+ dwh.rechazado) y reporte de calidad.

Uso:  python etl/clean.py
Se puede ejecutar las veces que se quiera: es idempotente.
"""
import json
import re
import sys
import unicodedata
from pathlib import Path

import pandas as pd
import psycopg2
from psycopg2.extras import execute_values

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scraper"))
from config import DB, MARCAS  # noqa: E402

# ciudad -> provincia (la fuente no entrega la provincia; se deduce de la ciudad)
_CP = {
    "Santo Domingo": "Santo Domingo de los Tsáchilas", "Quito": "Pichincha", "Sangolquí": "Pichincha",
    "Cayambe": "Pichincha", "Guayaquil": "Guayas", "Durán": "Guayas", "Daule": "Guayas",
    "Samborondón": "Guayas", "Milagro": "Guayas", "Cuenca": "Azuay", "Ambato": "Tungurahua",
    "Manta": "Manabí", "Portoviejo": "Manabí", "Machala": "El Oro", "Loja": "Loja",
    "Riobamba": "Chimborazo", "Ibarra": "Imbabura", "Otavalo": "Imbabura", "Esmeraldas": "Esmeraldas",
    "Latacunga": "Cotopaxi", "Quevedo": "Los Ríos", "Babahoyo": "Los Ríos",
    "La Libertad": "Santa Elena", "Salinas": "Santa Elena", "Santa Elena": "Santa Elena",
    "Azogues": "Cañar", "Tulcán": "Carchi", "Puyo": "Pastaza", "Tena": "Napo", "Macas": "Morona Santiago",
    "Guaranda": "Bolívar", "Zamora": "Zamora Chinchipe", "Lago Agrio": "Sucumbíos", "Orellana": "Orellana",
}
CIUDAD_PROVINCIA = {k.lower(): v for k, v in _CP.items()}

# ---- Reglas de validación (documentarlas en el informe) ----
RANGO_PRECIO = (500, 250_000)
RANGO_ANIO = (1980, 2027)
RANGO_KM = (0, 1_000_000)


def norm(s):
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", s).strip()


SIGLAS = {"BMW", "JAC", "BYD", "MG", "GMC", "DFSK", "JMC", "GAC", "UAZ"}


def norm_marca(x):
    """'nissan ' -> 'Nissan'; 'bmw' -> 'BMW'. Unifica mayúsculas y espacios para no partir una marca en dos."""
    x = re.sub(r"\s+", " ", str(x)).strip()
    return x.upper() if x.upper() in SIGLAS else x.title()


def norm_texto(x):
    """Quita espacios sobrantes (no cambia mayúsculas: hay modelos como 'CX-5' o 'D-Max')."""
    return re.sub(r"\s+", " ", str(x)).strip() if x else None


def a_numero(s):
    """'12.500', '$12,500.00', '85.000 km' -> numero. None si no hay."""
    if s is None:
        return None
    s = re.sub(r"[^\d.,]", "", str(s))
    if not s:
        return None
    m = re.search(r"[.,](\d{1,2})$", s)
    try:
        if m:
            ent = re.sub(r"[.,]", "", s[:m.start()])
            return float(f"{ent or 0}.{m.group(1)}")
        return float(re.sub(r"[.,]", "", s))
    except ValueError:
        return None


def buscar_ficha(ficha, *terminos):
    for k, v in (ficha or {}).items():
        nk = norm(k)
        if any(t in nk for t in terminos):
            return v
    return None


def precio_json_ld(json_ld):
    """Busca offers.price dentro de los bloques JSON-LD."""
    def rec(o):
        if isinstance(o, dict):
            if "price" in o:
                return o["price"]
            for v in o.values():
                r = rec(v)
                if r is not None:
                    return r
        elif isinstance(o, list):
            for v in o:
                r = rec(v)
                if r is not None:
                    return r
        return None
    for bloque in json_ld or []:
        try:
            r = rec(json.loads(bloque))
            if r is not None:
                return r
        except Exception:
            continue
    return None


def detectar(patrones, texto):
    t = norm(texto)
    for etiqueta, rx in patrones:
        if re.search(rx, t):
            return etiqueta
    return None


TRANSMISION = [("Automática", r"automatic"), ("Mecánica", r"\b(mecanic|manual)")]
COMBUSTIBLE = [("Híbrido", r"hibrid"), ("Eléctrico", r"electric"),
               ("Diésel", r"die?sel"), ("Gasolina", r"gasolina|nafta")]
CARROCERIA = [("SUV", r"\bsuv\b|todoterreno|jeep"), ("Camioneta", r"camioneta|pick ?up|doble cabina"),
              ("Sedán", r"sedan"), ("Hatchback", r"hatchback"), ("Van", r"\bvan\b|furgoneta")]


def parsear(datos):
    titulo = datos.get("titulo") or ""
    texto = datos.get("texto") or ""
    ficha = datos.get("ficha") or {}

    # Precio: JSON-LD > ficha > primer valor con $ en el texto
    precio = a_numero(precio_json_ld(datos.get("json_ld")))
    if precio is None:
        precio = a_numero(buscar_ficha(ficha, "precio"))
    if precio is None:
        m = re.search(r"\$\s*([\d.,]+)", texto)
        precio = a_numero(m.group(1)) if m else None

    # Año
    anio = a_numero(buscar_ficha(ficha, "ano", "anio"))
    if anio is None:
        m = re.search(r"\b(19[89]\d|20[0-3]\d)\b", titulo) or re.search(r"\b(19[89]\d|20[0-3]\d)\b", texto)
        anio = int(m.group(1)) if m else None

    # Kilometraje
    km = a_numero(buscar_ficha(ficha, "kilometraje", "recorrido"))
    if km is None:
        m = re.search(r"([\d.,]+)\s*km\b", texto, re.I)
        km = a_numero(m.group(1)) if m else None

    # Marca y modelo
    marca = buscar_ficha(ficha, "marca")
    if not marca:
        base = norm(titulo)
        for m_ in sorted(MARCAS, key=len, reverse=True):
            if m_ in base:
                marca = m_.title()
                break
    modelo = buscar_ficha(ficha, "modelo")
    if not modelo and marca:
        resto = re.split(re.escape(norm(marca)), norm(titulo), maxsplit=1)
        if len(resto) == 2:
            modelo = re.split(r"\b(19|20)\d{2}\b", resto[1])[0].strip(" -|,") or None
            modelo = modelo.title() if modelo else None

    trans = buscar_ficha(ficha, "transmision") or detectar(TRANSMISION, texto)
    comb = buscar_ficha(ficha, "combustible") or detectar(COMBUSTIBLE, texto)
    carro = buscar_ficha(ficha, "carroceria", "tipo de vehiculo") or detectar(CARROCERIA, titulo + " " + texto[:1500])
    ciudad = buscar_ficha(ficha, "ciudad", "ubicacion")
    prov = buscar_ficha(ficha, "provincia")
    if not prov and ciudad:
        prov = CIUDAD_PROVINCIA.get(str(ciudad).strip().lower())

    return dict(
        marca=norm_marca(marca) if marca else None,
        modelo=norm_texto(modelo),
        anio=int(anio) if anio else None,
        kilometraje=int(km) if km is not None else None,
        precio_usd=precio,
        transmision=trans, combustible=comb, carroceria=carro,
        ciudad=norm_texto(ciudad), provincia=norm_texto(prov),
    )


def validar(r):
    if not r["marca"]:
        return "sin_marca"
    if r["precio_usd"] is None:
        return "sin_precio"
    if r["anio"] is None:
        return "sin_anio"
    if not (RANGO_PRECIO[0] <= r["precio_usd"] <= RANGO_PRECIO[1]):
        return "precio_fuera_de_rango"
    if not (RANGO_ANIO[0] <= r["anio"] <= RANGO_ANIO[1]):
        return "anio_fuera_de_rango"
    if r["kilometraje"] is not None and not (RANGO_KM[0] <= r["kilometraje"] <= RANGO_KM[1]):
        return "km_fuera_de_rango"
    return None


def main():
    conn = psycopg2.connect(**DB)
    cur = conn.cursor()
    cur.execute("SELECT anuncio_id, url, fuente, datos, primera_captura, ultima_captura FROM raw.anuncio")
    filas = cur.fetchall()
    print(f"Registros originales (raw): {len(filas)}")

    registros, rechazados = [], []
    for aid, url, fuente, datos, pc, uc in filas:
        r = parsear(datos)
        motivo = validar(r)
        if motivo:
            rechazados.append((aid, motivo))
            continue
        r.update(anuncio_id=aid, url=url, fuente=fuente, primera_captura=pc, ultima_captura=uc)
        registros.append(r)

    df = pd.DataFrame(registros)
    # Posibles republicaciones: mismas características con otro código -> se cuenta una sola vez
    if not df.empty:
        clave = ["marca", "modelo", "anio", "kilometraje", "precio_usd", "ciudad"]
        dup = df.duplicated(subset=clave, keep="first") & df["kilometraje"].notna()
        for aid in df.loc[dup, "anuncio_id"]:
            rechazados.append((aid, "posible_republicacion"))
        df = df[~dup]

    cols = ["anuncio_id", "marca", "modelo", "anio", "kilometraje", "precio_usd", "transmision",
            "combustible", "carroceria", "ciudad", "provincia", "url", "fuente",
            "primera_captura", "ultima_captura"]

    cur.execute("TRUNCATE dwh.rechazado")
    if rechazados:
        execute_values(cur, "INSERT INTO dwh.rechazado (anuncio_id, motivo) VALUES %s", rechazados)
        cur.execute("DELETE FROM dwh.fact_anuncio WHERE anuncio_id = ANY(%s)", ([a for a, _ in rechazados],))
    if not df.empty:
        datos_ins = [tuple(None if pd.isna(v) else v for v in row) for row in df[cols].itertuples(index=False)]
        execute_values(cur, f"""
            INSERT INTO dwh.fact_anuncio ({",".join(cols)}) VALUES %s
            ON CONFLICT (anuncio_id) DO UPDATE SET
              {",".join(f"{c}=EXCLUDED.{c}" for c in cols[1:])}, procesado_en = now()""", datos_ins)
    conn.commit()

    # ---- Reporte de calidad (para el informe) ----
    reporte = {
        "registros_originales": len(filas),
        "registros_validos": int(len(df)),
        "rechazados_por_motivo": pd.Series([m for _, m in rechazados]).value_counts().to_dict() if rechazados else {},
        "cumple_minimo_1000": bool(len(df) >= 1000),
    }
    if not df.empty:
        reporte["faltantes_pct"] = (df[cols[1:11]].isna().mean() * 100).round(1).to_dict()
        reporte["resumen_numerico"] = df[["anio", "kilometraje", "precio_usd"]].astype(float).describe().round(1).to_dict()
        reporte["registros_por_marca"] = df["marca"].value_counts().head(15).to_dict()
    Path("reports").mkdir(exist_ok=True)
    Path("reports/calidad.json").write_text(json.dumps(reporte, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(json.dumps(reporte, ensure_ascii=False, indent=2, default=str))
    print("\nGuardado en reports/calidad.json")
    conn.close()


if __name__ == "__main__":
    main()
