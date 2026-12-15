"""
Dashboard (Streamlit). Consulta SOLO el datamart (dwh.fact_anuncio) y el historial del worker.

Uso:  streamlit run dashboard/app.py --server.port 8610
"""
import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common.datamart import leer_corridas, leer_datamart, leer_rechazados  # noqa: E402

st.set_page_config(page_title="Autos usados Ecuador · BI", layout="wide")
st.title("Autos usados en Ecuador · Panel de indicadores")
st.caption("Fuente: anuncios públicos de ecuador.patiotuerca.com (listado) · datos del datamart (dwh.fact_anuncio)")


@st.cache_data(ttl=60)
def cargar():
    return leer_datamart()


df = cargar()
if df.empty:
    st.warning("El datamart está vacío. Ejecuta el worker y luego `python etl/clean.py`.")
    st.stop()

# ---------------- Filtros ----------------
with st.sidebar:
    st.header("Filtros")
    marcas = st.multiselect("Marca", sorted(df["marca"].dropna().unique()))
    a0, a1 = int(df["anio"].min()), int(df["anio"].max())
    rango_anio = st.slider("Año del vehículo", a0, a1, (a0, a1)) if a0 < a1 else (a0, a1)
    provs = st.multiselect("Provincia", sorted(df["provincia"].dropna().unique())) if df["provincia"].notna().any() else []
f = df[df["anio"].between(*rango_anio)]
if marcas:
    f = f[f["marca"].isin(marcas)]
if provs:
    f = f[f["provincia"].isin(provs)]

# ---------------- Indicadores ----------------
ultima = df["ultima_captura"].max()
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Anuncios válidos (total)", f"{len(df):,}".replace(",", "."))
c2.metric("En el filtro actual", f"{len(f):,}".replace(",", "."))
c3.metric("Precio mediana", f"${f['precio_usd'].median():,.0f}".replace(",", "."))
c4.metric("Precio promedio", f"${f['precio_usd'].mean():,.0f}".replace(",", "."))
c5.metric("Última actualización", ultima.tz_convert("America/Guayaquil").strftime("%d/%m/%Y %H:%M") if pd.notna(ultima) else "—")
if len(df) < 1000:
    st.warning(f"Hay {len(df)} registros válidos: todavía no se alcanza el mínimo de 1.000 de la actividad.")

if f.empty:
    st.info("No hay anuncios con esos filtros.")
    st.stop()

# ---------------- Gráficos ----------------
izq, der = st.columns(2)
top = f.groupby("marca")["precio_usd"].agg(mediana="median", anuncios="count").query("anuncios >= 3") \
       .sort_values("anuncios", ascending=False).head(15).reset_index()
izq.subheader("Precio mediana por marca (marcas con 3+ anuncios)")
izq.plotly_chart(px.bar(top, x="marca", y="mediana", hover_data=["anuncios"], labels={"mediana": "USD"}),
                 width="stretch")

por_anio = f.groupby("anio")["precio_usd"].agg(mediana="median", promedio="mean", anuncios="count").reset_index()
der.subheader("Precio por año del vehículo")
der.plotly_chart(px.line(por_anio, x="anio", y=["mediana", "promedio"], markers=True,
                         labels={"value": "USD", "anio": "Año", "variable": ""}), width="stretch")

izq, der = st.columns(2)
izq.subheader("Distribución de precios")
izq.plotly_chart(px.histogram(f, x="precio_usd", nbins=40, labels={"precio_usd": "Precio (USD)"}),
                 width="stretch")
der.subheader("Distribución de kilometraje")
if f["kilometraje"].notna().any():
    der.plotly_chart(px.histogram(f.dropna(subset=["kilometraje"]), x="kilometraje", nbins=40,
                                  labels={"kilometraje": "Kilometraje (km)"}), width="stretch")
else:
    der.info("Sin datos de kilometraje.")

izq, der = st.columns(2)
izq.subheader("Anuncios por ubicación")
col_ubic = "ciudad" if f["ciudad"].notna().any() else "provincia"
ubic = f[col_ubic].fillna("Sin dato").value_counts().head(15).reset_index()
ubic.columns = [col_ubic, "anuncios"]
izq.plotly_chart(px.bar(ubic, x=col_ubic, y="anuncios"), width="stretch")

der.subheader("Anuncios nuevos por fecha de captura")
tend = f.assign(dia=f["primera_captura"].dt.tz_convert("America/Guayaquil").dt.date) \
        .groupby("dia").size().reset_index(name="anuncios_nuevos")
der.plotly_chart(px.bar(tend, x="dia", y="anuncios_nuevos"), width="stretch")

st.subheader("Precio vs. kilometraje")
dd = f.dropna(subset=["kilometraje"])
if not dd.empty:
    st.plotly_chart(px.scatter(dd, x="kilometraje", y="precio_usd", color="anio", hover_data=["marca", "modelo"],
                               labels={"kilometraje": "Kilometraje (km)", "precio_usd": "Precio (USD)"}),
                    width="stretch")

# ---------------- Estado del proceso de captura ----------------
st.divider()
st.subheader("Estado del scraping y calidad de datos")
izq, der = st.columns(2)
try:
    corridas = leer_corridas()
    izq.markdown("**Últimas ejecuciones del worker**")
    izq.dataframe(corridas, width="stretch", hide_index=True)
    rech = leer_rechazados()
    der.markdown("**Registros descartados por motivo**")
    der.dataframe(rech, width="stretch", hide_index=True)
except Exception as e:  # sin conexión a la base
    st.info(f"No se pudo leer el historial del worker: {e}")
