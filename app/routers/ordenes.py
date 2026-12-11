"""Módulo de órdenes de servicio: creación, edición, estados, abonos y PDF."""
from datetime import datetime, date
from decimal import Decimal, InvalidOperation
from typing import Optional

from fastapi import APIRouter, Request, Depends, Form
from fastapi.responses import RedirectResponse, StreamingResponse
from sqlalchemy.orm import Session, joinedload
from sqlalchemy import or_, func
from io import BytesIO

from app.templates_env import templates
from app.database import get_db
from app.models import (
    METODOS_BLOQUEO,
    OrdenServicio, Cliente, Tecnico, HistorialEstado, Pago, Configuracion,
    TIPOS_EQUIPO, ESTADOS_ORDEN, PRIORIDADES, FORMAS_PAGO,
    ACCESORIOS_DISPONIBLES, CONDICIONES_FISICAS, MarcaEquipo, ServicioRapido,
    Producto, OrdenRepuesto, Venta, DetalleVenta, MovimientoInventario, MovimientoFinanciero,
    ConfiguracionFacturacion, Servicio, OrdenServicioExtra,
)
from app.utils.numbering import generar_numero_orden, generar_numero_venta
from app.utils.calculations import calcular_recargo, calcular_total, calcular_saldo, validar_abono, to_decimal, recalcular_orden, aplicar_impuesto
from app.utils.pdf import generar_pdf_orden, construir_contexto_pdf
from app.utils.pdf_ticket import generar_ticket_orden
from app.utils.flash import flash
from app.utils.notificaciones import enviar_whatsapp
from app.deps import login_required, roles_required
from app.utils.turnos_caja import verificar_caja
from app.utils.bancos import banco_si_aplica

from app.utils.pago_mixto import FORMA_MIXTO, leer_partes, total as total_partes, texto as texto_partes

router = APIRouter()


def _opciones_formulario(db: Session, area: str | None = None):
    """Listas del formulario de órdenes. Cómputo tiene las suyas (tipos de
    equipo, marcas, modelos, accesorios y condiciones de computadoras), sin
    nada de celulares; viendo «Todo» salen las de las dos áreas."""
    from app.utils.areas import area_actual, AREA_COMPUTO, AREA_CELULARES
    from app.models import TIPOS_EQUIPO_COMPUTO, ACCESORIOS_COMPUTO, CONDICIONES_COMPUTO
    area = area or area_actual()
    q = db.query(MarcaEquipo).filter(MarcaEquipo.activo == True)  # noqa: E712
    if area in (AREA_COMPUTO, AREA_CELULARES):
        q = q.filter(MarcaEquipo.area.in_((area, "ambas")))
    marcas_catalogo = q.order_by(MarcaEquipo.orden, MarcaEquipo.nombre).all()
    marca_modelos_map = {
        m.nombre: sorted([mo.nombre for mo in m.modelos if mo.activo and (area is None or (mo.area or AREA_CELULARES) == area)])
        for m in marcas_catalogo
    }
    if area == AREA_COMPUTO:
        tipos, accesorios, condiciones = TIPOS_EQUIPO_COMPUTO, ACCESORIOS_COMPUTO, CONDICIONES_COMPUTO
    elif area == AREA_CELULARES:
        tipos, accesorios, condiciones = TIPOS_EQUIPO, ACCESORIOS_DISPONIBLES, CONDICIONES_FISICAS
    else:
        tipos = TIPOS_EQUIPO + [t for t in TIPOS_EQUIPO_COMPUTO if t not in TIPOS_EQUIPO]
        accesorios = ACCESORIOS_DISPONIBLES + [a for a in ACCESORIOS_COMPUTO if a not in ACCESORIOS_DISPONIBLES]
        condiciones = CONDICIONES_FISICAS + [c for c in CONDICIONES_COMPUTO if c not in CONDICIONES_FISICAS]
    servicios_rapidos = (
        db.query(ServicioRapido).order_by(ServicioRapido.orden, ServicioRapido.nombre).all()
    )
    return {
        "clientes": db.query(Cliente).order_by(Cliente.nombre).all(),
        "tecnicos": db.query(Tecnico).filter(Tecnico.activo == True).order_by(Tecnico.nombre).all(),  # noqa: E712
        "tipos_equipo": tipos,
        "estados": ESTADOS_ORDEN,
        "prioridades": PRIORIDADES,
        "formas_pago": FORMAS_PAGO,
        "accesorios_disponibles": accesorios,
        "condiciones_disponibles": condiciones,
        "marcas_catalogo": marcas_catalogo,
        "marca_modelos_map": marca_modelos_map,
        "servicios_rapidos": [s.a_dict() for s in servicios_rapidos],
    }



def registrar_marca_modelo(db: Session, marca: str, modelo: str, area: str | None) -> None:
    """Si el técnico escribió una marca o un modelo que todavía no está en
    «Marcas y modelos», se guarda solo, para que la próxima vez ya salga en
    el buscador. La marca nueva y el modelo nuevo quedan en el área de la
    orden (Celulares o Cómputo). Nunca falla: si algo sale mal, la orden se
    guarda igual."""
    from app.models import ModeloEquipo
    from app.utils.areas import AREA_CELULARES
    marca = (marca or "").strip()
    modelo = (modelo or "").strip()
    if not marca or not modelo:
        return
    area = area or AREA_CELULARES
    try:
        with db.begin_nested():
            m = db.query(MarcaEquipo).filter(MarcaEquipo.nombre.ilike(marca)).first()
            if m is None:
                m = MarcaEquipo(nombre=marca.upper(), orden=db.query(MarcaEquipo).count(), activo=True, area=area)
                db.add(m)
                db.flush()
            elif m.area not in (area, "ambas"):
                m.area = "ambas"
            existe = db.query(ModeloEquipo).filter(ModeloEquipo.marca_id == m.id, ModeloEquipo.nombre.ilike(modelo)).first()
            if existe is None:
                db.add(ModeloEquipo(marca_id=m.id, nombre=modelo, activo=True, area=area))
            elif existe.area != area and not existe.activo:
                existe.activo = True
            db.flush()
    except Exception:
        pass

def _config(db: Session) -> Configuracion:
    cfg = db.get(Configuracion, 1)
    return cfg


def _parse_fecha(valor, default=None):
    if not valor:
        return default
    try:
        return datetime.strptime(valor, "%Y-%m-%d")
    except ValueError:
        return default


@router.get("/ordenes")
def ordenes_list(
    request: Request, q: str = "", estado: str = "", tecnico_id: str = "", prioridad: str = "",
    vencidas: str = "", desde: str = "", hasta: str = "",
    db: Session = Depends(get_db), usuario=Depends(login_required),
):
    fecha_desde = _parse_fecha(desde)
    fecha_hasta = _parse_fecha(hasta)
    if fecha_hasta:
        fecha_hasta = fecha_hasta.replace(hour=23, minute=59, second=59)

    query = db.query(OrdenServicio).options(joinedload(OrdenServicio.cliente), joinedload(OrdenServicio.tecnico))
    if q:
        like = f"%{q}%"
        query = query.join(Cliente).filter(or_(
            OrdenServicio.numero_orden.ilike(like), Cliente.nombre.ilike(like),
            Cliente.telefono.ilike(like), Cliente.whatsapp.ilike(like), Cliente.dni.ilike(like),
            OrdenServicio.imei.ilike(like), OrdenServicio.numero_serie.ilike(like),
            OrdenServicio.marca.ilike(like), OrdenServicio.modelo.ilike(like),
        ))
    if estado:
        query = query.filter(OrdenServicio.estado == estado)
    if tecnico_id:
        query = query.filter(OrdenServicio.tecnico_id == int(tecnico_id))
    if prioridad:
        query = query.filter(OrdenServicio.prioridad == prioridad)
    if fecha_desde:
        query = query.filter(OrdenServicio.fecha >= fecha_desde)
    if fecha_hasta:
        query = query.filter(OrdenServicio.fecha <= fecha_hasta)

    conteo_estados = dict(
        db.query(OrdenServicio.estado, func.count(OrdenServicio.id)).group_by(OrdenServicio.estado).all()
    )
    total_ordenes = db.query(OrdenServicio).count()

    ordenes = query.order_by(OrdenServicio.fecha.desc()).all()
    if vencidas:
        cfg_general = _config(db)
        umbral = cfg_general.dias_vencido_alerta if cfg_general else 3
        ordenes = [
            o for o in ordenes
            if o.estado not in ("ENTREGADO", "CANCELADO") and o.dias_en_taller() >= umbral
        ]
    opciones = _opciones_formulario(db)
    return templates.TemplateResponse("ordenes/list.html", {
        "request": request, "ordenes": ordenes, "usuario": usuario,
        "q": q, "estado": estado, "tecnico_id": tecnico_id, "prioridad": prioridad,
        "vencidas": vencidas, "desde": desde, "hasta": hasta,
        "conteo_estados": conteo_estados, "total_ordenes": total_ordenes,
        **opciones,
    })


def _isv_tasa(db: Session) -> Decimal:
    cfg = db.get(ConfiguracionFacturacion, 1)
    if cfg and cfg.isv_tasa is not None:
        return to_decimal(cfg.isv_tasa)
    return to_decimal(15)


def _anotar_precios_con_impuesto(productos, tasa):
    for p in productos:
        p.precio_con_impuesto = aplicar_impuesto(p.precio_venta, tasa)
    return productos


def _servicios_disponibles(db: Session):
    """Servicios activos del catálogo (ver app/routers/servicios.py), para
    el selector de 'Agregar servicio' en el detalle de la orden y al
    generar la factura."""
    from app.utils.areas import area_actual
    q = db.query(Servicio).filter(Servicio.activo == True)  # noqa: E712
    area = area_actual()
    if area:  # cada área ve sus servicios (y los que están en las dos)
        q = q.filter(Servicio.area.in_((area, "ambas")))
    return q.order_by(Servicio.categoria, Servicio.nombre).all()


