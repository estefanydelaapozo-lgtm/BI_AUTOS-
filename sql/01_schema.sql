-- Datamart de autos usados (Ecuador; fuente: API de Mercado Libre)
CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS dwh;

-- Control de cada ejecución del worker (trazabilidad)
CREATE TABLE IF NOT EXISTS raw.scrape_run (
    run_id        SERIAL PRIMARY KEY,
    iniciado_en   TIMESTAMPTZ NOT NULL DEFAULT now(),
    finalizado_en TIMESTAMPTZ,
    fuente        TEXT NOT NULL,
    leidos        INT DEFAULT 0,
    nuevos        INT DEFAULT 0,
    actualizados  INT DEFAULT 0,
    errores       INT DEFAULT 0,
    estado        TEXT DEFAULT 'en_curso'
);

-- Datos originales: UNA fila por anuncio (clave = código del anuncio en la fuente).
-- Si el anuncio se vuelve a capturar, se actualiza ultima_captura y n_capturas, no se duplica.
CREATE TABLE IF NOT EXISTS raw.anuncio (
    anuncio_id      TEXT PRIMARY KEY,
    fuente          TEXT NOT NULL,
    url             TEXT NOT NULL,
    datos           JSONB NOT NULL,          -- lo capturado tal cual (título, texto, ficha, JSON-LD)
    primera_captura TIMESTAMPTZ NOT NULL DEFAULT now(),
    ultima_captura  TIMESTAMPTZ NOT NULL DEFAULT now(),
    n_capturas      INT NOT NULL DEFAULT 1,
    run_id_primero  INT REFERENCES raw.scrape_run(run_id),
    run_id_ultimo   INT REFERENCES raw.scrape_run(run_id)
);

-- Datamart: datos limpios y validados, listos para dashboard y modelo
CREATE TABLE IF NOT EXISTS dwh.fact_anuncio (
    anuncio_id      TEXT PRIMARY KEY REFERENCES raw.anuncio(anuncio_id),
    marca           TEXT NOT NULL,
    modelo          TEXT,
    anio            INT  NOT NULL,
    kilometraje     INT,
    precio_usd      NUMERIC(10,2) NOT NULL,
    transmision     TEXT,
    combustible     TEXT,
    carroceria      TEXT,
    ciudad          TEXT,
    provincia       TEXT,
    url             TEXT,
    fuente          TEXT,
    primera_captura TIMESTAMPTZ,
    ultima_captura  TIMESTAMPTZ,
    procesado_en    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Registros descartados y motivo (para el informe de calidad)
CREATE TABLE IF NOT EXISTS dwh.rechazado (
    anuncio_id   TEXT PRIMARY KEY,
    motivo       TEXT NOT NULL,
    procesado_en TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Vistas para el dashboard
CREATE OR REPLACE VIEW dwh.v_resumen AS
SELECT count(*)                AS total_validos,
       max(ultima_captura)     AS ultima_actualizacion,
       min(primera_captura)    AS primera_captura,
       round(avg(precio_usd),2) AS precio_promedio,
       round((percentile_cont(0.5) WITHIN GROUP (ORDER BY precio_usd))::numeric,2) AS precio_mediana
FROM dwh.fact_anuncio;

CREATE OR REPLACE VIEW dwh.v_precio_por_marca AS
SELECT marca, count(*) AS anuncios,
       round(avg(precio_usd),2) AS precio_promedio,
       round(avg(kilometraje),0) AS km_promedio
FROM dwh.fact_anuncio GROUP BY marca ORDER BY anuncios DESC;

CREATE OR REPLACE VIEW dwh.v_precio_por_anio AS
SELECT anio, count(*) AS anuncios, round(avg(precio_usd),2) AS precio_promedio
FROM dwh.fact_anuncio GROUP BY anio ORDER BY anio;

CREATE OR REPLACE VIEW dwh.v_anuncios_por_dia AS
SELECT date(primera_captura) AS dia, count(*) AS anuncios_nuevos
FROM dwh.fact_anuncio GROUP BY 1 ORDER BY 1;
