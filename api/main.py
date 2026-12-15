"""
Backend (FastAPI): carga el modelo guardado UNA vez al iniciar y expone la predicción.
También sirve la aplicación web (carpeta web/) en la misma dirección.

Uso:  uvicorn api.main:app --port 8110      (o:  python api/main.py)
Rutas:  GET /health · GET /opciones · POST /predict · GET /  (formulario)
"""
import os
from contextlib import asynccontextmanager
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

RAIZ = Path(__file__).resolve().parents[1]
RUTA_MODELO = Path(os.getenv("MODEL_PATH", RAIZ / "models" / "modelo_precio.joblib"))
ESTADO = {}


@asynccontextmanager
async def lifespan(app):
    if RUTA_MODELO.exists():
        ESTADO["paquete"] = joblib.load(RUTA_MODELO)   # carga única; no se entrena aquí
        p = ESTADO["paquete"]
        print(f"Modelo cargado: {p['nombre_modelo']} · entrenado {p['entrenado_en']} · {p['n_registros']} registros")
    else:
        print(f"AVISO: no existe {RUTA_MODELO}. Ejecuta primero: python ml/train.py")
    yield


app = FastAPI(title="Estimador de precio de autos usados (Ecuador)", version="1.0", lifespan=lifespan)


class Auto(BaseModel):
    marca: str = Field(min_length=1, examples=["Nissan"])
    modelo: str | None = Field(default=None, examples=["Frontier"])
    anio: int = Field(ge=1980, le=2027, examples=[2020])
    kilometraje: int | None = Field(default=None, ge=0, le=1_000_000, examples=[80000])
    ciudad: str | None = None
    provincia: str | None = None
    transmision: str | None = None
    combustible: str | None = None
    carroceria: str | None = None


def _paquete():
    if "paquete" not in ESTADO:
        raise HTTPException(503, "El modelo aún no está entrenado. Ejecuta: python ml/train.py")
    return ESTADO["paquete"]


@app.get("/health")
def health():
    p = ESTADO.get("paquete")
    if not p:
        return {"modelo_cargado": False}
    return {"modelo_cargado": True, "modelo": p["nombre_modelo"], "entrenado_en": p["entrenado_en"],
            "registros_entrenamiento": p["n_registros"], "variables": p["features"],
            "metricas_prueba": p["metricas_prueba"]}


@app.get("/opciones")
def opciones():
    p = _paquete()
    return {"marcas": sorted(p["opciones"]), "modelos_por_marca": p["opciones"],
            "ciudades": p["ciudades"], "rangos": p["rangos"]}


@app.post("/predict")
def predict(auto: Auto):
    p = _paquete()
    datos = auto.model_dump()
    datos["marca"] = datos["marca"].strip().title()
    if datos.get("modelo"):
        datos["modelo"] = datos["modelo"].strip()
    fila = {c: (np.nan if datos.get(c) in (None, "") else datos[c]) for c in p["features"]}
    X = pd.DataFrame([fila], columns=p["features"])
    precio = float(p["pipeline"].predict(X)[0])
    mae = float(p["metricas_prueba"]["MAE"])

    avisos = []
    if datos["marca"] not in p["opciones"]:
        avisos.append("La marca no aparece en los datos de entrenamiento: la estimación es poco confiable.")
    elif datos.get("modelo") and datos["modelo"] not in p["opciones"][datos["marca"]]:
        avisos.append("Ese modelo no aparece en los datos de entrenamiento: la estimación es poco confiable.")
    a0, a1 = p["rangos"]["anio"]
    if not (a0 <= datos["anio"] <= a1):
        avisos.append(f"El año está fuera del rango visto en el entrenamiento ({a0}-{a1}).")
    if datos.get("kilometraje") is None and "kilometraje" in p["features"]:
        avisos.append("Sin kilometraje la estimación es menos precisa.")

    return {"precio_estimado_usd": round(precio, 2),
            "margen_tipico_usd": round(mae, 2),
            "rango_referencial_usd": [round(max(precio - mae, 0), 2), round(precio + mae, 2)],
            "nota": "El margen es el error absoluto medio (MAE) en datos de prueba; no es un intervalo de confianza.",
            "modelo": p["nombre_modelo"], "avisos": avisos}


# La aplicación web va al final para que no tape las rutas de la API
app.mount("/", StaticFiles(directory=str(RAIZ / "web"), html=True), name="web")


if __name__ == "__main__":
    import sys
    import uvicorn
    sys.path.insert(0, str(RAIZ))
    uvicorn.run("api.main:app", host="127.0.0.1", port=int(os.getenv("API_PORT", "8110")))