@router.get("/ordenes/nueva")
def ordenes_nueva_form(request: Request, db: Session = Depends(get_db), usuario=Depends(login_required)):
    cfg = _config(db)
    tasa = _isv_tasa(db)
    # Se muestra todo el inventario activo (no solo lo que tiene existencia
    # en este momento), para poder buscar y ver cualquier repuesto; si se
    # intenta agregar uno sin existencia, la validación de cantidad lo
    # bloquea igual más abajo.
    productos_disponibles = (
        db.query(Producto)
        .filter(Producto.estado == "activo")
        .order_by(Producto.categoria, Producto.nombre)
        .all()
    )
    _anotar_precios_con_impuesto(productos_disponibles, tasa)
    return templates.TemplateResponse("ordenes/form.html", {
        "request": request, "orden": None, "usuario": usuario,
        "recargo_default": cfg.recargo_default_pct if cfg else 0,
        "productos_disponibles": productos_disponibles, "tasa_isv": tasa,
        "servicios_disponibles": _servicios_disponibles(db),
        "hoy_iso": date.today().isoformat(),
        **_opciones_formulario(db),
    })


@router.post("/ordenes/nueva")
def ordenes_crear(
    request: Request,
    cliente_id: int = Form(...),
    tecnico_id: str = Form(""),
    tipo_equipo: str = Form("Celular"),
    marca: str = Form(""),
    modelo: str = Form(""),
    imei: str = Form(""),
    numero_serie: str = Form(""),
    accesorios: list[str] = Form([]),
    condicion: list[str] = Form([]),
    observaciones_condicion: str = Form(""),
    falla_reportada: str = Form(""),
    diagnostico: str = Form(""),
    trabajo_realizado: str = Form(""),
    observaciones: str = Form(""),
    prioridad: str = Form("Normal"),
    estado: str = Form("RECIBIDO"),
    pin: str = Form(""),
    patron: str = Form(""),
    mostrar_seguridad_en_pdf: bool = Form(False),
    tipo_bloqueo: list[str] = Form([]),
    contrasena: str = Form(""),
    pin_sim: str = Form(""),
    cuenta_correo: str = Form(""),
    cuenta_contrasena: str = Form(""),
    cotizacion: str = Form("0"),
    recargo_pct: str = Form("0"),
    forma_pago: str = Form("Efectivo"),
    abono_efectivo: str = Form("0"),
    abono_transferencia: str = Form("0"),
    abono_tarjeta: str = Form("0"),
    abono_otro: str = Form("0"),
    banco_id: str = Form(""),
    fecha_orden: str = Form(""),
    fecha_entrega: str = Form(""),
    repuesto_producto_id: list[str] = Form([]),
    repuesto_cantidad: list[str] = Form([]),
    repuesto_precio: list[str] = Form([]),
    servicio_nombre: list[str] = Form([]),
    servicio_categoria: list[str] = Form([]),
    servicio_cantidad: list[str] = Form([]),
    servicio_precio: list[str] = Form([]),
    servicio_costo: list[str] = Form([]),
    db: Session = Depends(get_db),
    usuario=Depends(login_required),
):
    # Campos obligatorios además del cliente: marca/modelo del equipo y la
    # condición física al recibir (para dejar constancia del estado y poder
    # identificar el equipo después). El navegador ya bloquea el envío si
    # falta algo, esta es solo una segunda verificación por si acaso.
    # EXCEPCIÓN: si la orden es solo un servicio sin costo (uno de los
    # servicios agregados en "Servicios adicionales" con precio 0, por
    # ejemplo una revisión rápida de cortesía), no se exige la Marca: el
    # cliente ya queda identificado con su nombre y teléfono (Cliente *).
    tiene_servicio_sin_costo = any(
        n.strip() and to_decimal(p or 0) <= 0
        for n, p in zip(servicio_nombre, servicio_precio)
    )
    faltantes = []
    if not marca.strip() and not tiene_servicio_sin_costo:
        faltantes.append("la marca del equipo")
    if not modelo.strip():
        faltantes.append("el modelo del equipo")
    if not condicion:
        faltantes.append("la condición física al recibir")
    if faltantes:
        flash(request, "Antes de crear la orden, completa: " + ", ".join(faltantes) + ".", "error")
        return RedirectResponse("/ordenes/nueva", status_code=303)

    try:
        cot = to_decimal(cotizacion or 0)
        pct = to_decimal(recargo_pct or 0)
        recargo = calcular_recargo(cot, pct)
        total = calcular_total(cot, recargo)
    except ValueError as e:
        flash(request, str(e), "error")
        return RedirectResponse("/ordenes/nueva", status_code=303)

    # Fecha de la orden: por defecto "ahora", pero se puede elegir una fecha
    # pasada (por ejemplo para registrar una orden de ayer que no se alcanzó
    # a cargar el mismo día). No se permite una fecha futura. La hora se
    # toma del momento real en que se guarda, para conservar el orden
    # cronológico entre varias órdenes del mismo día.
    if fecha_orden.strip():
        try:
            fecha_orden_date = datetime.strptime(fecha_orden.strip(), "%Y-%m-%d").date()
        except ValueError:
            flash(request, "La fecha de la orden no es válida.", "error")
            return RedirectResponse("/ordenes/nueva", status_code=303)
        if fecha_orden_date > date.today():
            flash(request, "La fecha de la orden no puede ser una fecha futura.", "error")
            return RedirectResponse("/ordenes/nueva", status_code=303)
    else:
        fecha_orden_date = date.today()
    fecha_dt = datetime.combine(fecha_orden_date, datetime.now().time())

    # Una orden con cobro no se entrega sin factura: si se crea ya como
    # ENTREGADO, queda «Listo para entregar» y se abre «Generar factura»
    # para cobrar, facturar y entregar en un paso (ver ordenes_cambiar_estado).
    entregar_al_facturar = estado == "ENTREGADO"
    if entregar_al_facturar:
        estado = "LISTO PARA ENTREGAR"

    # Si el botón «Crear orden» se presiona dos veces (o dos personas crean
    # una orden al mismo tiempo), las dos peticiones calculaban el mismo
    # número de orden: la segunda chocaba y mostraba un error aunque la
    # orden ya se había creado. Ahora se crean de una en una (se bloquea la
    # fila de Configuración en Postgres) y, si es la misma orden repetida
    # en los últimos 2 minutos, se abre la que ya existe en vez de fallar.
    db.query(Configuracion).filter(Configuracion.id == 1).with_for_update().first()
    ultima = db.query(OrdenServicio).order_by(OrdenServicio.id.desc()).first()

    def _monto(v):
        try:
            return to_decimal(v or 0)
        except (ValueError, InvalidOperation):
            return Decimal("0")
    abono_pedido = sum((_monto(v) for v in (abono_efectivo, abono_transferencia, abono_tarjeta, abono_otro)), Decimal("0"))
    if (
        ultima and ultima.cliente_id == cliente_id and (ultima.tipo_equipo or "") == tipo_equipo
        and (ultima.marca or "") == marca and (ultima.modelo or "") == modelo
        and (ultima.imei or "") == imei and (ultima.numero_serie or "") == numero_serie
        and (ultima.falla_reportada or "") == falla_reportada and (ultima.observaciones or "") == observaciones
        and to_decimal(ultima.cotizacion or 0) == cot
        and to_decimal(ultima.abonado or 0) == abono_pedido
        and ultima.fecha and abs((ultima.fecha - fecha_dt).total_seconds()) < 120
    ):
        db.rollback()
        flash(request, f"La orden {ultima.numero_orden} ya se había creado hace un momento (el botón se presionó dos veces). No se creó otra.", "success")
        return RedirectResponse(f"/ordenes/{ultima.id}", status_code=303)

    orden = OrdenServicio(
        numero_orden=generar_numero_orden(db),
        cliente_id=cliente_id,
        tecnico_id=int(tecnico_id) if tecnico_id else None,
        tipo_equipo=tipo_equipo, marca=marca, modelo=modelo, imei=imei, numero_serie=numero_serie,
        accesorios=",".join(accesorios), condicion_fisica=",".join(condicion),
        observaciones_condicion=observaciones_condicion,
        falla_reportada=falla_reportada, diagnostico=diagnostico, trabajo_realizado=trabajo_realizado,
        observaciones=observaciones, prioridad=prioridad, estado=estado,
        mostrar_seguridad_en_pdf=mostrar_seguridad_en_pdf,
        cotizacion=cot, recargo_pct=pct, recargo_monto=recargo, total=total, abonado=Decimal("0"), saldo=total,
        forma_pago=forma_pago,
        fecha=fecha_dt,
        fecha_entrada=fecha_orden_date,
        fecha_entrega=datetime.strptime(fecha_entrega, "%Y-%m-%d").date() if fecha_entrega else None,
        fecha_cierre=fecha_dt if estado in ("ENTREGADO", "CANCELADO") else None,
    )
    _aplicar_acceso(orden, tipo_bloqueo, pin, patron, contrasena, pin_sim, cuenta_correo, cuenta_contrasena)
    db.add(orden)
    db.flush()

    historial = HistorialEstado(orden_id=orden.id, estado_anterior=None, estado_nuevo=estado,
                                 usuario_nombre=usuario["nombre_completo"], observacion="Orden creada",
                                 fecha=fecha_dt)
    db.add(historial)

    repuestos_agregados = []
    repuestos_con_error = []
    for producto_id_raw, cantidad_raw, precio_raw in zip(repuesto_producto_id, repuesto_cantidad, repuesto_precio or [""] * len(repuesto_producto_id)):
        producto_id_raw = (producto_id_raw or "").strip()
        if not producto_id_raw:
            continue
        try:
            producto_id_val = int(producto_id_raw)
            cantidad_val = int(cantidad_raw)
        except (TypeError, ValueError):
            continue
        if cantidad_val <= 0:
            continue
        producto = db.get(Producto, producto_id_val)
        if not producto:
            continue
        if cantidad_val > producto.existencia:
            repuestos_con_error.append(f"{producto.nombre} (disponible: {producto.existencia})")
            continue
        precio_override = None
        precio_raw = (precio_raw or "").strip()
        if precio_raw:
            precio_val = to_decimal(precio_raw)
            if precio_val > 0:
                precio_override = precio_val.quantize(Decimal("0.01"))
        _agregar_repuesto_a_orden(db, orden, producto, cantidad_val, usuario["nombre_completo"], precio_override, fecha=fecha_dt)
        repuestos_agregados.append(producto.nombre)

    # Servicios adicionales (opcional): igual que los repuestos, pero cada
    # fila trae su propio nombre/precio/costo en vez de elegirse de un
    # catálogo de productos con existencia. Si el nombre ya existe en el
    # catálogo de Servicios se reutiliza (y se puede ajustar el precio solo
    # para esta orden); si no existe, se crea ahí mismo con el precio y
    # costo escritos, sin tener que ir primero a Servicios.
    servicios_agregados = []
    _cant_servicios = len(servicio_nombre)
    for nombre_raw, cantidad_raw, precio_raw, costo_raw, categoria_raw in zip(
        servicio_nombre,
        servicio_cantidad or [""] * _cant_servicios,
        servicio_precio or [""] * _cant_servicios,
        servicio_costo or [""] * _cant_servicios,
        servicio_categoria or [""] * _cant_servicios,
    ):
        nombre_raw = (nombre_raw or "").strip()
        if not nombre_raw:
            continue
        try:
            cantidad_val = int(cantidad_raw)
        except (TypeError, ValueError):
            cantidad_val = 0
        if cantidad_val <= 0:
            continue
        precio_dec = to_decimal(precio_raw or 0)
        if precio_dec < 0:
            continue
        costo_raw = (costo_raw or "").strip()
        costo_dec = to_decimal(costo_raw) if costo_raw else None
        servicio = db.query(Servicio).filter(Servicio.nombre.ilike(nombre_raw)).first()
        if not servicio:
            servicio = Servicio(
                nombre=nombre_raw, categoria=(categoria_raw or "").strip(),
                precio_venta=precio_dec, costo=costo_dec, activo=True,
            )
            db.add(servicio)
            db.flush()
        _agregar_servicio_a_orden(db, orden, servicio, cantidad_val, usuario["nombre_completo"], precio_override=precio_dec, fecha=fecha_dt)
        servicios_agregados.append(servicio.nombre)

    if repuestos_agregados or servicios_agregados:
        db.flush()
        db.refresh(orden)
        recalcular_orden(orden)

    # Abono inicial al crear la orden (opcional, pago mixto): hasta 4
    # montos, uno por cada forma de pago (Efectivo/Transferencia/Tarjeta/
    # Otro), para que un cliente pueda pagar parte en efectivo y parte por
    # transferencia desde el mismo formulario de creación, en vez de tener
    # que crear la orden primero y luego ir a registrar los abonos uno por
    # uno. Cada monto se guarda como su propio Pago (igual que un abono
    # normal, ver _aplicar_abono), así que la factura de la orden ya los
    # reparte correctamente por cuenta cuando se emite (ver
    # _desglose_pagos_orden en facturacion.py) — no se necesitó tocar esa
    # lógica, ya sabía sumar varias formas de pago de un mismo abonado.
    abonos_iniciales = [
        ("Efectivo", abono_efectivo), ("Transferencia", abono_transferencia),
        ("Tarjeta", abono_tarjeta), ("Otro", abono_otro),
    ]
    montos_iniciales = []
    for forma, monto_raw in abonos_iniciales:
        try:
            monto_dec = to_decimal(monto_raw or 0)
        except ValueError:
            monto_dec = Decimal("0")
        if monto_dec > 0:
            montos_iniciales.append((forma, monto_dec))

    abono_inicial_error = None
    if montos_iniciales:
        suma_abono_inicial = sum((m for _, m in montos_iniciales), Decimal("0.00"))
        mensaje_caja = verificar_caja(db, orden.area)
        if mensaje_caja:
            # La orden se crea igual (crear órdenes no requiere caja abierta);
            # solo el abono queda sin registrar.
            abono_inicial_error = (
                f"La orden se creó, pero el abono inicial ({suma_abono_inicial}) NO se registró. {mensaje_caja} "
                "Después regístralo desde la orden."
            )
        elif suma_abono_inicial > to_decimal(orden.total):
            abono_inicial_error = (
                f"El abono inicial ({suma_abono_inicial}) no se registró porque suma más que el total de la orden "
                f"({orden.total}). Corrígelo desde la orden ya creada."
            )
        else:
            for forma, monto_dec in montos_iniciales:
                _aplicar_abono(db, orden, monto_dec, forma, "Pago inicial al crear la orden", usuario["nombre_completo"],
                               banco_si_aplica(db, forma, banco_id))
            db.flush()

    registrar_marca_modelo(db, orden.marca, orden.modelo, orden.area)
    db.commit()

    if repuestos_con_error:
        flash(request, "No se pudieron agregar estos repuestos por falta de existencia: " + ", ".join(repuestos_con_error), "error")
    if abono_inicial_error:
        flash(request, abono_inicial_error, "error")
    mensaje = f"Orden {orden.numero_orden} creada correctamente."
    if repuestos_agregados:
        mensaje += f" Repuestos agregados: {', '.join(repuestos_agregados)}."
    if servicios_agregados:
        mensaje += f" Servicios agregados: {', '.join(servicios_agregados)}."
    if montos_iniciales and not abono_inicial_error:
        detalle_abono = ", ".join(f"{forma} {monto}" for forma, monto in montos_iniciales)
        mensaje += f" Abono inicial registrado: {detalle_abono}."
    if entregar_al_facturar:
        if to_decimal(orden.total or 0) > 0:
            flash(request, mensaje + " Para entregarla, revisa el cobro y genera la factura: al generarla queda ENTREGADA.", "success")
            return RedirectResponse(f"/ordenes/{orden.id}/factura/nueva?entregar=1", status_code=303)
        _aplicar_cambio_estado(db, orden, "ENTREGADO", "Entregada al crear la orden (sin cobro)", usuario["nombre_completo"])
        db.commit()
    flash(request, mensaje, "success")
    return RedirectResponse(f"/ordenes/{orden.id}", status_code=303)


