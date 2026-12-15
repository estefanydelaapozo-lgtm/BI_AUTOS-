
import os
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

from sklearn.model_selection import train_test_split
from sklearn.dummy import DummyRegressor
from sklearn.linear_model import LinearRegression
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import OneHotEncoder
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline

print("\n====================================")
print(" VALIDACION DE MODELOS DE VEHICULOS")
print("====================================\n")

# 1. Solicitar archivo CSV
archivo = input("Nombre o ruta del archivo CSV: ").strip().strip('"')

if not os.path.exists(archivo):
    print("ERROR: No se encontro el archivo.")
    raise SystemExit

# Leer archivo
df = pd.read_csv(archivo, sep=None, engine="python")

print("\nColumnas encontradas:")
for columna in df.columns:
    print("-", columna)

# 2. Seleccionar columna del precio
objetivo = input(
    "\nEscribe el nombre exacto de la columna del precio: "
).strip()

if objetivo not in df.columns:
    print("ERROR: La columna indicada no existe.")
    raise SystemExit

# Limpiar precio
if df[objetivo].dtype == "object":
    df[objetivo] = (
        df[objetivo].astype(str)
        .str.replace(r"[$,]", "", regex=True)
        .str.strip()
    )

df[objetivo] = pd.to_numeric(df[objetivo], errors="coerce")
df = df.dropna(subset=[objetivo])
df = df[df[objetivo] > 0]

# 3. Separar variables
X = df.drop(columns=[objetivo])
y = df[objetivo]

# Excluir columnas que no aportan información predictiva
columnas_excluir = [
    c for c in X.columns
    if c.lower() in ["id", "url", "enlace", "link"]
]
X = X.drop(columns=columnas_excluir)

# Eliminar columnas completamente vacías
X = X.dropna(axis=1, how="all")

numericas = X.select_dtypes(include=np.number).columns
categoricas = X.select_dtypes(exclude=np.number).columns

if len(X.columns) == 0:
    print("ERROR: No hay variables para entrenar.")
    raise SystemExit

if len(df) < 10:
    print("ERROR: Se necesitan mas registros para dividir los datos.")
    raise SystemExit

print("\nRegistros disponibles:", len(df))
print("Variables utilizadas:", len(X.columns))

# 4. Preprocesamiento
preprocesamiento = ColumnTransformer([
    (
        "numericas",
        SimpleImputer(strategy="median"),
        numericas
    ),
    (
        "categoricas",
        Pipeline([
            ("imputar", SimpleImputer(strategy="most_frequent")),
            ("codificar", OneHotEncoder(handle_unknown="ignore"))
        ]),
        categoricas
    )
])

# 5. Dividir datos
X_train, X_test, y_train, y_test = train_test_split(
    X, y,
    test_size=0.20,
    random_state=42
)

# 6. Crear modelos
modelos = {
    "Linea base": DummyRegressor(strategy="median"),

    "Regresion lineal": Pipeline([
        ("preparar", preprocesamiento),
        ("modelo", LinearRegression())
    ]),

    "Random Forest": Pipeline([
        ("preparar", preprocesamiento),
        ("modelo", RandomForestRegressor(
            n_estimators=100,
            random_state=42,
            n_jobs=-1
        ))
    ])
}

# 7. Entrenar y evaluar
resultados = {}
predicciones = {}

for nombre, modelo in modelos.items():

    print("\nEntrenando:", nombre)

    modelo.fit(X_train, y_train)
    pred = modelo.predict(X_test)

    predicciones[nombre] = pred

    resultados[nombre] = {
        "MAE (USD)": mean_absolute_error(y_test, pred),
        "RMSE (USD)": np.sqrt(
            mean_squared_error(y_test, pred)
        ),
        "R2": r2_score(y_test, pred)
    }

# 8. Mostrar tabla
tabla = pd.DataFrame(resultados).T

print("\n====================================")
print(" RESULTADOS DE LOS MODELOS")
print("====================================")
print(tabla.round(2))

tabla.to_csv("resultados_modelos.csv")

# 9. Grafico precio real vs predicho
pred_rf = predicciones["Random Forest"]

plt.figure(figsize=(8, 6))
plt.scatter(y_test, pred_rf, alpha=0.6)

limite_min = min(y_test.min(), pred_rf.min())
limite_max = max(y_test.max(), pred_rf.max())

plt.plot(
    [limite_min, limite_max],
    [limite_min, limite_max],
    "r--"
)

plt.xlabel("Precio real (USD)")
plt.ylabel("Precio predicho (USD)")
plt.title("Precio real vs precio predicho - Random Forest")
plt.grid()
plt.tight_layout()
plt.savefig("grafico_precios.png")
plt.close()

# 10. Analisis de errores
errores = pd.DataFrame({
    "Precio real": y_test.values,
    "Precio predicho": pred_rf,
    "Error absoluto": np.abs(y_test.values - pred_rf)
})

errores = errores.sort_values(
    by="Error absoluto",
    ascending=False
)

errores.to_csv("analisis_errores.csv", index=False)

# 11. Importancia de variables
modelo_rf = modelos["Random Forest"]

nombres = (
    modelo_rf.named_steps["preparar"]
    .get_feature_names_out()
)

valores = (
    modelo_rf.named_steps["modelo"]
    .feature_importances_
)

importancia = pd.DataFrame({
    "Variable": nombres,
    "Importancia": valores
}).sort_values(
    by="Importancia",
    ascending=False
)

print("\n====================================")
print(" TOP 10 VARIABLES MAS IMPORTANTES")
print("====================================")
print(importancia.head(10).to_string(index=False))

importancia.to_csv("importancia_variables.csv", index=False)

# Grafico de importancia
importancia.head(10).sort_values(
    "Importancia"
).plot(
    x="Variable",
    y="Importancia",
    kind="barh",
    legend=False,
    figsize=(9, 5)
)

plt.title("Importancia de las variables - Random Forest")
plt.xlabel("Importancia")
plt.tight_layout()
plt.savefig("importancia_variables.png")
plt.close()

print("\n====================================")
print(" PROCESO FINALIZADO")
print("====================================")
print("Archivos generados:")
print("- resultados_modelos.csv")
print("- grafico_precios.png")
print("- analisis_errores.csv")
print("- importancia_variables.csv")
print("- importancia_variables.png")
