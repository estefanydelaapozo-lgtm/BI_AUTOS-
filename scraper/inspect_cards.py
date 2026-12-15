import re
from pathlib import Path

html = Path("data/debug/pagina.html").read_text(encoding="utf-8")

print("Enlaces /vehicle/ en el HTML:", len(re.findall(r'href="/vehicle/', html)))
for m in list(re.finditer(r'href="(/vehicle/[^"]+)"', html))[:3]:
    ini, fin = max(0, m.start() - 600), m.end() + 900
    texto = re.sub(r"<[^>]+>", " ", html[ini:fin])
    texto = re.sub(r"\s+", " ", texto).strip()
    print("\n---", m.group(1))
    print(texto[:700])

for clave in ["price", "precio", "mileage", "kilometraje", "year"]:
    print(f"'{clave}' aparece {len(re.findall(clave, html, re.I))} veces")