def _movimientos_dinero_de_orden(db: Session, orden: OrdenServicio):
    """Todos los registros de dinero/inventario ligados a esta orden (ventas
    de repuestos y servicios, y su salida de inventario) — lo que debe
    quedar con la misma fecha que la orden para que no se mezcle con otro
    día en Caja/Reportes/Facturación."""
    ventas = db.query(Venta).filter(Venta.orden_id == orden.id).all()
    movimientos = db.query(MovimientoFinanciero).filter(
        MovimientoFinanciero.referencia == orden.numero_orden,
        MovimientoFinanciero.categoria.in_(["Venta de repuesto (orden)", "Venta de servicio (orden)"]),
    ).all()
    inventario = db.query(MovimientoInventario).filter(
        MovimientoInventario.motivo == f"Orden {orden.numero_orden}",
    ).all()
    return ventas, movimientos, inventario


def _fecha_desincronizada(orden: OrdenServicio, ventas, movimientos, inventario) -> bool:
    dia_orden = orden.fecha.date() if orden.fecha else None
    if dia_orden is None:
        return False
    for fila in (*ventas, *movimientos, *inventario):
        if fila.fecha and fila.fecha.date() != dia_orden:
            return True
    return False


@router.get("/ordenes/{orden_id}")
def ordenes_detalle(orden_id: int, request: Request, db: Session = Depends(get_db), usuario=Depends(login_required)):
    orden = db.get(OrdenServicio, orden_id)
    if not orden:
        flash(request, "Orden no encontrada.", "error")
        return RedirectResponse("/ordenes", status_code=303)
    opciones = _opciones_formulario(db, orden.area)
    tasa = _isv_tasa(db)
    # Igual que en "Nueva orden": se muestra todo el inventario activo, no
    # solo lo que tiene existencia ahora mismo.
    productos_disponibles = (
        db.query(Producto)
        .filter(Producto.estado == "activo")
        .order_by(Producto.categoria, Producto.nombre)
        .all()
    )
    _anotar_precios_con_impuesto(productos_disponibles, tasa)

    ventas, movimientos, inventario = _movimientos_dinero_de_orden(db, orden)
    es_admin = usuario.get("rol") == "admin"
    fecha_desincronizada = es_admin and _fecha_desincronizada(orden, ventas, movimientos, inventario)
    reversion_pendiente = (
        es_admin and orden.estado == "CANCELADO"
        and orden.repuestos
        and not _orden_ya_revertida(db, orden)
    )

    return templates.TemplateResponse("ordenes/detail.html", {
        "metodos_bloqueo": METODOS_BLOQUEO,
        "request": request, "orden": orden, "usuario": usuario,
        "productos_disponibles": productos_disponibles, "tasa_isv": tasa,
        "servicios_disponibles": _servicios_disponibles(db),
        "fecha_desincronizada": fecha_desincronizada,
        "reversion_pendiente": reversion_pendiente,
        **opciones,
    })


@router.post("/ordenes/{orden_id}/sincronizar-fecha")
def ordenes_sincronizar_fecha(orden_id: int, request: Request, db: Session = Depends(get_db), usuario=Depends(roles_required("admin"))):
    """Corrige las ventas de repuestos/servicios (y su salida de inventario)
    de esta orden para que queden con la misma fecha que la orden, por si
    se agregaron antes de que la fecha personalizada de la orden se
    respetara ahí (ver _agregar_repuesto_a_orden/_agregar_servicio_a_orden).
    No toca abonos ni facturas ya emitidas: un abono se fecha cuando
    realmente se cobra, y una factura fiscal no debe alterarse después de
    emitida."""
    orden = db.get(OrdenServicio, orden_id)
    if not orden:
        flash(request, "Orden no encontrada.", "error")
        return RedirectResponse("/ordenes", status_code=303)

    ventas, movimientos, inventario = _movimientos_dinero_de_orden(db, orden)
    corregidos = 0
    for fila in (*ventas, *movimientos, *inventario):
        if fila.fecha and fila.fecha.date() != orden.fecha.date():
            fila.fecha = orden.fecha
            corregidos += 1
    db.commit()
    if corregidos:
        flash(request, f"Se corrigieron {corregidos} registro(s) para que coincidan con la fecha de la orden ({orden.fecha.strftime('%d/%m/%Y')}).", "success")
    else:
        flash(request, "No había nada que corregir: ya coinciden con la fecha de la orden.", "success")
    return RedirectResponse(f"/ordenes/{orden_id}", status_code=303)


