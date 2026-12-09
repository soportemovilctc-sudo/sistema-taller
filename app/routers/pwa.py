"""App instalable en el celular (PWA).

Con esto el sistema se puede «instalar» desde Chrome (Android) o Safari
(iPhone): queda un ícono en la pantalla de inicio y abre a pantalla
completa, sin la barra del navegador. Cada taller sale con su propio nombre
y su logo (los de Configuración), así CTC y Roacell son dos apps distintas.

No se guardan datos en el teléfono: la app siempre trabaja en vivo contra el
servidor. Solo se guarda la pantalla «Sin conexión» para cuando no hay
internet.
"""
import hashlib
from io import BytesIO

from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse, JSONResponse, Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Configuracion

router = APIRouter(tags=["app"])

COLOR_FONDO = "#0b1220"
TAMANOS = (180, 192, 512)
_cache_iconos: dict = {}


def _config(db: Session):
    cfg = db.get(Configuracion, 1)
    nombre = (cfg.nombre_taller if cfg and cfg.nombre_taller else "Mi Taller").strip()
    return cfg, nombre


def nombre_corto(nombre: str) -> str:
    """Nombre que sale debajo del ícono (los teléfonos cortan los largos)."""
    if len(nombre) <= 12:
        return nombre
    return nombre.split()[0][:12]


@router.get("/manifest.webmanifest", include_in_schema=False)
def manifest(db: Session = Depends(get_db)):
    cfg, nombre = _config(db)
    version = hashlib.md5(cfg.logo_data).hexdigest()[:8] if cfg and cfg.logo_data else "0"
    iconos = [
        {"src": f"/app-icono/{t}.png?v={version}", "sizes": f"{t}x{t}", "type": "image/png", "purpose": "any"}
        for t in (192, 512)
    ] + [
        {"src": f"/app-icono/{t}.png?maskable=1&v={version}", "sizes": f"{t}x{t}", "type": "image/png", "purpose": "maskable"}
        for t in (192, 512)
    ]
    datos = {
        "id": "/",
        "name": nombre,
        "short_name": nombre_corto(nombre),
        "description": f"Sistema de taller de {nombre}",
        "lang": "es",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "orientation": "any",
        "background_color": COLOR_FONDO,
        "theme_color": COLOR_FONDO,
        "icons": iconos,
    }
    return JSONResponse(datos, media_type="application/manifest+json",
                        headers={"Cache-Control": "no-cache"})


def _recortar_bordes(img):
    """Quita el espacio en blanco o transparente que rodea al logo, para que
    el ícono no quede pequeño en medio de mucho blanco."""
    from PIL import Image
    fondo = Image.new("RGBA", img.size, (255, 255, 255, 255))
    plano = Image.alpha_composite(fondo, img).convert("L")
    tinta = plano.point(lambda v: 255 if v < 235 else 0)
    caja = tinta.getbbox()
    if not caja:
        return img
    x0, y0, x1, y1 = caja
    pad = int(max(x1 - x0, y1 - y0) * 0.04)
    return img.crop((max(0, x0 - pad), max(0, y0 - pad), min(img.width, x1 + pad), min(img.height, y1 + pad)))


def _dibujar_icono(tam: int, maskable: bool, logo: bytes | None, nombre: str) -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    if logo:
        fondo = (255, 255, 255, 255)
        lienzo = Image.new("RGBA", (tam, tam), fondo)
        try:
            img = Image.open(BytesIO(logo)).convert("RGBA")
            img = _recortar_bordes(img)
            # Zona segura: el teléfono puede recortar el ícono en círculo.
            margen = 0.15 if maskable else 0.07
            lado = int(tam * (1 - 2 * margen))
            img.thumbnail((lado, lado), Image.LANCZOS)
            x = (tam - img.width) // 2
            y = (tam - img.height) // 2
            lienzo.alpha_composite(img, (x, y))
        except Exception:
            logo = None
    if not logo:
        lienzo = Image.new("RGBA", (tam, tam), COLOR_FONDO)
        dib = ImageDraw.Draw(lienzo)
        letra = (nombre[:1] or "T").upper()
        try:
            fuente = ImageFont.truetype("DejaVuSans-Bold.ttf", int(tam * 0.5))
        except Exception:
            fuente = ImageFont.load_default()
        caja = dib.textbbox((0, 0), letra, font=fuente)
        w, h = caja[2] - caja[0], caja[3] - caja[1]
        dib.text(((tam - w) / 2 - caja[0], (tam - h) / 2 - caja[1]), letra, font=fuente, fill="#ffffff")
    salida = BytesIO()
    lienzo.convert("RGB").save(salida, "PNG", optimize=True)
    return salida.getvalue()


