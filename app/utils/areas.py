"""Áreas del taller: Celulares y Cómputo dentro del mismo sistema.

Cada orden, venta, factura, caja, movimiento, producto, compra, etc. lleva
una columna `area`. Lo que ve cada quien se filtra solo, en un solo lugar
(aquí), sin tener que tocar cada pantalla ni cada reporte:

- Un usuario de Cómputo (p. ej. ctc_computo) solo ve lo de Cómputo; uno de
  Celulares, solo lo de Celulares.
- El administrador elige arriba qué ver: Celulares, Cómputo o Todo.

Lo que se comparte entre las dos áreas: clientes, bancos, proveedores,
servicios del catálogo, marcas y modelos, usuarios, configuración y la
numeración de facturas de la SAR (un solo CAI/correlativo).

Cómo funciona por dentro:
- `area_actual()` es el área del pedido (request) en curso, la pone
  `AreaMiddleware`. None = sin filtro (el administrador viendo «Todo», o
  procesos internos como migraciones).
- Un evento `do_orm_execute` agrega `Modelo.area == área` a cada SELECT
  del ORM de los modelos que tienen área (incluye relaciones y db.get).
- Un evento `before_flush` le pone el área a cada registro nuevo: la de su
  «padre» (el abono toma la de su orden, el detalle la de su venta...) o,
  si no tiene padre, la del usuario.
- `sin_filtro_area()` apaga el filtro un momento: para los números
  correlativos (OS-, VTA-, COT-...) que son únicos en todo el sistema.
"""
from contextlib import contextmanager
from contextvars import ContextVar

from sqlalchemy import event, or_
from sqlalchemy.orm import Session, with_loader_criteria

AREA_CELULARES = "celulares"
AREA_COMPUTO = "computo"
AREAS = (AREA_CELULARES, AREA_COMPUTO)
NOMBRES_AREA = {AREA_CELULARES: "Celulares", AREA_COMPUTO: "Cómputo"}
VISTA_TODO = "todo"
# Tipos de equipo que el administrador registra directo en Cómputo.
TIPOS_COMPUTO = ("Laptop", "PC", "Todo en uno", "Monitor", "Impresora")
# Marcas del catálogo que son solo de computadoras/impresoras: sus modelos
# salen en Cómputo y no en Celulares.
MARCAS_SOLO_COMPUTO = ("HP", "DELL", "LENOVO", "TOSHIBA", "ACER", "APPLE MAC", "CANON", "EPSON", "MSI", "ASUS", "MICROSOFT")

_area: ContextVar = ContextVar("area_actual", default=None)


def area_actual():
    """Área del pedido en curso ('celulares' | 'computo') o None (todo)."""
    return _area.get()


def area_para_crear() -> str:
    """Área que reciben los registros nuevos sin «padre»: la que se está
    viendo, o Celulares si se está viendo «Todo»."""
    return _area.get() or AREA_CELULARES


def fijar_area(area):
    return _area.set(area if area in AREAS else None)


def restaurar_area(token) -> None:
    _area.reset(token)


@contextmanager
def sin_filtro_area():
    token = _area.set(None)
    try:
        yield
    finally:
        _area.reset(token)


@contextmanager
def con_area(area):
    token = _area.set(area if area in AREAS else None)
    try:
        yield
    finally:
        _area.reset(token)


def sin_filtro(funcion):
    """Decorador: la función corre sin filtro de área (correlativos)."""
    def envuelta(*args, **kwargs):
        with sin_filtro_area():
            return funcion(*args, **kwargs)
    envuelta.__name__ = funcion.__name__
    envuelta.__doc__ = funcion.__doc__
    return envuelta


def area_de_sesion(usuario: dict | None, vista: str | None):
    """Área a usar para un usuario de la sesión. Admin: la vista que eligió
    (por defecto «Todo»). Los demás: su área (Celulares si no tiene)."""
    if not usuario:
        return None
    if usuario.get("rol") == "admin":
        return vista if vista in AREAS else None
    area = usuario.get("area")
    return area if area in AREAS else AREA_CELULARES


def nombre_area(area) -> str:
    return NOMBRES_AREA.get(area, "Todo")