@router.post("/ordenes/{orden_id}/revertir-cancelacion")
def ordenes_revertir_cancelacion(orden_id: int, request: Request, db: Session = Depends(get_db), usuario=Depends(roles_required("admin"))):
    """Para órdenes que ya estaban canceladas ANTES de que la reversión
    automática existiera (ver _aplicar_cambio_estado): devuelve a
    inventario los repuestos que se le habían descontado."""
    orden = db.get(OrdenServicio, orden_id)
    if not orden:
        flash(request, "Orden no encontrada.", "error")
        return RedirectResponse("/ordenes", status_code=303)
    if orden.estado != "CANCELADO":
        flash(request, "Esta orden no está cancelada.", "error")
        return RedirectResponse(f"/ordenes/{orden_id}", status_code=303)

    monto_revertido = _revertir_ingresos_orden_cancelada(db, orden, usuario["nombre_completo"])
    db.commit()
    if monto_revertido:
        flash(request, f"Se devolvieron a inventario los repuestos de esta orden (valor {monto_revertido}).", "success")
    else:
        flash(request, "No había nada que revertir: esta orden ya estaba revertida o no tenía repuestos.", "success")
    return RedirectResponse(f"/ordenes/{orden_id}", status_code=303)


@router.get("/ordenes/{orden_id}/editar")
def ordenes_editar_form(orden_id: int, request: Request, db: Session = Depends(get_db), usuario=Depends(login_required)):
    orden = db.get(OrdenServicio, orden_id)
    if not orden:
        flash(request, "Orden no encontrada.", "error")
        return RedirectResponse("/ordenes", status_code=303)
    tasa = _isv_tasa(db)
    productos_disponibles = (
        db.query(Producto).filter(Producto.estado == "activo").order_by(Producto.categoria, Producto.nombre).all()
    )
    _anotar_precios_con_impuesto(productos_disponibles, tasa)
    return templates.TemplateResponse("ordenes/form.html", {
        "request": request, "orden": orden, "usuario": usuario,
        "recargo_default": orden.recargo_pct,
        "hoy_iso": date.today().isoformat(),
        "productos_disponibles": productos_disponibles, "tasa_isv": tasa,
        "servicios_disponibles": _servicios_disponibles(db),
        "facturada": any(not f.anulada for f in orden.facturas),
        **_opciones_formulario(db, orden.area),
    })


@router.post("/ordenes/{orden_id}/editar")
def ordenes_actualizar(
    orden_id: int,
    request: Request,
    cliente_id: int = Form(...),
    tecnico_id: str = Form(""),
    tipo_equipo: str = Form("Celular"),
    marca: str = Form(""),
    modelo: str = Form(""),
    imei: str = Form(""),
    numero_serie: str = Form(""),
    accesorios: list[str] = Form([]),
    condicion: list[str] = Form([]),
    observaciones_condicion: str = Form(""),
    falla_reportada: str = Form(""),
    diagnostico: str = Form(""),
    trabajo_realizado: str = Form(""),
    observaciones: str = Form(""),
    prioridad: str = Form("Normal"),
    pin: str = Form(""),
    patron: str = Form(""),
    mostrar_seguridad_en_pdf: bool = Form(False),
    tipo_bloqueo: list[str] = Form([]),
    contrasena: str = Form(""),
    pin_sim: str = Form(""),
    cuenta_correo: str = Form(""),
    cuenta_contrasena: str = Form(""),
    cotizacion: str = Form("0"),
    recargo_pct: str = Form("0"),
    forma_pago: str = Form("Efectivo"),
    fecha_orden: str = Form(""),
    fecha_entrega: str = Form(""),
    repuesto_producto_id: list[str] = Form([]),
    repuesto_cantidad: list[str] = Form([]),
    repuesto_precio: list[str] = Form([]),
    servicio_nombre: list[str] = Form([]),
    servicio_cantidad: list[str] = Form([]),
    servicio_precio: list[str] = Form([]),
    servicio_costo: list[str] = Form([]),
    db: Session = Depends(get_db),
    usuario=Depends(login_required),
):
    orden = db.get(OrdenServicio, orden_id)
    if not orden:
        return RedirectResponse("/ordenes", status_code=303)

    faltantes = []
    if not marca.strip():
        faltantes.append("la marca del equipo")
    if not modelo.strip():
        faltantes.append("el modelo del equipo")
    if not condicion:
        faltantes.append("la condición física al recibir")
    if faltantes:
        flash(request, "Antes de guardar, completa: " + ", ".join(faltantes) + ".", "error")
        return RedirectResponse(f"/ordenes/{orden_id}/editar", status_code=303)

    # Fecha de la orden: se puede corregir a una fecha pasada (por ejemplo si
    # se cargó tarde una orden de ayer). Se conserva la hora que ya tenía la
    # orden para no alterar su posición cronológica entre otras del mismo día.
    if fecha_orden.strip():
        try:
            fecha_orden_date = datetime.strptime(fecha_orden.strip(), "%Y-%m-%d").date()
        except ValueError:
            flash(request, "La fecha de la orden no es válida.", "error")
            return RedirectResponse(f"/ordenes/{orden_id}/editar", status_code=303)
        if fecha_orden_date > date.today():
            flash(request, "La fecha de la orden no puede ser una fecha futura.", "error")
            return RedirectResponse(f"/ordenes/{orden_id}/editar", status_code=303)
        hora_actual = orden.fecha.time() if orden.fecha else datetime.now().time()
        orden.fecha = datetime.combine(fecha_orden_date, hora_actual)
        orden.fecha_entrada = fecha_orden_date

    try:
        orden.cotizacion = to_decimal(cotizacion or 0)
        orden.recargo_pct = to_decimal(recargo_pct or 0)
        if orden.cotizacion < 0 or orden.recargo_pct < 0:
            raise ValueError("La cotización y el recargo no pueden ser negativos.")
    except (InvalidOperation, ValueError) as e:
        flash(request, str(e), "error")
        return RedirectResponse(f"/ordenes/{orden_id}/editar", status_code=303)

    orden.cliente_id = cliente_id
    orden.tecnico_id = int(tecnico_id) if tecnico_id else None
    orden.tipo_equipo = tipo_equipo
    orden.marca = marca
    orden.modelo = modelo
    orden.imei = imei
    orden.numero_serie = numero_serie
    orden.accesorios = ",".join(accesorios)
    orden.condicion_fisica = ",".join(condicion)
    orden.observaciones_condicion = observaciones_condicion
    orden.falla_reportada = falla_reportada
    orden.diagnostico = diagnostico
    orden.trabajo_realizado = trabajo_realizado
    orden.observaciones = observaciones
    orden.prioridad = prioridad
    _aplicar_acceso(orden, tipo_bloqueo, pin, patron, contrasena, pin_sim, cuenta_correo, cuenta_contrasena)
    orden.mostrar_seguridad_en_pdf = mostrar_seguridad_en_pdf
    orden.forma_pago = forma_pago
    orden.fecha_entrega = datetime.strptime(fecha_entrega, "%Y-%m-%d").date() if fecha_entrega else None

    # Repuestos y servicios nuevos agregados desde la edición (igual que al
    # crear la orden). No se permite si la orden ya tiene factura vigente.
    hay_nuevos = any((x or "").strip() for x in repuesto_producto_id) or any((x or "").strip() for x in servicio_nombre)
    agregados, errores_items = [], []
    if hay_nuevos:
        if any(not f.anulada for f in orden.facturas):
            errores_items.append("no se agregaron repuestos ni servicios porque la orden ya tiene una factura vigente (anúlala primero)")
        else:
            agregados, errores_items = _agregar_items_desde_formulario(
                db, orden, usuario["nombre_completo"], repuesto_producto_id, repuesto_cantidad, repuesto_precio,
                servicio_nombre, servicio_cantidad, servicio_precio, servicio_costo)
            db.flush()
            db.refresh(orden)

    recalcular_orden(orden)
    registrar_marca_modelo(db, orden.marca, orden.modelo, orden.area)
    db.commit()
    mensaje = "Orden actualizada correctamente."
    if agregados:
        mensaje += " Se agregó: " + ", ".join(agregados) + "."
    if errores_items:
        flash(request, "Atención: " + "; ".join(errores_items) + ".", "error")
    flash(request, mensaje, "success")
    return RedirectResponse(f"/ordenes/{orden_id}", status_code=303)


def _aplicar_acceso(orden, tipo_bloqueo, pin, patron, contrasena, pin_sim, cuenta_correo, cuenta_contrasena):
    """Guarda el «Acceso al equipo». Si se marcó «Sin bloqueo» o «El
    cliente no la dio», no se guarda PIN, patrón ni contraseña."""
    from app.models import METODOS_BLOQUEO
    metodos = [m for m in dict.fromkeys(tipo_bloqueo or []) if m in METODOS_BLOQUEO]
    exclusivo = next((m for m in ("sin", "no_dio") if m in metodos), None)
    if exclusivo:
        metodos = [exclusivo]
    limpio = lambda v, n: ((v or "").strip()[:n] or None)  # noqa: E731
    pin_v = "".join(ch for ch in (pin or "") if ch.isdigit())[:20] or None
    patron_v = ",".join(p for p in (patron or "").split(",") if p.strip().isdigit() and 1 <= int(p) <= 9)[:50] or None
    contrasena_v = limpio(contrasena, 100)
    if exclusivo:
        pin_v = patron_v = contrasena_v = None
    else:
        # Si escribieron PIN/patrón/contraseña, ese método queda marcado aunque no tocaran el botón.
        for clave, valor in (("pin", pin_v), ("patron", patron_v), ("contrasena", contrasena_v)):
            if valor and clave not in metodos:
                metodos.append(clave)
    orden.tipo_bloqueo = ",".join(metodos) or None
    orden.pin, orden.patron, orden.contrasena = pin_v, patron_v, contrasena_v
    orden.pin_sim = "".join(ch for ch in (pin_sim or "") if ch.isdigit())[:20] or None
    orden.cuenta_correo = limpio(cuenta_correo, 150)
    orden.cuenta_contrasena = limpio(cuenta_contrasena, 100)


