import re
from pathlib import Path

html = Path("data/debug/pagina.html").read_text(encoding="utf-8")
# El JSON embebido suele venir con comillas escapadas: \"price\"
limpio = html.replace('\\"', '"').replace("\\\\", "\\")

for clave in ["mileage", "price"]:
    print("=" * 20, clave)
    for m in list(re.finditer(f'"{clave}"', limpio))[:2]:
        ini, fin = max(0, m.start() - 350), m.end() + 450
        print(limpio[ini:fin].replace("\n", " "))
        print("-" * 10)
