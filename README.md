# BI Autos Ecuador · del scraping dinámico a un modelo

Actividad integradora de Inteligencia de Negocios (UPSE, 2026-2).
**Pregunta:** ¿se puede estimar el precio publicado de un auto usado a partir de sus características?
**Fuente:** anuncios de autos usados de Mercado Libre Ecuador mediante su **API oficial** (fuente alternativa; Patiotuerca se descartó por bloqueo, ver informe). *Uso sujeto a la aprobación del docente.* **Enfoque:** regresión.

## Estado actual y limitaciones (léase primero)

- **Fuente usada para los datos actuales:** Patiotuerca (listado). El sitio muestra una verificación de seguridad; se detuvo la
  extracción sin eludirla. Datos logrados: **54 crudos, 52 válidos** (mínimo de la actividad: 1.000, **no se cumple**).
- **Fuente alternativa:** API oficial de Mercado Libre (`scraper/worker_ml.py`). Sin credenciales responde 403 y el worker se
  detiene. Falta crear la aplicación en el DevCenter y la aprobación del docente.
- El modelo se entrena con los 52 registros solo para **demostrar el flujo completo**; sus métricas no son confiables.
- `provincia` se deduce de la ciudad en `etl/clean.py`.

## Arquitectura

```
Mercado Libre Ecuador (API, resultados paginados)
   └─► scraper/worker_ml.py ─► raw.anuncio (datos originales, UPSERT)   ┐
                                                                             │ PostgreSQL (Docker, :5455)
        etl/clean.py ─► dwh.fact_anuncio (datamart) + dwh.rechazado ◄────────┘
              ├─► dashboard/app.py (Streamlit, :8610)
              └─► ml/train.py ─► models/modelo_precio.joblib ─► api/main.py (FastAPI, :8110) ─► web/index.html
```

## Puertos (elegidos para no chocar con otros proyectos)

| Servicio | Puerto |
|---|---|
| PostgreSQL (contenedor `autos_pg`) | 5455 |
| API + aplicación web | 8110 |
| Dashboard | 8610 |

Comprobar que estén libres: `Get-NetTCPConnection -LocalPort 5455,8110,8610 -ErrorAction SilentlyContinue`
(si no imprime nada, están libres). Se cambian solo en `.env`.

## 1. Puesta en marcha

```powershell
copy .env.example .env
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
docker compose up -d          # crea los esquemas raw y dwh la primera vez
```
Si cambias `sql/01_schema.sql` después de la primera vez: `docker compose down -v` y `docker compose up -d` (borra los datos).

## 2. Recolección (worker)

El worker consulta la **API oficial de Mercado Libre** (sitio `MEC`, categoría Vehículos, condición usado), pagina los
resultados y guarda solo características del vehículo y precio (nada del vendedor). Si la API responde 401/403/429
(sin permiso o límite de uso), **se detiene** y registra la ejecución como `bloqueado`: no reintenta ni elude nada.

```powershell
python scraper/worker_ml.py --probar          # 1 solicitud de diagnóstico (no guarda)
python scraper/worker_ml.py --marcas nissan   # prueba corta
python scraper/worker_ml.py                   # todas las marcas de scraper/config.py
```
Si la API exige credenciales, crea una aplicación en developers.mercadolibre.com.ec y pon `ML_CLIENT_ID` y
`ML_CLIENT_SECRET` en `.env`. **Verifica** en `scraper/config.py` el id de categoría (`ML_CATEGORIA`) y el filtro de
condición, que se dejaron como valores a confirmar contra la documentación.

> `scraper/worker_listado.py` (Patiotuerca) se conserva solo como evidencia: el sitio mostró una verificación de
> seguridad y se dejó de usar.

**Dos ejecuciones sin duplicados** (evidencia para el informe): corre el worker dos veces (por ejemplo en días distintos) y
comprueba que en la segunda `nuevos` baja y `actualizados` sube:

```powershell
docker exec -it autos_pg psql -U autos -d autos_db -c "SELECT run_id, iniciado_en, leidos, nuevos, actualizados, errores, estado FROM raw.scrape_run ORDER BY run_id;"
docker exec -it autos_pg psql -U autos -d autos_db -c "SELECT count(*) AS filas, count(DISTINCT anuncio_id) AS distintos FROM raw.anuncio;"
```

## 3. Limpieza y datamart

```powershell
python etl/clean.py        # idempotente; escribe reports/calidad.json
docker exec -it autos_pg psql -U autos -d autos_db -c "SELECT * FROM dwh.v_resumen;"
docker exec -it autos_pg psql -U autos -d autos_db -c "SELECT motivo, count(*) FROM dwh.rechazado GROUP BY motivo;"
```
Reglas: precio 500–250.000 USD, año 1980–2027, kilometraje 0–1.000.000; se descartan registros sin marca, precio o año y las
posibles republicaciones (misma marca, modelo, año, kilometraje, precio y ciudad con otro código).

## 4. Dashboard

```powershell
streamlit run dashboard/app.py --server.port 8610
```
Muestra total de anuncios válidos, fecha de última actualización, precios por marca y año, distribuciones, anuncios por
ubicación, tendencia de anuncios nuevos, historial del worker y registros descartados. Consulta el datamart.

## 5. Entrenamiento (proceso independiente)

```powershell
python ml/train.py
```
Compara una **línea base** (mediana de precio por marca) con **Ridge**, **Random Forest** y **Gradient Boosting**
(predicen log(precio)). Partición 80/20 con semilla fija; el modelo se elige por validación cruzada de 5 pliegues
usando solo el conjunto de entrenamiento; se informan MAE, RMSE y R² en el conjunto de prueba. El modelo final se
reentrena con todos los datos y se guarda **con su preprocesamiento** en `models/modelo_precio.joblib`.
Genera `models/metricas.json`, `reports/real_vs_predicho.png`, `reports/importancia_variables.png` y
`reports/mayores_errores.csv`.

## 6. Backend y aplicación web

```powershell
uvicorn api.main:app --port 8110
```
Abre http://localhost:8110 (formulario). El backend carga el modelo **una sola vez al iniciar** y no entrena nada.

| Ruta | Función |
|---|---|
| `GET /health` | confirma que el modelo está cargado y muestra sus métricas |
| `GET /opciones` | marcas, modelos y ciudades conocidos |
| `POST /predict` | recibe las características y devuelve el precio estimado |
| `GET /docs` | documentación interactiva (útil para el video) |

Ejemplo:
```powershell
curl -X POST http://localhost:8110/predict -H "Content-Type: application/json" -d '{\"marca\":\"Nissan\",\"modelo\":\"Frontier\",\"anio\":2020,\"kilometraje\":80000}'
```

## Limitaciones conocidas
- El precio es el **publicado**, no el de venta final.
- El listado no incluye transmisión, combustible ni carrocería (solo están en las fichas protegidas): el modelo usa marca, modelo, año, kilometraje y ubicación.
- Una sola fuente y un periodo corto; el modelo pierde precisión con marcas o modelos poco frecuentes.
- La estructura de la página puede cambiar y obligar a ajustar el worker.

## Reglas de scraping
Fuente pública; sin inicio de sesión, CAPTCHA ni paywall; no se evade ninguna protección; pausas de 1,5–3 s entre solicitudes;
no se guardan datos personales (teléfonos ni nombres de vendedores); se registra la fuente y la fecha de cada captura.
`robots.txt` (revisado el 14/12/2026) permite `/` salvo `/api/` y `/particulares/`, rutas que este proyecto no usa.