def _agregar_items_desde_formulario(db, orden, usuario_nombre, repuesto_producto_id, repuesto_cantidad, repuesto_precio,
                                    servicio_nombre, servicio_cantidad, servicio_precio, servicio_costo):
    """Agrega a una orden ya creada los repuestos y servicios escritos en el
    formulario de edición (mismas reglas que al crear la orden). Devuelve
    (nombres agregados, errores). No hace commit."""
    agregados, errores = [], []
    n = len(repuesto_producto_id)
    for pid_raw, cant_raw, precio_raw in zip(repuesto_producto_id, repuesto_cantidad or ["1"] * n, repuesto_precio or [""] * n):
        pid_raw = (pid_raw or "").strip()
        if not pid_raw:
            continue
        try:
            producto = db.get(Producto, int(pid_raw))
            cantidad_val = int(cant_raw or 1)
        except (TypeError, ValueError):
            continue
        if not producto or cantidad_val <= 0:
            continue
        if cantidad_val > (producto.existencia or 0):
            errores.append(f"{producto.nombre}: solo hay {producto.existencia}")
            continue
        precio_override = None
        if (precio_raw or "").strip():
            pv = to_decimal(precio_raw)
            if pv > 0:
                precio_override = pv.quantize(Decimal("0.01"))
        _agregar_repuesto_a_orden(db, orden, producto, cantidad_val, usuario_nombre, precio_override)
        agregados.append(producto.nombre)
    m = len(servicio_nombre)
    for nombre_raw, cant_raw, precio_raw, costo_raw in zip(servicio_nombre, servicio_cantidad or ["1"] * m,
                                                           servicio_precio or [""] * m, servicio_costo or [""] * m):
        nombre_raw = (nombre_raw or "").strip()
        if not nombre_raw:
            continue
        try:
            cantidad_val = int(cant_raw or 1)
        except (TypeError, ValueError):
            cantidad_val = 0
        precio_dec = to_decimal(precio_raw or 0)
        if cantidad_val <= 0 or precio_dec < 0:
            continue
        costo_dec = to_decimal(costo_raw) if (costo_raw or "").strip() else None
        servicio = db.query(Servicio).filter(Servicio.nombre.ilike(nombre_raw)).first()
        if not servicio:
            servicio = Servicio(nombre=nombre_raw, precio_venta=precio_dec, costo=costo_dec, activo=True)
            db.add(servicio)
            db.flush()
        _agregar_servicio_a_orden(db, orden, servicio, cantidad_val, usuario_nombre, precio_override=precio_dec)
        agregados.append(servicio.nombre)
    return agregados, errores


def _orden_ya_revertida(db: Session, orden: OrdenServicio) -> bool:
    return db.query(MovimientoInventario).filter(
        MovimientoInventario.motivo == f"Reversión por cancelación - Orden {orden.numero_orden}",
    ).first() is not None


def _revertir_ingresos_orden_cancelada(db: Session, orden: OrdenServicio, usuario_nombre: str) -> Decimal:
    """Al cancelar una orden, los repuestos que se le habían descontado del
    inventario se devuelven a existencia (ya no se van a usar). Desde que
    la contabilidad solo se genera al facturar (ver CATEGORIA_VENTA_
    FACTURADA), agregar un repuesto/servicio a una orden ya NO genera un
    ingreso que haya que revertir aquí — esto ahora solo restaura
    inventario. No toca abonos ya cobrados del cliente ni facturas
    emitidas — una devolución de dinero real es una decisión del
    Administrador, caso por caso, no algo automático. No hace commit; es
    seguro llamarla varias veces (no hace nada si esta orden ya se
    revirtió antes)."""
    if _orden_ya_revertida(db, orden):
        return Decimal("0.00")

    total_revertido = Decimal("0.00")
    ahora = datetime.utcnow()

    for orden_repuesto in orden.repuestos:
        producto = db.get(Producto, orden_repuesto.producto_id)
        if producto:
            producto.existencia += orden_repuesto.cantidad
            db.add(MovimientoInventario(
                producto_id=producto.id, tipo="entrada", cantidad=orden_repuesto.cantidad,
                existencia_resultante=producto.existencia, usuario_nombre=usuario_nombre,
                motivo=f"Reversión por cancelación - Orden {orden.numero_orden}", fecha=ahora,
            ))
        total_revertido += to_decimal(orden_repuesto.subtotal)

    for servicio_extra in orden.servicios_extra:
        total_revertido += to_decimal(servicio_extra.subtotal)

    return total_revertido.quantize(Decimal("0.01"))


def _aplicar_cambio_estado(db: Session, orden: OrdenServicio, nuevo_estado: str, observacion: str, usuario_nombre: str):
    """Aplica un cambio de estado a una orden (incluye el pago automático al
    marcar ENTREGADO, y la reversión de ingresos al marcar CANCELADO). No
    hace commit ni valida que nuevo_estado sea válido; eso lo decide quien
    llama. Devuelve (monto_pago_automatico, monto_revertido): el que no
    aplicó queda en None/0."""
    estado_anterior = orden.estado
    historial = HistorialEstado(
        orden_id=orden.id, estado_anterior=estado_anterior, estado_nuevo=nuevo_estado,
        usuario_nombre=usuario_nombre, observacion=observacion,
    )
    orden.estado = nuevo_estado
    if nuevo_estado in ("ENTREGADO", "CANCELADO"):
        if not orden.fecha_cierre:
            orden.fecha_cierre = datetime.utcnow()
    else:
        orden.fecha_cierre = None
    # Si la orden vuelve a entrar a LISTO PARA ENTREGAR (por ejemplo se
    # corrigió algo después de haber avisado al cliente), se reinicia el
    # aviso para que quede pendiente avisar de nuevo. Antes de dejarlo
    # pendiente, intenta avisarle automáticamente por WhatsApp (si hay
    # credenciales de Twilio configuradas en Configuración >
    # Notificaciones); si no hay credenciales o el envío falla, se queda
    # pendiente igual que antes y el botón manual de "Avisar por WhatsApp"
    # sigue disponible como respaldo.
    if nuevo_estado == "LISTO PARA ENTREGAR" and estado_anterior != "LISTO PARA ENTREGAR":
        orden.notificado_listo = False
        orden.fecha_notificado_listo = None
        cfg = db.get(Configuracion, 1)
        cliente = orden.cliente
        telefono_cliente = (cliente.whatsapp or cliente.telefono or "") if cliente else ""
        if telefono_cliente:
            mensaje = (
                f"Hola {cliente.nombre if cliente else ''}, tu equipo (orden {orden.numero_orden}) "
                f"ya está listo para entregar."
            )
            if orden.saldo and orden.saldo > 0:
                mensaje += f" Saldo pendiente: L{orden.saldo}."
            mensaje += " ¡Te esperamos!"
            if enviar_whatsapp(cfg, telefono_cliente, mensaje):
                orden.notificado_listo = True
                orden.fecha_notificado_listo = datetime.utcnow()
    db.add(historial)

    # Al marcar la orden como ENTREGADO se asume que ya se cobró todo:
    # un técnico no debería entregar el equipo sin que el cliente haya
    # pagado el saldo. Si queda saldo pendiente en ese momento, se
    # registra automáticamente un abono por ese monto (en vez de
    # obligar a un paso aparte de "Registrar abono" antes de poder
    # cerrar la orden). Este pago YA NO genera un ingreso contable aquí
    # (ver CATEGORIA_VENTA_FACTURADA) — el único ingreso de la orden se
    # genera al emitir su Factura, no al cobrarla ni al entregarla.
    monto_pago_automatico = None
    if nuevo_estado == "ENTREGADO" and orden.saldo and orden.saldo > 0:
        bloquear_orden_para_cobro(db, orden)
    if nuevo_estado == "ENTREGADO" and orden.saldo and orden.saldo > 0:
        monto_pago_automatico = orden.saldo
        db.add(Pago(
            orden_id=orden.id, monto=monto_pago_automatico, forma_pago=orden.forma_pago or "Efectivo",
            usuario_nombre=usuario_nombre,
            observacion="Pago automático al marcar la orden como ENTREGADO",
        ))
        db.flush()
        db.refresh(orden)
        recalcular_orden(orden)

    # Al cancelar una orden, se devuelven a inventario los repuestos que se
    # le habían descontado (ver _revertir_ingresos_orden_cancelada). Ya no
    # hay un ingreso contable que revertir: agregar un repuesto/servicio a
    # una orden no genera ingreso desde que este solo se genera al facturar.
    monto_revertido = Decimal("0.00")
    if nuevo_estado == "CANCELADO" and estado_anterior != "CANCELADO":
        monto_revertido = _revertir_ingresos_orden_cancelada(db, orden, usuario_nombre)
        if monto_revertido:
            db.flush()
    return monto_pago_automatico, monto_revertido


def bloquear_orden_para_cobro(db: Session, orden: OrdenServicio) -> None:
    """Antes de cobrar, aparta la orden (bloqueo de fila en la base) y
    vuelve a leer su saldo real. Si llegan dos cobros al mismo tiempo (doble
    toque en el celular, internet lento), el segundo espera a que termine el
    primero y ya ve el saldo actualizado, así los abonos nunca pueden sumar
    más que el total de la orden. No hace commit."""
    db.flush()
    db.query(OrdenServicio.id).filter(OrdenServicio.id == orden.id).with_for_update().first()
    db.refresh(orden)
    recalcular_orden(orden)


def _aplicar_abono(db: Session, orden: OrdenServicio, monto, forma_pago: str, observacion: str, usuario_nombre: str,
                   banco_id: int | None = None) -> Decimal:
    """Registra un abono sobre una orden (valida el monto contra el saldo
    actual, puede lanzar ValueError/InvalidOperation). Ya NO genera un
    ingreso contable aquí (ver CATEGORIA_VENTA_FACTURADA) — el abono queda
    en el historial de pagos de la orden, pero el único ingreso de la
    orden se genera al emitir su Factura. No hace commit. Devuelve el
    monto ya validado."""
    bloquear_orden_para_cobro(db, orden)
    monto_validado = validar_abono(monto, orden.saldo)
    pago = Pago(orden_id=orden.id, monto=monto_validado, forma_pago=forma_pago,
                usuario_nombre=usuario_nombre, observacion=observacion,
                banco_id=banco_id if forma_pago != "Efectivo" else None)
    db.add(pago)
    db.flush()
    db.refresh(orden)
    recalcular_orden(orden)
    return monto_validado