# ---------------------------------------------------------------------------
# Modelos con área y cómo heredan el área de su «padre»
# ---------------------------------------------------------------------------
def _modelos():
    from app import models as m
    return [
        m.OrdenServicio, m.OrdenRepuesto, m.OrdenServicioExtra, m.Pago, m.Producto,
        m.MovimientoInventario, m.Venta, m.DetalleVenta, m.MovimientoFinanciero, m.Factura,
        m.TurnoCaja, m.Cotizacion, m.SolicitudCompra, m.RecepcionCompra, m.AjusteInventario,
        m.CuentaPorCobrar, m.CxCPago, m.Tecnico, m.ServicioRapido,
    ]


_MODELOS_CACHE = []


def modelos_con_area():
    if not _MODELOS_CACHE:
        _MODELOS_CACHE.extend(_modelos())
    return _MODELOS_CACHE


def _area_del_padre(session, obj):
    """El área que hereda un registro nuevo de su registro «padre»."""
    from app import models as m
    padres = []
    if isinstance(obj, (m.Pago, m.OrdenRepuesto, m.OrdenServicioExtra)):
        padres = [("orden", m.OrdenServicio, "orden_id")]
    elif isinstance(obj, m.Venta):
        padres = [("orden", m.OrdenServicio, "orden_id")]
    elif isinstance(obj, m.DetalleVenta):
        padres = [("venta", m.Venta, "venta_id"), ("producto", m.Producto, "producto_id")]
    elif isinstance(obj, m.Factura):
        padres = [("orden", m.OrdenServicio, "orden_id"), ("venta", m.Venta, "venta_id")]
    elif isinstance(obj, m.MovimientoInventario):
        padres = [("producto", m.Producto, "producto_id")]
    elif isinstance(obj, m.CxCPago):
        padres = [("cxc", m.CuentaPorCobrar, "cxc_id")]
    elif isinstance(obj, m.RecepcionCompra):
        padres = [("solicitud", m.SolicitudCompra, "solicitud_id")]
    elif isinstance(obj, m.MovimientoFinanciero):
        padres = [("factura", m.Factura, "factura_id")]
    for rel, modelo, fk in padres:
        padre = getattr(obj, rel, None) if hasattr(type(obj), rel) else None
        if padre is None and getattr(obj, fk, None):
            with session.no_autoflush, sin_filtro_area():
                padre = session.get(modelo, getattr(obj, fk))
        if padre is not None and getattr(padre, "area", None) in AREAS:
            return padre.area
    return None


def area_de_registro(session, obj) -> str:
    """Área que le toca a un registro nuevo."""
    from app import models as m
    if getattr(obj, "area", None) in AREAS:
        return obj.area
    heredada = _area_del_padre(session, obj)
    if heredada:
        return heredada
    if isinstance(obj, m.OrdenServicio) and _area.get() is None and (obj.tipo_equipo or "") in TIPOS_COMPUTO:
        return AREA_COMPUTO
    return area_para_crear()


def _poner_area(session, flush_context, instances):
    modelos = tuple(modelos_con_area())
    # Primero los «padres» (órdenes, ventas, productos...) y luego el resto,
    # para que los hijos hereden un área ya puesta.
    nuevos = [o for o in session.new if isinstance(o, modelos)]
    nuevos.sort(key=lambda o: 0 if type(o).__name__ in ("OrdenServicio", "Producto", "SolicitudCompra", "CuentaPorCobrar") else
                (1 if type(o).__name__ in ("Venta",) else (2 if type(o).__name__ == "Factura" else 3)))
    for obj in nuevos:
        if getattr(obj, "area", None) not in AREAS:
            obj.area = area_de_registro(session, obj)
    _actualizar_cartera(session, nuevos)


