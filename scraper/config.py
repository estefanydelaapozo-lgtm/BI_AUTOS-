import os
import re
from dotenv import load_dotenv

load_dotenv()

DB = dict(
    host=os.getenv("DB_HOST", "localhost"),
    port=int(os.getenv("DB_PORT", "5455")),
    dbname=os.getenv("DB_NAME", "autos_db"),
    user=os.getenv("DB_USER", "autos"),
    password=os.getenv("DB_PASSWORD", "autos_pass"),
)

FUENTE = "ecuador.patiotuerca.com"
BASE_URL = "https://ecuador.patiotuerca.com"
# El sitio permite buscar por texto: /usados/-/autos?ots=<marca>
LISTADO_URL = BASE_URL + "/usados/-/autos?ots={marca}"

MARCAS = [
    "chevrolet", "kia", "hyundai", "toyota", "nissan", "renault", "suzuki",
    "mazda", "ford", "volkswagen", "honda", "mitsubishi", "great wall",
    "jac", "chery", "peugeot", "citroen", "fiat", "bmw", "mercedes-benz",
    "jeep", "subaru", "dodge", "audi", "volvo", "isuzu", "daihatsu",
]

# Enlace a un anuncio individual: /vehicle/<texto>/<código de 6 a 8 dígitos> (confirmado con scraper/inspect_site.py).
DETALLE_REGEX = os.getenv("DETALLE_REGEX", r"/vehicle/(?:[^?#]*/)?(\d{6,8})/?$")
DETALLE_RE = re.compile(DETALLE_REGEX)

# Textos de botones/enlaces que cargan más resultados
BOTONES_MAS = [r"ver m[aá]s", r"cargar m[aá]s", r"mostrar m[aá]s", r"siguiente"]

PAUSA_MIN = float(os.getenv("PAUSA_MIN", "1.5"))
PAUSA_MAX = float(os.getenv("PAUSA_MAX", "3.0"))
USER_AGENT = "Mozilla/5.0 (compatible; UPSE-BI-academico/1.0; proyecto universitario)"

# ---- Fuente alternativa: API oficial de Mercado Libre Ecuador (ver scraper/worker_ml.py) ----
ML_API = "https://api.mercadolibre.com"
ML_SITE = os.getenv("ML_SITE", "MEC")                     # MEC = Ecuador
ML_CATEGORIA = os.getenv("ML_CATEGORIA", "MEC1743")       # VERIFICAR el id de "Carros" con /sites/MEC/categories
ML_CONDICION_USADO = os.getenv("ML_CONDICION_USADO", "2230581")  # filtro ITEM_CONDITION = usado (verificar)
ML_FUENTE = "mercadolibre.com.ec (API)"
ML_MAX_OFFSET = int(os.getenv("ML_MAX_OFFSET", "1000"))   # la API limita el desplazamiento por consulta
ML_CLIENT_ID = os.getenv("ML_CLIENT_ID")
ML_CLIENT_SECRET = os.getenv("ML_CLIENT_SECRET")