def aplicar_partes_abono(db: Session, orden: OrdenServicio, partes: list, observacion: str, usuario_nombre: str) -> None:
    """Pago mixto: un abono por cada forma (ver app/utils/pago_mixto.py). Cada
    abono queda con su forma y su banco, así la caja solo cuenta el efectivo
    y la factura reparte el ingreso en cada lugar."""
    from app.utils.bancos import banco_si_aplica as _banco
    for p in partes:
        obs = " · ".join(x for x in ("Pago mixto", f"Ref. {p['referencia']}" if p["referencia"] else "", (observacion or "").strip()) if x)
        _aplicar_abono(db, orden, p["monto"], p["forma"], obs, usuario_nombre, _banco(db, p["forma"], p["banco_raw"]))


@router.post("/ordenes/{orden_id}/abonos/{pago_id}/anular")
def ordenes_anular_abono(
    orden_id: int, pago_id: int, request: Request, motivo: str = Form(""),
    db: Session = Depends(get_db), usuario=Depends(roles_required("admin")),
):
    """Anula un abono registrado por error (duplicado, monto equivocado...):
    deja de contar en la orden, la Caja, Inicio y reportes. No se borra.
    Si la orden tiene factura vigente, primero hay que anularla."""
    from app.models import Factura, TurnoCaja, TurnoCajaEvento, TURNO_ABIERTO
    orden = db.get(OrdenServicio, orden_id)
    pago = db.get(Pago, pago_id)
    if not orden or not pago or pago.orden_id != orden.id:
        flash(request, "Abono no encontrado.", "error")
        return RedirectResponse(f"/ordenes/{orden_id}", status_code=303)
    if pago.anulado:
        flash(request, "Ese abono ya estaba anulado.", "error")
        return RedirectResponse(f"/ordenes/{orden_id}", status_code=303)
    if not motivo.strip():
        flash(request, "Escribe el motivo (por ejemplo: abono duplicado).", "error")
        return RedirectResponse(f"/ordenes/{orden_id}", status_code=303)
    vigente = db.query(Factura).filter(Factura.orden_id == orden.id, Factura.anulada == False).first()  # noqa: E712
    # Un abono que SOBRA (duplicado: lo abonado pasa del total) sí se puede
    # anular aunque la orden ya tenga factura: la factura no cambia y la
    # orden queda pagada exactamente por su total.
    abonado_vigente = sum((to_decimal(p.monto) for p in orden.pagos), Decimal("0.00"))
    sobrante = abonado_vigente - to_decimal(orden.total or 0)
    if vigente and to_decimal(pago.monto) > sobrante:
        flash(request, f"La orden tiene la factura vigente {vigente.numero_documento}: anúlala primero (con su cobro) para no descuadrar.", "error")
        return RedirectResponse(f"/ordenes/{orden_id}", status_code=303)
    monto = to_decimal(pago.monto)
    pago.anulado = True
    pago.observacion = f"{pago.observacion or ''} · ANULADO por {usuario['nombre_completo']}: {motivo.strip()}".strip(" ·")
    db.flush()
    db.expire(orden, ["pagos"])
    recalcular_orden(orden)
    t = db.get(TurnoCaja, pago.turno_caja_id) if pago.turno_caja_id else None
    if t and t.estado != TURNO_ABIERTO:
        from app.routers.turnos_caja import _recalcular_arqueo
        antes_e = to_decimal(t.efectivo_esperado or 0)
        _recalcular_arqueo(db, t)
        db.add(TurnoCajaEvento(turno_id=t.id, accion="edicion", usuario_nombre=usuario["nombre_completo"], fecha=datetime.utcnow(),
                               detalle=(f"Se anuló un abono de L {monto:,.2f} de la orden {orden.numero_orden} ({motivo.strip()}). "
                                        f"Esperado: L {antes_e:,.2f} → L {to_decimal(t.efectivo_esperado):,.2f}")))
    db.add(HistorialEstado(orden_id=orden.id, estado_anterior=orden.estado, estado_nuevo=orden.estado,
                           usuario_nombre=usuario["nombre_completo"],
                           observacion=f"Abono de L {monto:,.2f} ({pago.forma_pago}) anulado: {motivo.strip()}"))
    db.commit()
    flash(request, f"Abono de L {monto:,.2f} anulado: ya no cuenta en Caja ni reportes. Saldo de la orden: L {to_decimal(orden.saldo):,.2f}.", "success")
    return RedirectResponse(f"/ordenes/{orden_id}", status_code=303)


@router.post("/ordenes/{orden_id}/estado")
def ordenes_cambiar_estado(
    orden_id: int, request: Request,
    nuevo_estado: str = Form(...), observacion: str = Form(""), redirect_to: str = Form(""),
    confirma_pago: str = Form(""),
    db: Session = Depends(get_db), usuario=Depends(login_required),
):
    orden = db.get(OrdenServicio, orden_id)
    destino = redirect_to if redirect_to.startswith("/") else f"/ordenes/{orden_id}"
    # Antes de entregar se pregunta si el cliente ya pagó en caja. La
    # pantalla normalmente lo pregunta en una ventana (app.js); si llega sin
    # la confirmación, se muestra la misma pregunta en una página.
    if orden and nuevo_estado == "ENTREGADO" and orden.estado != "ENTREGADO" and confirma_pago != "1":
        return templates.TemplateResponse("ordenes/confirmar_entrega.html", {
            "request": request, "usuario": usuario, "orden": orden,
            "observacion": observacion, "redirect_to": destino,
        })
    # Una orden con cobro no se entrega sin su factura: si todavía no tiene,
    # se manda a «Generar factura», donde se cobra lo que falte, se factura y
    # se entrega en un solo paso. Así la caja siempre cuadra con las facturas.
    if (
        orden and nuevo_estado == "ENTREGADO" and orden.estado != "ENTREGADO"
        and to_decimal(orden.total or 0) > 0
        and not any(not f.anulada for f in (orden.facturas or []))
    ):
        flash(request, "Para entregar el equipo falta su factura: revisa el cobro y genérala aquí; "
                       "al generarla la orden queda ENTREGADA.", "info")
        return RedirectResponse(f"/ordenes/{orden_id}/factura/nueva?entregar=1", status_code=303)
    # Marcar ENTREGADO con saldo pendiente registra un pago automático (un
    # cobro), así que requiere la caja abierta igual que un abono.
    if (
        orden and nuevo_estado == "ENTREGADO" and orden.estado != "ENTREGADO"
        and orden.saldo and orden.saldo > 0
    ):
        mensaje_caja = verificar_caja(db, orden.area)
        if mensaje_caja:
            flash(request, f"No se marcó como ENTREGADO porque tiene saldo pendiente por cobrar. {mensaje_caja}", "error")
            return RedirectResponse(destino, status_code=303)
    if orden and nuevo_estado in ESTADOS_ORDEN:
        monto_pago_automatico, monto_revertido = _aplicar_cambio_estado(db, orden, nuevo_estado, observacion, usuario["nombre_completo"])
        db.commit()
        if monto_pago_automatico:
            flash(request, f"Estado actualizado a ENTREGADO. Se registró un pago automático de {monto_pago_automatico} para saldar la orden.", "success")
        elif monto_revertido:
            flash(request, f"Orden cancelada. Se revirtieron {monto_revertido} de Caja/Reportes y se devolvieron los repuestos a inventario.", "success")
        else:
            flash(request, f"Estado actualizado a {nuevo_estado}.", "success")
    destino = redirect_to if redirect_to.startswith("/") else f"/ordenes/{orden_id}"
    return RedirectResponse(destino, status_code=303)


@router.post("/ordenes/{orden_id}/abono")
def ordenes_registrar_abono(
    orden_id: int, request: Request,
    monto: str = Form(...), forma_pago: str = Form("Efectivo"), observacion: str = Form(""), referencia: str = Form(""),
    banco_id: str = Form(""),
    mx_efectivo: str = Form(""), mx_tarjeta: str = Form(""), mx_banco_tarjeta: str = Form(""),
    mx_transferencia: str = Form(""), mx_banco_transferencia: str = Form(""), mx_ref_transferencia: str = Form(""),
    db: Session = Depends(get_db), usuario=Depends(login_required),
):
    orden = db.get(OrdenServicio, orden_id)
    if not orden:
        return RedirectResponse("/ordenes", status_code=303)
    if forma_pago == FORMA_MIXTO:
        mensaje_caja = verificar_caja(db, orden.area)
        if mensaje_caja:
            flash(request, mensaje_caja, "error")
            return RedirectResponse(f"/ordenes/{orden_id}", status_code=303)
        try:
            partes = leer_partes(efectivo=mx_efectivo, tarjeta=mx_tarjeta, banco_tarjeta=mx_banco_tarjeta,
                                 transferencia=mx_transferencia, banco_transferencia=mx_banco_transferencia,
                                 ref_transferencia=mx_ref_transferencia)
            bloquear_orden_para_cobro(db, orden)
            if total_partes(partes) > to_decimal(orden.saldo or 0):
                raise ValueError(f"El abono (L {total_partes(partes):,.2f}) es mayor que el saldo de la orden (L {to_decimal(orden.saldo):,.2f}).")
            aplicar_partes_abono(db, orden, partes, observacion, usuario["nombre_completo"])
        except (ValueError, InvalidOperation) as e:
            db.rollback()
            flash(request, str(e), "error")
            return RedirectResponse(f"/ordenes/{orden_id}", status_code=303)
        db.commit()
        ef = next((p["monto"] for p in partes if p["forma"] == "Efectivo"), Decimal("0.00"))
        flash(request, f"Abono mixto de L {total_partes(partes):,.2f} registrado ({texto_partes(partes)}). "
                       f"A la caja entran L {ef:,.2f} en efectivo; lo demás, al banco.", "success")
        return RedirectResponse(f"/ordenes/{orden_id}", status_code=303)
    if referencia.strip():
        observacion = f"Ref. {referencia.strip()}" + (f" · {observacion.strip()}" if observacion.strip() else "")
    mensaje_caja = verificar_caja(db, orden.area)
    if mensaje_caja:
        flash(request, mensaje_caja, "error")
        return RedirectResponse(f"/ordenes/{orden_id}", status_code=303)
    try:
        monto_validado = _aplicar_abono(db, orden, monto, forma_pago, observacion, usuario["nombre_completo"],
                                        banco_si_aplica(db, forma_pago, banco_id))
    except (ValueError, InvalidOperation) as e:
        flash(request, str(e), "error")
        return RedirectResponse(f"/ordenes/{orden_id}", status_code=303)

    db.commit()
    flash(request, f"Abono de {monto_validado} registrado correctamente.", "success")
    return RedirectResponse(f"/ordenes/{orden_id}", status_code=303)