@router.get("/app-icono/{tam}.png", include_in_schema=False)
def app_icono(tam: int, maskable: int = 0, db: Session = Depends(get_db)):
    if tam not in TAMANOS:
        return Response(status_code=404)
    cfg, nombre = _config(db)
    logo = cfg.logo_data if cfg and cfg.logo_data else None
    clave = (tam, bool(maskable), hashlib.md5(logo).hexdigest() if logo else nombre)
    png = _cache_iconos.get(clave)
    if png is None:
        png = _dibujar_icono(tam, bool(maskable), logo, nombre)
        _cache_iconos[clave] = png
    return Response(png, media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})


SW_JS = r"""// Service worker del sistema de taller (app instalable).
// Solo guarda la pantalla «Sin conexión»; todo lo demás va siempre en vivo.
const CACHE = "taller-app-v1";
const OFFLINE = "/sin-conexion";

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.add(OFFLINE)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys()
      .then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET" || req.mode !== "navigate") return;
  e.respondWith(fetch(req).catch(() => caches.match(OFFLINE)));
});
"""


@router.get("/sw.js", include_in_schema=False)
def service_worker():
    return Response(SW_JS, media_type="application/javascript",
                    headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})


@router.get("/sin-conexion", include_in_schema=False, response_class=HTMLResponse)
def sin_conexion(db: Session = Depends(get_db)):
    _, nombre = _config(db)
    from html import escape
    n = escape(nombre)
    return HTMLResponse(f"""<!DOCTYPE html>
<html lang="es"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="theme-color" content="{COLOR_FONDO}">
<title>Sin conexión - {n}</title>
<style>
  body {{ margin:0; min-height:100vh; display:flex; align-items:center; justify-content:center;
         background:{COLOR_FONDO}; color:#e6ecf5; font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif; }}
  .caja {{ text-align:center; padding:32px 24px; max-width:340px; }}
  .ic {{ width:64px; height:64px; margin:0 auto 18px; border-radius:50%; background:rgba(255,255,255,.08);
         display:flex; align-items:center; justify-content:center; }}
  .ic svg {{ width:32px; height:32px; stroke:#9fb3d1; fill:none; stroke-width:2; stroke-linecap:round; stroke-linejoin:round; }}
  h1 {{ font-size:20px; margin:0 0 8px; }}
  p {{ color:#9fb3d1; font-size:15px; line-height:1.5; margin:0 0 22px; }}
  button {{ background:#3b82f6; color:#fff; border:0; border-radius:10px; padding:12px 22px; font-size:15px; font-weight:600; }}
  small {{ display:block; margin-top:26px; color:#5f7392; }}
</style></head>
<body><div class="caja">
  <div class="ic"><svg viewBox="0 0 24 24"><path d="M2 8.8a15 15 0 0 1 4.2-2.6M9.5 5.2A15 15 0 0 1 22 8.8M5 12.5a10 10 0 0 1 3.5-2M12.5 10.1A10 10 0 0 1 19 12.5M8.5 16a5 5 0 0 1 7 0M12 20h.01M3 3l18 18"/></svg></div>
  <h1>Sin conexión a internet</h1>
  <p>Revisa el wifi o los datos del celular y vuelve a intentar. Tus datos están seguros en el sistema.</p>
  <button onclick="location.reload()">Reintentar</button>
  <small>{n}</small>
</div></body></html>""")
