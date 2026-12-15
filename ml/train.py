"""
Entrenamiento (proceso INDEPENDIENTE: se ejecuta a mano o programado, nunca por consulta).

Lee dwh.fact_anuncio, compara una línea base con tres modelos de regresión, elige el mejor por
validación cruzada (solo con datos de entrenamiento), informa MAE / RMSE / R² en el conjunto de prueba
y guarda el pipeline completo (preprocesamiento + modelo) en models/modelo_precio.joblib.

Uso:
    python ml/train.py
    python ml/train.py --csv ruta.csv      # solo para pruebas sin base de datos
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import joblib
import matplotlib
import numpy as np
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from sklearn.compose import ColumnTransformer, TransformedTargetRegressor  # noqa: E402
from sklearn.ensemble import GradientBoostingRegressor, RandomForestRegressor  # noqa: E402
from sklearn.impute import SimpleImputer  # noqa: E402
from sklearn.inspection import permutation_importance  # noqa: E402
from sklearn.linear_model import Ridge  # noqa: E402
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score  # noqa: E402
from sklearn.model_selection import KFold, RepeatedKFold, cross_val_score, train_test_split  # noqa: E402
from sklearn.pipeline import Pipeline  # noqa: E402
from sklearn.preprocessing import OneHotEncoder, StandardScaler  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from common.datamart import leer_datamart  # noqa: E402

OBJETIVO = "precio_usd"
NUMERICAS = ["anio", "kilometraje"]
CATEGORICAS_CANDIDATAS = ["marca", "modelo", "ciudad", "provincia", "transmision", "combustible", "carroceria"]
MIN_COBERTURA = 0.30  # una variable categórica se usa solo si tiene al menos 30 % de datos
MIN_REGISTROS = 30  # solo para poder demostrar el flujo; el mínimo de la actividad es 1.000


def elegir_variables(df):
    cats = []
    for c in CATEGORICAS_CANDIDATAS:
        if c in df and df[c].notna().mean() >= MIN_COBERTURA and df[c].nunique() >= 2:
            cats.append(c)
    return NUMERICAS + cats, cats


def preprocesador(cats):
    num = Pipeline([("imp", SimpleImputer(strategy="median")), ("esc", StandardScaler())])
    cat = Pipeline([
        ("imp", SimpleImputer(strategy="constant", fill_value="desconocido")),
        ("oh", OneHotEncoder(handle_unknown="infrequent_if_exist", min_frequency=3, sparse_output=False)),
    ])
    return ColumnTransformer([("num", num, NUMERICAS), ("cat", cat, cats)])


def con_log(modelo):
    """Predice log(1+precio): los precios son muy asimétricos y así el error es más estable."""
    return TransformedTargetRegressor(regressor=modelo, func=np.log1p, inverse_func=np.expm1)


def crear_modelos(cats, semilla):
    return {
        "Regresión lineal (Ridge)": Pipeline([("pre", preprocesador(cats)), ("m", con_log(Ridge(alpha=1.0)))]),
        "Random Forest": Pipeline([("pre", preprocesador(cats)), ("m", con_log(RandomForestRegressor(
            n_estimators=300, min_samples_leaf=2, random_state=semilla, n_jobs=-1)))]),
        "Gradient Boosting": Pipeline([("pre", preprocesador(cats)), ("m", con_log(GradientBoostingRegressor(
            n_estimators=300, learning_rate=0.05, max_depth=3, random_state=semilla)))]),
    }


def linea_base(train, test):
    """Mediana de precio por marca (si la marca no se vio en entrenamiento, mediana global)."""
    med = train.groupby("marca")[OBJETIVO].median()
    glob = train[OBJETIVO].median()
    return test["marca"].map(med).fillna(glob).to_numpy()


def metricas(y, pred):
    mae = mean_absolute_error(y, pred)
    return {"MAE": round(float(mae), 2),
            "RMSE": round(float(np.sqrt(mean_squared_error(y, pred))), 2),
            "R2": round(float(r2_score(y, pred)), 4),
            "MAE_pct_mediana": round(float(mae / np.median(y) * 100), 1)}


def cv_repetida(df, features, cats, semilla, pliegues=5, repeticiones=3):
    """Validación cruzada repetida (5 pliegues x 3 repeticiones) de la línea base y de los 3 modelos.
    Con pocos datos una sola partición es inestable; aquí se informa media y desviación de MAE y RMSE."""
    X, y = df[features], df[OBJETIVO]
    rkf = RepeatedKFold(n_splits=pliegues, n_repeats=repeticiones, random_state=semilla)
    acum = {}
    for tr, te in rkf.split(X):
        pred = linea_base(df.iloc[tr], df.iloc[te])
        acum.setdefault("Línea base (mediana por marca)", []).append(
            (mean_absolute_error(y.iloc[te], pred), float(np.sqrt(mean_squared_error(y.iloc[te], pred)))))
        for nombre, pipe in crear_modelos(cats, semilla).items():
            pipe.fit(X.iloc[tr], y.iloc[tr])
            p = pipe.predict(X.iloc[te])
            acum.setdefault(nombre, []).append(
                (mean_absolute_error(y.iloc[te], p), float(np.sqrt(mean_squared_error(y.iloc[te], p)))))
    out = {}
    for nombre, v in acum.items():
        a = np.array(v)
        out[nombre] = {"MAE_media": round(float(a[:, 0].mean()), 2), "MAE_desv": round(float(a[:, 0].std()), 2),
                       "RMSE_media": round(float(a[:, 1].mean()), 2), "RMSE_desv": round(float(a[:, 1].std()), 2),
                       "evaluaciones": int(len(a))}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", help="CSV del datamart (solo pruebas)")
    ap.add_argument("--semilla", type=int, default=42)
    ap.add_argument("--prueba", type=float, default=0.20)
    args = ap.parse_args()
    if args.csv:
        os.environ["DATAMART_CSV"] = args.csv

    df = leer_datamart().dropna(subset=[OBJETIVO, "anio", "marca"]).reset_index(drop=True)
    print(f"Registros del datamart: {len(df)}")
    if len(df) < MIN_REGISTROS:
        sys.exit(f"Muy pocos registros ({len(df)} < {MIN_REGISTROS}). Recolecta más datos antes de entrenar.")
    if len(df) < 1000:
        print("AVISO: hay menos de 1.000 registros válidos (mínimo exigido por la actividad). Las métricas NO son confiables.")

    features, cats = elegir_variables(df)
    print("Variables usadas:", features)
    X, y = df[features], df[OBJETIVO]
    X_tr, X_te, y_tr, y_te = train_test_split(X, y, test_size=args.prueba, random_state=args.semilla)
    print(f"Entrenamiento: {len(X_tr)} | Prueba: {len(X_te)} (semilla {args.semilla})")

    resultados, cv_mae = {}, {}
    resultados["Línea base (mediana por marca)"] = metricas(y_te, linea_base(df.loc[X_tr.index], df.loc[X_te.index]))

    modelos = crear_modelos(cats, args.semilla)
    kf = KFold(n_splits=5, shuffle=True, random_state=args.semilla)
    ajustados = {}
    for nombre, pipe in modelos.items():
        cv = -cross_val_score(pipe, X_tr, y_tr, cv=kf, scoring="neg_mean_absolute_error", n_jobs=1)
        cv_mae[nombre] = round(float(cv.mean()), 2)
        pipe.fit(X_tr, y_tr)
        resultados[nombre] = metricas(y_te, pipe.predict(X_te))
        resultados[nombre]["MAE_validacion_cruzada"] = cv_mae[nombre]
        ajustados[nombre] = pipe
        print(f"{nombre:28s} {resultados[nombre]}")
    print(f"{'Línea base':28s} {resultados['Línea base (mediana por marca)']}")

    print("\nValidación cruzada repetida (5x3):")
    cvr = cv_repetida(df, features, cats, args.semilla)
    for n, r in cvr.items():
        print(f"  {n:32s} MAE {r['MAE_media']} ± {r['MAE_desv']} | RMSE {r['RMSE_media']} ± {r['RMSE_desv']}")

    mejor = min(cv_mae, key=cv_mae.get)  # se elige con validación cruzada, no con el conjunto de prueba
    print(f"\nModelo elegido (menor MAE en validación cruzada): {mejor}")
    base_mae = resultados["Línea base (mediana por marca)"]["MAE"]
    mejora = round((1 - resultados[mejor]["MAE"] / base_mae) * 100, 1)
    print(f"Mejora del MAE respecto a la línea base: {mejora} %")

    # ---- Análisis de errores y variables importantes (sobre el conjunto de prueba) ----
    pred = ajustados[mejor].predict(X_te)
    err = pd.DataFrame({"real": y_te.to_numpy(), "predicho": pred}, index=X_te.index)
    err["error_abs"] = (err["real"] - err["predicho"]).abs()
    err = err.join(df.loc[X_te.index, ["marca", "modelo", "anio", "kilometraje"]])
    tramos = pd.qcut(err["real"], 4, duplicates="drop")
    por_tramo = err.groupby(tramos, observed=True)["error_abs"].agg(["count", "mean"]).round(0)
    por_tramo.index = [f"{int(i.left)}-{int(i.right)} USD" for i in por_tramo.index]
    err_marca = err.groupby("marca")["error_abs"].agg(["count", "mean"]).round(0)
    err_marca = err_marca[err_marca["count"] >= 5].sort_values("mean", ascending=False).head(5)

    Path("reports").mkdir(exist_ok=True)
    Path("models").mkdir(exist_ok=True)
    err.sort_values("error_abs", ascending=False).head(15).to_csv("reports/mayores_errores.csv", index=False)

    lim = max(err["real"].max(), err["predicho"].max()) * 1.05
    fig, ax = plt.subplots(figsize=(6, 5.2))
    ax.scatter(err["real"], err["predicho"], s=14, alpha=0.6)
    ax.plot([0, lim], [0, lim], "r--", lw=1, label="predicción perfecta")
    ax.set_xlabel("Precio real publicado (USD)")
    ax.set_ylabel("Precio predicho (USD)")
    ax.set_title(f"Real vs. predicho — {mejor}")
    ax.legend()
    fig.tight_layout()
    fig.savefig("reports/real_vs_predicho.png", dpi=150)
    plt.close(fig)

    imp = permutation_importance(ajustados[mejor], X_te, y_te, n_repeats=10, random_state=args.semilla,
                                 scoring="neg_mean_absolute_error")
    imp_df = pd.DataFrame({"variable": features, "aumento_MAE_USD": imp.importances_mean}).sort_values(
        "aumento_MAE_USD", ascending=False)
    fig, ax = plt.subplots(figsize=(6, 3.6))
    ax.barh(imp_df["variable"][::-1], imp_df["aumento_MAE_USD"][::-1])
    ax.set_xlabel("Aumento del MAE al desordenar la variable (USD)")
    ax.set_title("Importancia de variables (permutación)")
    fig.tight_layout()
    fig.savefig("reports/importancia_variables.png", dpi=150)
    plt.close(fig)

    # ---- Modelo final: se reentrena con TODOS los datos para la aplicación ----
    final = crear_modelos(cats, args.semilla)[mejor]
    final.fit(X, y)
    opciones = {m: sorted(g["modelo"].dropna().unique().tolist()) for m, g in df.groupby("marca")}
    paquete = {
        "pipeline": final, "features": features, "categoricas": cats, "numericas": NUMERICAS,
        "nombre_modelo": mejor, "metricas_prueba": resultados[mejor],
        "entrenado_en": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "n_registros": int(len(df)), "semilla": args.semilla,
        "opciones": opciones,
        "ciudades": sorted(df["ciudad"].dropna().unique().tolist()) if "ciudad" in cats else [],
        "rangos": {"anio": [int(df["anio"].min()), int(df["anio"].max())],
                   "kilometraje_max": int(df["kilometraje"].max()) if df["kilometraje"].notna().any() else None,
                   "precio": [float(df[OBJETIVO].min()), float(df[OBJETIVO].max())]},
    }
    joblib.dump(paquete, "models/modelo_precio.joblib")

    resumen = {"registros": int(len(df)), "entrenamiento": int(len(X_tr)), "prueba": int(len(X_te)),
               "variables": features, "resultados_prueba": resultados, "mae_validacion_cruzada": cv_mae,
               "modelo_elegido": mejor, "mejora_mae_vs_base_pct": mejora, "validacion_cruzada_repetida": cvr,
               "error_por_tramo_de_precio": {k: {"anuncios": int(v["count"]), "mae_usd": float(v["mean"])}
                                             for k, v in por_tramo.iterrows()},
               "marcas_con_mayor_error": {k: {"anuncios": int(v["count"]), "mae_usd": float(v["mean"])}
                                          for k, v in err_marca.iterrows()},
               "importancia_variables": imp_df.round(2).to_dict("records"),
               "entrenado_en": paquete["entrenado_en"]}
    Path("models/metricas.json").write_text(json.dumps(resumen, ensure_ascii=False, indent=2), encoding="utf-8")
    Path("reports/metricas.json").write_text(json.dumps(resumen, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\nGuardado: models/modelo_precio.joblib, models/metricas.json, reports/*.png, reports/mayores_errores.csv")


if __name__ == "__main__":
    main()