def _agregar_repuesto_a_orden(db: Session, orden: OrdenServicio, producto: Producto, cantidad: int, usuario_nombre: str, precio_override: Optional[Decimal] = None, fecha: Optional[datetime] = None) -> OrdenRepuesto:
    """Descuenta `cantidad` unidades de `producto` y las agrega a `orden`:
    crea la Venta/DetalleVenta (igual que en POS, enlazada a la orden, para
    Inventario/Utilidades), el MovimientoInventario de salida y el registro
    OrdenRepuesto. Ya NO genera un ingreso contable aquí (ver CATEGORIA_
    VENTA_FACTURADA) — agregar un repuesto a una orden no es todavía una
    venta cobrada; el único ingreso de la orden se genera al emitir su
    Factura. No valida existencia disponible (el llamador debe validarla
    antes) ni hace commit ni recalcula la orden. Si se pasa
    `precio_override`, se usa ese precio unitario en vez del precio de
    venta del producto (para permitir ajustar el precio al agregar el
    repuesto a la orden). Si no se pasa, el precio por defecto es el
    precio de venta del producto CON el impuesto (ISV) incluido, porque el
    total de la orden/factura se trata como un monto que ya incluye
    impuesto (ver facturación). Si se pasa `fecha`, la Venta y el
    movimiento de inventario quedan con esa fecha en vez de "ahora" — para
    que un repuesto agregado al crear una orden con fecha pasada no se
    mezcle con las ventas de hoy en Reportes."""
    precio = precio_override if precio_override is not None else aplicar_impuesto(producto.precio_venta, _isv_tasa(db))
    subtotal = (precio * cantidad).quantize(Decimal("0.01"))
    fecha_mov = fecha or datetime.utcnow()

    venta = Venta(
        numero_venta=generar_numero_venta(db), cliente_id=orden.cliente_id, orden_id=orden.id,
        subtotal=subtotal, descuento=Decimal("0.00"), total=subtotal,
        forma_pago=orden.forma_pago or "Efectivo", monto_recibido=subtotal, cambio=Decimal("0.00"),
        usuario_nombre=usuario_nombre, fecha=fecha_mov,
    )
    db.add(venta)
    db.flush()

    db.add(DetalleVenta(venta_id=venta.id, producto_id=producto.id, cantidad=cantidad,
                         precio_unitario=precio, subtotal=subtotal))

    producto.existencia -= cantidad
    db.add(MovimientoInventario(
        producto_id=producto.id, tipo="salida", cantidad=cantidad,
        existencia_resultante=producto.existencia, usuario_nombre=usuario_nombre,
        motivo=f"Orden {orden.numero_orden}", fecha=fecha_mov,
    ))

    orden_repuesto = OrdenRepuesto(
        orden_id=orden.id, producto_id=producto.id, venta_id=venta.id,
        cantidad=cantidad, precio_unitario=precio, subtotal=subtotal,
        usuario_nombre=usuario_nombre,
    )
    db.add(orden_repuesto)
    return orden_repuesto


def _agregar_servicio_a_orden(db: Session, orden: OrdenServicio, servicio: Servicio, cantidad: int, usuario_nombre: str, precio_override: Optional[Decimal] = None, fecha: Optional[datetime] = None) -> OrdenServicioExtra:
    """Agrega un servicio del catálogo (ver app/routers/servicios.py) a la
    orden y guarda una copia del precio y costo del servicio al momento de
    agregarlo (igual que con los repuestos), para que un cambio posterior
    en el catálogo no altere órdenes o facturas ya emitidas. Ya NO genera
    un ingreso contable aquí (ver CATEGORIA_VENTA_FACTURADA) — el único
    ingreso de la orden se genera al emitir su Factura. No hace commit ni
    recalcula la orden; quien llama decide cuándo hacerlo. Si se pasa
    `precio_override`, se usa ese precio en vez del precio de venta del
    catálogo. A diferencia de los repuestos, el precio del servicio NO
    lleva el ajuste de impuesto (se trata igual que la cotización: un
    monto final que ya cobra el taller). `fecha` ya no se usa aquí (antes
    era solo para el ingreso financiero que se quitó); se deja en la firma
    para no tener que tocar quién la llama."""
    precio = precio_override if precio_override is not None else to_decimal(servicio.precio_venta)
    subtotal = (precio * cantidad).quantize(Decimal("0.01"))
    costo_unitario = to_decimal(servicio.costo) if servicio.costo is not None else None

    orden_servicio_extra = OrdenServicioExtra(
        orden_id=orden.id, servicio_id=servicio.id, cantidad=cantidad,
        precio_unitario=precio, costo_unitario=costo_unitario, subtotal=subtotal,
        usuario_nombre=usuario_nombre,
    )
    db.add(orden_servicio_extra)
    return orden_servicio_extra


@router.post("/ordenes/{orden_id}/repuestos")
def ordenes_agregar_repuesto(
    orden_id: int, request: Request,
    producto_id: int = Form(...), cantidad: str = Form("1"), precio: str = Form(""),
    db: Session = Depends(get_db), usuario=Depends(login_required),
):
    """Descuenta un repuesto del inventario y lo agrega a la orden: baja la
    existencia del producto, queda registrado como venta (para reportes y
    contabilidad) y su costo se suma al total de la orden y a la factura
    que se genere a partir de ella."""
    orden = db.get(OrdenServicio, orden_id)
    if not orden:
        return RedirectResponse("/ordenes", status_code=303)

    producto = db.get(Producto, producto_id)
    if not producto:
        flash(request, "Producto no encontrado.", "error")
        return RedirectResponse(f"/ordenes/{orden_id}", status_code=303)

    try:
        cantidad_int = int(cantidad)
    except (TypeError, ValueError):
        cantidad_int = 0
    if cantidad_int <= 0:
        flash(request, "La cantidad debe ser mayor a cero.", "error")
        return RedirectResponse(f"/ordenes/{orden_id}", status_code=303)
    if cantidad_int > producto.existencia:
        flash(request, f"No hay suficiente existencia de '{producto.nombre}' (disponible: {producto.existencia}).", "error")
        return RedirectResponse(f"/ordenes/{orden_id}", status_code=303)

    precio_override = None
    precio_raw = (precio or "").strip()
    if precio_raw:
        precio_val = to_decimal(precio_raw)
        if precio_val > 0:
            precio_override = precio_val.quantize(Decimal("0.01"))

    _agregar_repuesto_a_orden(db, orden, producto, cantidad_int, usuario["nombre_completo"], precio_override)
    db.flush()
    db.refresh(orden)
    recalcular_orden(orden)
    db.commit()
    flash(request, f"Repuesto '{producto.nombre}' agregado a la orden y descontado del inventario.", "success")
    return RedirectResponse(f"/ordenes/{orden_id}", status_code=303)


@router.post("/ordenes/{orden_id}/repuestos/{orden_repuesto_id}/eliminar")
def ordenes_quitar_repuesto(
    orden_id: int, orden_repuesto_id: int, request: Request,
    db: Session = Depends(get_db), usuario=Depends(login_required),
):
    """Deshace el agregado de un repuesto a la orden (por ejemplo si se
    agregó por error o con la cantidad equivocada): repone la existencia
    en el inventario dejando su propio movimiento de entrada (para que
    quede registrado el porqué, sin borrar el movimiento de salida
    original), y elimina la venta/detalle asociados (esa venta se creó
    únicamente para representar este repuesto dentro de la orden; no es
    una venta independiente del POS). Ya no genera un movimiento de gasto
    de corrección aquí: desde que agregar un repuesto no genera un ingreso
    (ver CATEGORIA_VENTA_FACTURADA), no hay nada contable que revertir al
    quitarlo. No se permite si la orden ya tiene una factura vigente
    (fiscal o interna, no anulada): su total ya quedó impreso y no se
    actualiza solo."""
    orden = db.get(OrdenServicio, orden_id)
    if not orden:
        flash(request, "Orden no encontrada.", "error")
        return RedirectResponse("/ordenes", status_code=303)

    orden_repuesto = db.get(OrdenRepuesto, orden_repuesto_id)
    if not orden_repuesto or orden_repuesto.orden_id != orden.id:
        flash(request, "Ese repuesto no pertenece a esta orden.", "error")
        return RedirectResponse(f"/ordenes/{orden_id}", status_code=303)

    if any(not f.anulada for f in orden.facturas):
        flash(request, "No se puede quitar un repuesto: esta orden ya tiene una factura vigente. Anúlala primero (un administrador puede hacerlo) antes de modificar los repuestos.", "error")
        return RedirectResponse(f"/ordenes/{orden_id}", status_code=303)

    producto = orden_repuesto.producto
    cantidad = orden_repuesto.cantidad
    nombre_producto = producto.nombre if producto else "(producto ya no existe)"

    if producto:
        producto.existencia += cantidad
        db.add(MovimientoInventario(
            producto_id=producto.id, tipo="entrada", cantidad=cantidad,
            existencia_resultante=producto.existencia, usuario_nombre=usuario["nombre_completo"],
            motivo=f"Se quitó de la Orden {orden.numero_orden} (repuesto agregado por error)",
        ))

    venta = orden_repuesto.venta
    db.delete(orden_repuesto)
    if venta:
        db.delete(venta)  # cascada: sus DetalleVenta (cascade="all,delete-orphan")

    db.flush()
    db.refresh(orden)
    recalcular_orden(orden)
    db.commit()
    flash(request, f"Se quitó '{nombre_producto}' de la orden y se repuso al inventario.", "success")
    return RedirectResponse(f"/ordenes/{orden_id}/editar" if request.query_params.get("volver") == "editar" else f"/ordenes/{orden_id}", status_code=303)


