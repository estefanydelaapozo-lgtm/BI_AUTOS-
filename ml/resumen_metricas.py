"""Imprime las filas de la tabla de la sección 8 del informe a partir de models/metricas.json.
Uso: python ml/resumen_metricas.py   (después de python ml/train.py)"""
import json
from pathlib import Path

m = json.loads((Path(__file__).resolve().parents[1] / "models" / "metricas.json").read_text(encoding="utf-8"))
print(f"Registros: {m['registros']} | entrenamiento {m['entrenamiento']} | prueba {m['prueba']}")
print(f"Modelo elegido (validación cruzada): {m['modelo_elegido']} | mejora del MAE vs. línea base: {m['mejora_mae_vs_base_pct']} %\n")
print(f"{'Modelo':34s}{'MAE':>10s}{'RMSE':>10s}{'R2':>8s}")
for nombre, r in m["resultados_prueba"].items():
    print(f"{nombre:34s}{r['MAE']:>10}{r['RMSE']:>10}{r['R2']:>8}")
print("\nMAE como % de la mediana del precio (modelo elegido):", m["resultados_prueba"][m["modelo_elegido"]]["MAE_pct_mediana"], "%")
print("Error por tramo de precio:", json.dumps(m["error_por_tramo_de_precio"], ensure_ascii=False))
print("Variables más importantes:", [(d["variable"], d["aumento_MAE_USD"]) for d in m["importancia_variables"][:3]])

print("\nValidación cruzada repetida 5x3 (media ± desviación):")
for n, v in m.get("validacion_cruzada_repetida", {}).items():
    print(f"  {n:34s} MAE {v['MAE_media']} ± {v['MAE_desv']} | RMSE {v['RMSE_media']} ± {v['RMSE_desv']}")
