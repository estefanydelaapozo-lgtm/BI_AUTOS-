from pathlib import Path
p = Path("scraper/worker.py")
s = p.read_text(encoding="utf-8")
if "class BloqueoError" in s:
    print("Ya estaba aplicado"); raise SystemExit

s = s.replace('''def pausa():''', '''class BloqueoError(Exception):
    """El sitio muestra una verificación de seguridad que no se resuelve sola."""


def hay_verificacion(page):
    try:
        t = (page.title() or "").lower()
        cuerpo = page.inner_text("body")[:600].lower()
    except Exception:
        return False
    return ("un momento" in t or "just a moment" in t
            or "verificación de seguridad" in cuerpo or "verifying you are human" in cuerpo)


def esperar_sin_verificacion(page, segundos=25):
    """Espera (sin eludir nada) a que la página termine de cargar. Si la verificación sigue, lanza BloqueoError."""
    for _ in range(segundos):
        if not hay_verificacion(page):
            return
        page.wait_for_timeout(1000)
    raise BloqueoError("verificación de seguridad del sitio sin resolver")


def pausa():''', 1)

s = s.replace('''    return {
        "titulo": page.title(),''', '''    esperar_sin_verificacion(page)
    return {
        "titulo": page.title(),''', 1)

s = s.replace('''                    except Exception as e:
                        errores += 1
                        print(f"  error en {url}: {e}")''', '''                    except BloqueoError as e:
                        errores += 1
                        print(f"  BLOQUEO en {url}: {e}. Se detiene la ejecución (no se intenta eludir).")
                        raise
                    except Exception as e:
                        errores += 1
                        print(f"  error en {url}: {e}")''', 1)

s = s.replace('''    except KeyboardInterrupt:
        estado = "interrumpido"''', '''    except KeyboardInterrupt:
        estado = "interrumpido"
    except BloqueoError:
        estado = "bloqueado"''', 1)
p.write_text(s, encoding="utf-8")
print("Parche aplicado")