def _actualizar_cartera(session, nuevos):
    """Clientes: uno nuevo queda en el área en que se registra; y si a un
    cliente de un área le hacen una orden, venta, cotización o cuenta por
    cobrar en la otra, pasa a estar en las dos («ambas»)."""
    from app import models as m
    for obj in session.new:
        if isinstance(obj, (m.Cliente, m.Servicio)) and getattr(obj, "area", None) not in AREAS + ("ambas",):
            obj.area = area_para_crear()
    # Un servicio del catálogo que se usa en una orden de la otra área pasa
    # a salir en las dos.
    for obj in nuevos:
        if isinstance(obj, m.OrdenServicioExtra) and getattr(obj, "servicio_id", None):
            with session.no_autoflush, sin_filtro_area():
                serv = obj.__dict__.get("servicio") or session.get(m.Servicio, obj.servicio_id)
            if serv is not None and getattr(serv, "area", None) not in (obj.area, "ambas", None):
                serv.area = "ambas"
    for obj in nuevos:
        if not isinstance(obj, (m.OrdenServicio, m.Venta, m.Cotizacion, m.CuentaPorCobrar)):
            continue
        with session.no_autoflush, sin_filtro_area():
            cliente = obj.__dict__.get("cliente")
            if cliente is None and getattr(obj, "cliente_id", None):
                cliente = session.get(m.Cliente, obj.cliente_id)
        if cliente is not None and getattr(cliente, "area", None) not in (obj.area, "ambas", None):
            cliente.area = "ambas"


def _filtrar_por_area(estado):
    area = _area.get()
    if area is None or not estado.is_select:
        return
    if estado.execution_options.get("todas_las_areas"):
        return
    from app.models import Cliente
    opciones = [
        with_loader_criteria(modelo, lambda cls: cls.area == area, include_aliases=True)
        for modelo in modelos_con_area()
    ]
    # Cartera de clientes: los del área y los que están en las dos.
    opciones.append(with_loader_criteria(Cliente, lambda cls: or_(cls.area == area, cls.area == "ambas"), include_aliases=True))
    estado.statement = estado.statement.options(*opciones)


def registrar_eventos_area() -> None:
    if not event.contains(Session, "before_flush", _poner_area):
        # insert=True: corre antes que los demás before_flush (p. ej. el que
        # liga cada cobro a la caja abierta de su área).
        event.listen(Session, "before_flush", _poner_area, insert=True)
    if not event.contains(Session, "do_orm_execute", _filtrar_por_area):
        event.listen(Session, "do_orm_execute", _filtrar_por_area)


class AreaMiddleware:
    """Pone el área del usuario de la sesión para todo el pedido. Va DENTRO
    de SessionMiddleware (se agrega antes que ella)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            return await self.app(scope, receive, send)
        sesion = scope.get("session") or {}
        _refrescar_usuario(sesion)
        token = fijar_area(area_de_sesion(sesion.get("usuario"), sesion.get("area_vista")))
        try:
            await self.app(scope, receive, send)
        finally:
            restaurar_area(token)


def cliente_de_otra_area(db, telefono: str):
    """Si ya existe un cliente con ese teléfono en la OTRA área, lo devuelve
    (y lo deja en las dos áreas) para usarlo en vez de crear uno repetido.
    Compara los últimos 8 dígitos. None si no hay."""
    from app.models import Cliente
    digitos = "".join(ch for ch in (telefono or "") if ch.isdigit())[-8:]
    area = _area.get()
    if len(digitos) < 7 or area is None:
        return None
    with sin_filtro_area():
        candidatos = db.query(Cliente).filter(Cliente.telefono.like(f"%{digitos[-4:]}%")).all()
    for c in candidatos:
        if "".join(ch for ch in (c.telefono or "") if ch.isdigit())[-8:] == digitos and c.area not in (area, "ambas"):
            c.area = "ambas"
            return c
    return None


def _refrescar_usuario(sesion) -> None:
    """Cada minuto vuelve a leer de la base el rol, el área y los permisos
    del usuario de la sesión, para que un cambio en «Usuarios» se aplique
    sin tener que cerrar sesión. Si lo desactivaron, se le cierra la sesión.
    Nunca falla."""
    import time
    usuario = sesion.get("usuario") if hasattr(sesion, "get") else None
    if not usuario or not usuario.get("id"):
        return
    ahora = int(time.time())
    if ahora - int(sesion.get("usuario_refrescado") or 0) < 60:
        return
    try:
        from app.database import SessionLocal
        from app.models import Usuario
        db = SessionLocal()
        try:
            u = db.get(Usuario, usuario["id"])
            if u is None or not u.activo:
                sesion.pop("usuario", None)
                return
            nuevo = dict(usuario, rol=u.rol, area=u.area, inventario_completo=bool(u.inventario_completo))
            if nuevo != usuario:
                sesion["usuario"] = nuevo
            sesion["usuario_refrescado"] = ahora
        finally:
            db.close()
    except Exception:
        pass