@router.post("/ordenes/{orden_id}/servicios")
def ordenes_agregar_servicio(
    orden_id: int, request: Request,
    nombre: str = Form(...), categoria: str = Form(""), cantidad: str = Form("1"),
    precio_venta: str = Form("0"), costo: str = Form(""),
    db: Session = Depends(get_db), usuario=Depends(login_required),
):
    """Agrega un servicio a la orden por nombre, sin pasos extra: si ya
    existe un servicio con ese nombre en el catálogo (ver Servicio) se
    reutiliza ese (se puede ajustar el precio solo para esta orden); si no
    existe, se crea en el catálogo con el precio y costo escritos aquí, sin
    tener que ir primero a Servicios y luego volver. Queda registrado como
    ingreso (para reportes y contabilidad) y su precio se suma al total de
    la orden y a la factura que se genere a partir de ella."""
    orden = db.get(OrdenServicio, orden_id)
    if not orden:
        return RedirectResponse("/ordenes", status_code=303)

    nombre_limpio = nombre.strip()
    if not nombre_limpio:
        flash(request, "Escribe un nombre para el servicio.", "error")
        return RedirectResponse(f"/ordenes/{orden_id}", status_code=303)

    try:
        cantidad_int = int(cantidad)
    except (TypeError, ValueError):
        cantidad_int = 0
    if cantidad_int <= 0:
        flash(request, "La cantidad debe ser mayor a cero.", "error")
        return RedirectResponse(f"/ordenes/{orden_id}", status_code=303)

    precio_dec = to_decimal(precio_venta or 0)
    if precio_dec < 0:
        flash(request, "El precio de venta no puede ser negativo.", "error")
        return RedirectResponse(f"/ordenes/{orden_id}", status_code=303)

    costo_raw = (costo or "").strip()
    costo_dec = None
    if costo_raw:
        costo_dec = to_decimal(costo_raw)
        if costo_dec < 0:
            flash(request, "El costo no puede ser negativo.", "error")
            return RedirectResponse(f"/ordenes/{orden_id}", status_code=303)

    servicio = db.query(Servicio).filter(Servicio.nombre.ilike(nombre_limpio)).first()
    mensaje_catalogo = ""
    if not servicio:
        servicio = Servicio(
            nombre=nombre_limpio, categoria=categoria.strip(),
            precio_venta=precio_dec, costo=costo_dec, activo=True,
        )
        db.add(servicio)
        db.flush()
        mensaje_catalogo = " y se guardó en el catálogo de Servicios para la próxima vez"

    _agregar_servicio_a_orden(db, orden, servicio, cantidad_int, usuario["nombre_completo"], precio_override=precio_dec)
    db.flush()
    db.refresh(orden)
    recalcular_orden(orden)
    db.commit()
    flash(request, f"Servicio '{servicio.nombre}' agregado a la orden{mensaje_catalogo}.", "success")
    return RedirectResponse(f"/ordenes/{orden_id}", status_code=303)


@router.post("/ordenes/{orden_id}/servicios/{item_id}/eliminar")
def ordenes_quitar_servicio(
    orden_id: int, item_id: int, request: Request,
    db: Session = Depends(get_db), usuario=Depends(login_required),
):
    """Deshace el agregado de un servicio a la orden (por ejemplo si se
    agregó por error). Ya no genera un movimiento de gasto de corrección
    aquí (ver _agregar_servicio_a_orden / ordenes_quitar_repuesto): agregar
    un servicio no genera un ingreso, así que no hay nada contable que
    revertir al quitarlo. No se permite si la orden ya tiene una factura
    vigente (fiscal o interna, no anulada): su total ya quedó impreso y no
    se actualiza solo."""
    orden = db.get(OrdenServicio, orden_id)
    if not orden:
        flash(request, "Orden no encontrada.", "error")
        return RedirectResponse("/ordenes", status_code=303)

    item = db.get(OrdenServicioExtra, item_id)
    if not item or item.orden_id != orden.id:
        flash(request, "Ese servicio no pertenece a esta orden.", "error")
        return RedirectResponse(f"/ordenes/{orden_id}", status_code=303)

    if any(not f.anulada for f in orden.facturas):
        flash(request, "No se puede quitar un servicio: esta orden ya tiene una factura vigente. Anúlala primero (un administrador puede hacerlo) antes de modificar los servicios.", "error")
        return RedirectResponse(f"/ordenes/{orden_id}", status_code=303)

    nombre_servicio = item.servicio.nombre if item.servicio else "(servicio ya no existe)"

    db.delete(item)
    db.flush()
    db.refresh(orden)
    recalcular_orden(orden)
    db.commit()
    flash(request, f"Se quitó '{nombre_servicio}' de la orden.", "success")
    return RedirectResponse(f"/ordenes/{orden_id}/editar" if request.query_params.get("volver") == "editar" else f"/ordenes/{orden_id}", status_code=303)


# NOTA: la orden eliminar() se removió a propósito (ver /ordenes/{orden_id}/anular
# o el cambio de estado a CANCELADO). Eliminar definitivamente una orden dejaba
# huérfanos los MovimientoFinanciero y MovimientoInventario que generó (no tienen
# relación/FK con OrdenServicio, solo se enlazan por el texto de numero_orden), lo
# cual desequilibraba Caja e Inventario sin forma de revertirlo automáticamente.
# De ahora en adelante las órdenes solo se pueden anular (CANCELADO), nunca
# eliminar, para que _revertir_ingresos_orden_cancelada() siempre pueda limpiar
# correctamente lo que generaron.


def _generar_pdf_bytes(db: Session, orden_id: int):
    orden = db.get(OrdenServicio, orden_id)
    cfg = _config(db)
    contexto = construir_contexto_pdf(orden, cfg)
    return orden, generar_pdf_orden(contexto)


@router.get("/ordenes/{orden_id}/pdf")
def ordenes_pdf_ver(orden_id: int, db: Session = Depends(get_db), usuario=Depends(login_required)):
    orden, pdf_bytes = _generar_pdf_bytes(db, orden_id)
    return StreamingResponse(BytesIO(pdf_bytes), media_type="application/pdf",
                              headers={"Content-Disposition": f'inline; filename="{orden.numero_orden}.pdf"'})


@router.get("/ordenes/{orden_id}/pdf/descargar")
def ordenes_pdf_descargar(orden_id: int, db: Session = Depends(get_db), usuario=Depends(login_required)):
    orden, pdf_bytes = _generar_pdf_bytes(db, orden_id)
    return StreamingResponse(BytesIO(pdf_bytes), media_type="application/pdf",
                              headers={"Content-Disposition": f'attachment; filename="{orden.numero_orden}.pdf"'})


@router.get("/ordenes/{orden_id}/pdf/tirilla")
def ordenes_tirilla_ver(orden_id: int, db: Session = Depends(get_db), usuario=Depends(login_required)):
    orden = db.get(OrdenServicio, orden_id)
    cfg = _config(db)
    contexto = construir_contexto_pdf(orden, cfg)
    pdf_bytes = generar_ticket_orden(contexto)
    return StreamingResponse(BytesIO(pdf_bytes), media_type="application/pdf",
                              headers={"Content-Disposition": f'inline; filename="{orden.numero_orden}_tirilla.pdf"'})


@router.get("/ordenes/{orden_id}/pdf/tirilla/descargar")
def ordenes_tirilla_descargar(orden_id: int, db: Session = Depends(get_db), usuario=Depends(login_required)):
    orden = db.get(OrdenServicio, orden_id)
    cfg = _config(db)
    contexto = construir_contexto_pdf(orden, cfg)
    pdf_bytes = generar_ticket_orden(contexto)
    return StreamingResponse(BytesIO(pdf_bytes), media_type="application/pdf",
                              headers={"Content-Disposition": f'attachment; filename="{orden.numero_orden}_tirilla.pdf"'})


@router.get("/ordenes/{orden_id}/whatsapp")
def ordenes_whatsapp(orden_id: int, request: Request, db: Session = Depends(get_db), usuario=Depends(login_required)):
    """Genera el PDF y muestra un enlace de WhatsApp con el resumen (el archivo
    se debe adjuntar manualmente, WhatsApp Web no permite adjuntar por enlace).
    Si la orden está LISTO PARA ENTREGAR, usar este botón cuenta como avisar
    al cliente: se marca como notificada para que no quede pendiente."""
    orden = db.get(OrdenServicio, orden_id)
    mensaje = (
        f"Hola {orden.cliente.nombre if orden.cliente else ''}, aquí está el resumen de tu orden "
        f"{orden.numero_orden}: Estado {orden.estado}, Total L{orden.total}, Saldo pendiente L{orden.saldo}."
    )
    telefono = (orden.cliente.whatsapp or orden.cliente.telefono or "") if orden.cliente else ""
    telefono_limpio = "".join(ch for ch in telefono if ch.isdigit())
    if orden.estado == "LISTO PARA ENTREGAR" and not orden.notificado_listo:
        orden.notificado_listo = True
        orden.fecha_notificado_listo = datetime.utcnow()
        db.commit()
    import urllib.parse
    link = f"https://wa.me/{telefono_limpio}?text={urllib.parse.quote(mensaje)}"
    return RedirectResponse(link, status_code=303)


@router.post("/ordenes/{orden_id}/marcar-avisado")
def ordenes_marcar_avisado(orden_id: int, request: Request, redirect_to: str = Form(""),
                            db: Session = Depends(get_db), usuario=Depends(login_required)):
    """Marca manualmente que ya se avisó al cliente de que el equipo está
    listo (por ejemplo, si se le llamó por teléfono en vez de usar el botón
    de WhatsApp)."""
    orden = db.get(OrdenServicio, orden_id)
    if orden:
        orden.notificado_listo = True
        orden.fecha_notificado_listo = datetime.utcnow()
        db.commit()
        flash(request, "Se marcó al cliente como avisado.", "success")
    destino = redirect_to if redirect_to.startswith("/") else f"/ordenes/{orden_id}"
    return RedirectResponse(destino, status_code=303)
