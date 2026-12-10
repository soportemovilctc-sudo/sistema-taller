"""Módulo de facturación: configuración (interna y fiscal SAR-Honduras),
generación de facturas a partir de órdenes de servicio, listado, PDF
(carta y tirilla 80mm) y anulación."""
from datetime import datetime, date, timedelta
from decimal import Decimal, InvalidOperation
from io import BytesIO

from fastapi import APIRouter, Request, Depends, Form
from fastapi.responses import RedirectResponse, StreamingResponse
from sqlalchemy.orm import Session, joinedload

from app.templates_env import templates
from app.database import get_db
from app.models import (
    Factura, ConfiguracionFacturacion, Configuracion, OrdenServicio, Tecnico, Producto, Servicio,
    MovimientoFinanciero, CATEGORIA_VENTA_FACTURADA, FORMAS_PAGO, Pago, Venta, MovimientoInventario,
)
from app.deps import login_required, roles_required
from app.utils.flash import flash
from app.utils.calculations import to_decimal, aplicar_impuesto, recalcular_orden
from app.utils.numbering import generar_numero_factura, extraer_correlativo_de_rango
from app.utils.pdf import generar_pdf_factura, construir_contexto_pdf_factura
from app.utils.pdf_ticket import generar_ticket_factura
from app.utils.libro_diario import registrar_asiento_para_movimiento, eliminar_asiento_de_movimiento
from app.utils.caja_calculos import CUENTA_CAJA_CHICA, CUENTA_BANCO
from app.utils.turnos_caja import verificar_caja
# Se reutilizan las mismas funciones que ya usan "Repuestos utilizados" y
# "Servicios agregados" al editar una orden, para no duplicar la lógica de
# descontar inventario y registrar la venta (ver ordenes.py). Ya no generan
# el ingreso financiero: ese se genera aquí mismo, una sola vez, al emitir
# la factura (ver CATEGORIA_VENTA_FACTURADA).
from app.routers.ordenes import _agregar_repuesto_a_orden, _agregar_servicio_a_orden, _servicios_disponibles

router = APIRouter()


def get_or_create_cfg_facturacion(db: Session) -> ConfiguracionFacturacion:
    cfg = db.get(ConfiguracionFacturacion, 1)
    if not cfg:
        cfg = ConfiguracionFacturacion(id=1)
        db.add(cfg)
        db.commit()
        db.refresh(cfg)
    return cfg


def _config_general(db: Session) -> Configuracion:
    return db.get(Configuracion, 1)


def facturas_fiscales_restantes(cfg: ConfiguracionFacturacion) -> int | None:
    """Cuántas facturas fiscales quedan disponibles dentro del rango
    autorizado por la SAR. None si aún no hay rango configurado."""
    if not cfg or not cfg.rango_autorizado_fin:
        return None
    limite = extraer_correlativo_de_rango(cfg.rango_autorizado_fin)
    if limite is None:
        return None
    siguiente = (cfg.correlativo_fiscal_actual or 0) + 1
    return max(limite - siguiente + 1, 0)


# ---------------------------------------------------------------------------
# Configuración de facturación
# ---------------------------------------------------------------------------
@router.get("/configuracion/facturacion")
def configuracion_facturacion_index(request: Request, db: Session = Depends(get_db), usuario=Depends(login_required)):
    cfg = get_or_create_cfg_facturacion(db)
    return templates.TemplateResponse("configuracion/facturacion.html", {
        "request": request, "cfg": cfg, "usuario": usuario,
        "restantes_fiscal": facturas_fiscales_restantes(cfg),
    })


@router.post("/configuracion/facturacion")
def configuracion_facturacion_actualizar(
    request: Request,
    tipo_documento_default: str = Form("interno"),
    rtn_taller: str = Form(""),
    razon_social: str = Form(""),
    nombre_comercial: str = Form(""),
    domicilio_fiscal: str = Form(""),
    cai: str = Form(""),
    establecimiento: str = Form("001"),
    punto_emision: str = Form("001"),
    tipo_documento_codigo: str = Form("01"),
    rango_autorizado_inicio: str = Form(""),
    rango_autorizado_fin: str = Form(""),
    fecha_limite_emision: str = Form(""),
    alerta_umbral_fiscal: str = Form("50"),
    correlativo_fiscal_manual: str = Form(""),
    isv_tasa: str = Form("15"),
    comision_tarjeta_pct: str = Form(""),
    servicios_exentos_default: bool = Form(False),
    prefijo_interno: str = Form("REC"),
    texto_legal_fiscal: str = Form(""),
    texto_legal_interno: str = Form(""),
    db: Session = Depends(get_db),
    usuario=Depends(roles_required("admin")),
):
    cfg = get_or_create_cfg_facturacion(db)
    cfg.tipo_documento_default = tipo_documento_default if tipo_documento_default in ("interno", "fiscal") else "interno"
    cfg.rtn_taller = rtn_taller.strip()
    cfg.razon_social = razon_social.strip()
    cfg.nombre_comercial = nombre_comercial.strip()
    cfg.domicilio_fiscal = domicilio_fiscal.strip()
    cfg.cai = cai.strip()
    cfg.establecimiento = establecimiento.strip() or "001"
    cfg.punto_emision = punto_emision.strip() or "001"
    cfg.tipo_documento_codigo = tipo_documento_codigo.strip() or "01"
    cfg.rango_autorizado_inicio = rango_autorizado_inicio.strip()
    cfg.rango_autorizado_fin = rango_autorizado_fin.strip()
    cfg.fecha_limite_emision = datetime.strptime(fecha_limite_emision, "%Y-%m-%d").date() if fecha_limite_emision else None
    try:
        cfg.alerta_umbral_fiscal = max(int(alerta_umbral_fiscal), 1)
    except (ValueError, TypeError):
        cfg.alerta_umbral_fiscal = 50

    # Permite al admin fijar (o corregir) desde qué número fiscal debe
    # continuar el sistema, para hacerlo coincidir con el rango real que
    # entregó la SAR. Campo opcional: si se deja vacío, no se toca el
    # correlativo actual.
    error_correlativo = None
    valor_manual = correlativo_fiscal_manual.strip()
    if valor_manual:
        try:
            nuevo_siguiente = int(valor_manual)
        except (ValueError, TypeError):
            nuevo_siguiente = None
        if nuevo_siguiente is None or nuevo_siguiente < 1:
            error_correlativo = "El número inicial debe ser un número entero mayor a 0."
        else:
            numero_candidato = (
                f"{establecimiento.strip() or '001'}-{punto_emision.strip() or '001'}-"
                f"{tipo_documento_codigo.strip() or '01'}-{str(nuevo_siguiente).zfill(8)}"
            )
            ya_existe = db.query(Factura).filter(Factura.numero_documento == numero_candidato).first()
            if ya_existe:
                error_correlativo = (
                    f"No se pudo ajustar el número: ya existe una factura con el número {numero_candidato}. "
                    "Elige otro número inicial."
                )
            else:
                cfg.correlativo_fiscal_actual = nuevo_siguiente - 1

    try:
        cfg.isv_tasa = to_decimal(isv_tasa or 15)
    except (InvalidOperation, ValueError):
        cfg.isv_tasa = Decimal("15")
    if comision_tarjeta_pct.strip():
        try:
            pct = to_decimal(comision_tarjeta_pct)
            if Decimal("0") <= pct <= Decimal("20"):
                cfg.comision_tarjeta_pct = pct.quantize(Decimal("0.01"))
                if pct > 0 and cfg.comision_tarjeta_desde is None:
                    cfg.comision_tarjeta_desde = datetime.utcnow()  # desde ahora en adelante
        except (InvalidOperation, ValueError):
            pass
    cfg.servicios_exentos_default = bool(servicios_exentos_default)
    cfg.prefijo_interno = (prefijo_interno.strip() or "REC").upper()
    cfg.texto_legal_fiscal = texto_legal_fiscal
    cfg.texto_legal_interno = texto_legal_interno
    db.commit()
    if error_correlativo:
        flash(request, error_correlativo, "error")
    else:
        flash(request, "Configuración de facturación guardada correctamente.", "success")
    return RedirectResponse("/configuracion/facturacion", status_code=303)


# ---------------------------------------------------------------------------
# Generar factura a partir de una orden de servicio
# ---------------------------------------------------------------------------
def _validar_fiscal_disponible(cfg: ConfiguracionFacturacion) -> str | None:
    """Devuelve un mensaje de error si la facturación fiscal no está lista
    para emitir, o None si todo está en orden."""
    if not cfg.cai or not cfg.rtn_taller or not cfg.rango_autorizado_inicio or not cfg.rango_autorizado_fin:
        return ("Antes de emitir una factura fiscal debes completar el CAI, tu RTN y el rango autorizado "
                "en Configuración > Facturación (estos datos te los entrega la SAR).")
    if cfg.fecha_limite_emision and date.today() > cfg.fecha_limite_emision:
        return (f"La fecha límite de emisión de tu CAI ({cfg.fecha_limite_emision.strftime('%d/%m/%Y')}) ya venció. "
                "Solicita un nuevo CAI a la SAR y actualízalo en Configuración > Facturación.")
    limite = extraer_correlativo_de_rango(cfg.rango_autorizado_fin)
    siguiente = (cfg.correlativo_fiscal_actual or 0) + 1
    if limite is not None and siguiente > limite:
        return ("Ya se utilizó todo el rango de facturas autorizado por la SAR para este CAI. "
                "Solicita un nuevo CAI y actualízalo en Configuración > Facturación.")
    return None


def _desglose_pagos_orden(orden: OrdenServicio, total_factura, forma_saldo: str = "Efectivo") -> list[tuple[str, Decimal, int | None]]:
    """Reparte el total de una factura de orden entre Efectivo/Transferencia/
    Tarjeta/Otro (y, con varios bancos, el banco al que entró cada abono)
    según los abonos (Pago.forma_pago, Pago.banco_id) que ya tiene
    registrados esa orden -- para que el ingreso contable se clasifique en
    la cuenta real donde cayó el dinero (ver _crear_ingresos_factura). Si lo
    ya abonado no alcanza el total facturado, la diferencia se suma a la
    forma de pago elegida (Efectivo si no se eligió otra) -- no se inventa
    un método de pago que el cliente nunca eligió."""
    acumulado: dict[tuple, Decimal] = {}
    for p in orden.pagos:
        forma = p.forma_pago if p.forma_pago in FORMAS_PAGO else "Efectivo"
        clave = (forma, None if forma == "Efectivo" else getattr(p, "banco_id", None))
        acumulado[clave] = acumulado.get(clave, Decimal("0.00")) + to_decimal(p.monto)

    suma_pagos = sum(acumulado.values(), Decimal("0.00"))
    faltante = (to_decimal(total_factura) - suma_pagos).quantize(Decimal("0.01"))
    if faltante > 0:
        forma_saldo = forma_saldo if forma_saldo in FORMAS_PAGO else "Efectivo"
        clave = (forma_saldo, None)
        acumulado[clave] = acumulado.get(clave, Decimal("0.00")) + faltante
    elif faltante < 0:
        # Se abonó de más que el total facturado (caso raro, por ejemplo un
        # redondeo): se recorta el excedente del método con mayor monto, para
        # nunca contar como ingreso más de lo que la factura realmente vale.
        clave_mayor = max(acumulado, key=acumulado.get) if acumulado else ("Efectivo", None)
        acumulado[clave_mayor] = acumulado.get(clave_mayor, Decimal("0.00")) + faltante

    return [(forma, monto.quantize(Decimal("0.01")), banco_id) for (forma, banco_id), monto in acumulado.items() if monto > 0]


def _crear_ingresos_factura(
    db: Session, factura: Factura, orden: OrdenServicio, usuario_nombre: str,
    monto_neto_total: Decimal, isv_monto_total: Decimal, forma_saldo: str = "Efectivo",
) -> None:
    """Crea el o los MovimientoFinanciero de ingreso de una factura de orden
    (ver CATEGORIA_VENTA_FACTURADA): uno por cada forma de pago distinta con
    la que se cobró la orden (ver _desglose_pagos_orden), cada uno en su
    cuenta real -- Efectivo va a Caja Chica, Transferencia/Tarjeta/Otro van
    a Banco, porque ese dinero nunca pasó físicamente por la caja. El neto y
    el ISV de cada fila se reparten en la misma proporción que su monto,
    para que el asiento del Libro Diario quede balanceado fila por fila."""
    desglose = _desglose_pagos_orden(orden, factura.total, forma_saldo)
    total_factura = to_decimal(factura.total)
    for forma_pago, monto, banco_id in desglose:
        if total_factura > 0:
            isv_fila = (monto * isv_monto_total / total_factura).quantize(Decimal("0.01"))
        else:
            isv_fila = Decimal("0.00")
        neto_fila = (monto - isv_fila).quantize(Decimal("0.01"))
        cuenta = CUENTA_CAJA_CHICA if forma_pago == "Efectivo" else CUENTA_BANCO
        mov = MovimientoFinanciero(
            tipo="ingreso", categoria=CATEGORIA_VENTA_FACTURADA, monto=monto,
            descripcion=f"Factura {factura.numero_documento} - Orden {orden.numero_orden}",
            usuario_nombre=usuario_nombre, referencia=orden.numero_orden,
            cuenta=cuenta, metodo_pago=forma_pago, banco_id=banco_id if cuenta == CUENTA_BANCO else None,
            fecha=factura.fecha_emision, factura_id=factura.id,
        )
        db.add(mov)
        db.flush()
        registrar_asiento_para_movimiento(db, mov, monto_neto=neto_fila, isv_monto=isv_fila)


def _corregir_formas_abonos(db: Session, orden: OrdenServicio, form, usuario_nombre: str) -> list:
    """Al generar la factura se puede corregir con qué se pagó cada abono
    (por ejemplo se anotó Efectivo pero fue Transferencia). Cambia
    Pago.forma_pago; si el abono es de una caja ya cerrada, se recalcula su
    arqueo y queda anotado. Devuelve la lista de cambios hechos."""
    from app.models import TurnoCaja, TurnoCajaEvento, TURNO_ABIERTO
    cambios, turnos = [], {}
    for p in orden.pagos:
        nueva = (form.get(f"pago_forma_{p.id}") or "").strip()
        actual = p.forma_pago if p.forma_pago in FORMAS_PAGO else "Efectivo"
        if not nueva or nueva not in FORMAS_PAGO or nueva == actual:
            continue
        p.forma_pago = nueva
        if nueva == "Efectivo":
            p.banco_id = None
        nota = f"Forma de pago corregida al facturar: {actual} → {nueva} ({usuario_nombre})"
        p.observacion = f"{p.observacion or ''} · {nota}".strip(" ·")
        cambios.append(f"abono de L {to_decimal(p.monto):,.2f}: {actual} → {nueva}")
        if p.turno_caja_id:
            turnos.setdefault(p.turno_caja_id, []).append(f"L {to_decimal(p.monto):,.2f} {actual} → {nueva}")
    db.flush()
    for turno_id, detalles in turnos.items():
        t = db.get(TurnoCaja, turno_id)
        if t and t.estado != TURNO_ABIERTO:
            from app.routers.turnos_caja import _recalcular_arqueo
            antes_e = to_decimal(t.efectivo_esperado or 0)
            _recalcular_arqueo(db, t)
            db.add(TurnoCajaEvento(turno_id=t.id, accion="edicion", usuario_nombre=usuario_nombre, fecha=datetime.utcnow(),
                                   detalle=(f"Orden {orden.numero_orden}: se corrigió la forma de pago de abonos al facturar ("
                                            + "; ".join(detalles) + f"). Esperado: L {antes_e:,.2f} → L {to_decimal(t.efectivo_esperado):,.2f}")))
    return cambios


def _pagos_por_forma(orden: OrdenServicio) -> list:
    """Lo ya abonado a la orden, agrupado por forma de pago (para mostrarlo al facturar)."""
    tot = {}
    for p in orden.pagos:
        forma = p.forma_pago if p.forma_pago in FORMAS_PAGO else "Efectivo"
        tot[forma] = tot.get(forma, Decimal("0.00")) + to_decimal(p.monto)
    return [(f, m.quantize(Decimal("0.01"))) for f, m in tot.items() if m > 0]


def bloqueo_factura_por_pago(orden: OrdenServicio) -> str | None:
    """La factura de una orden solo se genera cuando el cliente ya pagó
    completo (sus abonos cubren el total). Así la caja siempre cuadra con
    las facturas: el dinero entra a la caja con el abono, nunca con la
    factura. Devuelve el motivo del bloqueo, o None si se puede facturar."""
    total = to_decimal(orden.total or 0)
    saldo = to_decimal(orden.saldo or 0)
    if total <= 0:
        return ("La orden está en L 0.00. Agrega en la orden el servicio o repuesto que se cobró "
                "y registra el pago del cliente; después genera la factura.")
    if saldo > 0:
        return (f"La orden tiene un saldo pendiente de L {saldo:,.2f}. Registra primero el pago del cliente "
                "(abono) en la orden; la factura se genera cuando la orden está pagada completa.")
    if not list(orden.pagos):
        return "La orden no tiene ningún pago registrado. Registra el pago del cliente antes de facturar."
    return None


@router.get("/ordenes/{orden_id}/factura/nueva")
def factura_nueva_form(orden_id: int, request: Request, entregar: int = 0, db: Session = Depends(get_db), usuario=Depends(login_required)):
    orden = db.get(OrdenServicio, orden_id)
    if not orden:
        flash(request, "Orden no encontrada.", "error")
        return RedirectResponse("/ordenes", status_code=303)
    mensaje_caja = verificar_caja(db, orden.area)
    if mensaje_caja:
        flash(request, mensaje_caja, "error")
        return RedirectResponse(f"/ordenes/{orden_id}", status_code=303)
    cfg = get_or_create_cfg_facturacion(db)
    tecnicos = db.query(Tecnico).filter(Tecnico.activo == True).order_by(Tecnico.nombre).all()  # noqa: E712

    # Repuestos disponibles para poder agregar aquí mismo, al generar la
    # factura, el que se haya usado en la reparación (opcional: no todos
    # los equipos llevan un repuesto, algunos solo pasan por diagnóstico).
    tasa_isv = to_decimal(cfg.isv_tasa if cfg.isv_tasa is not None else 15)
    # Al entregar: si falta cobrar, se cobra aquí mismo junto con la factura.
    cobrar_saldo = bool(entregar) and to_decimal(orden.total or 0) > 0 and to_decimal(orden.saldo or 0) > 0
    # Se muestra todo el inventario activo (no solo lo que tiene existencia
    # ahora mismo), igual que en "Nueva orden" y el detalle de la orden.
    productos_disponibles = (
        db.query(Producto)
        .filter(Producto.estado == "activo")
        .order_by(Producto.categoria, Producto.nombre)
        .all()
    )
    for p in productos_disponibles:
        p.precio_con_impuesto = aplicar_impuesto(p.precio_venta, tasa_isv)

    return templates.TemplateResponse("facturacion/nueva.html", {
        "request": request, "orden": orden, "cfg": cfg, "usuario": usuario,
        "error_fiscal": _validar_fiscal_disponible(cfg),
        "tecnicos": tecnicos,
        "productos_disponibles": productos_disponibles, "tasa_isv": tasa_isv,
        "servicios_disponibles": _servicios_disponibles(db),
        "formas_pago": FORMAS_PAGO,
        "pagos_por_forma": _pagos_por_forma(orden),
        "abonos": sorted(orden.pagos, key=lambda p: (p.fecha or datetime.min, p.id)),
        "bloqueo": None if cobrar_saldo else bloqueo_factura_por_pago(orden),
        "entregar": bool(entregar), "cobrar_saldo": cobrar_saldo,
    })


@router.post("/ordenes/{orden_id}/factura/nueva")
async def factura_crear(
    orden_id: int, request: Request,
    tipo: str = Form("interno"), exento: bool = Form(False), tecnico_reparacion_id: str = Form(""),
    repuesto_producto_id: str = Form(""), repuesto_cantidad: str = Form("1"), repuesto_precio: str = Form(""),
    servicio_nombre: str = Form(""), servicio_categoria: str = Form(""),
    servicio_cantidad: str = Form("1"), servicio_precio: str = Form(""), servicio_costo: str = Form(""),
    cliente_rtn: str = Form(""), forma_pago: str = Form("Efectivo"),
    entregar: str = Form(""), cobrar_saldo: str = Form(""), banco_id: str = Form(""), referencia_saldo: str = Form(""),
    mx_efectivo: str = Form(""), mx_tarjeta: str = Form(""), mx_banco_tarjeta: str = Form(""),
    mx_transferencia: str = Form(""), mx_banco_transferencia: str = Form(""), mx_ref_transferencia: str = Form(""),
    db: Session = Depends(get_db), usuario=Depends(login_required),
):
    from app.utils.pago_mixto import FORMA_MIXTO, leer_partes, exigir_total, texto as texto_partes
    es_mixto = forma_pago == FORMA_MIXTO
    if forma_pago not in FORMAS_PAGO:
        forma_pago = "Efectivo"
    # La orden se bloquea (SELECT ... FOR UPDATE en Postgres) hasta terminar:
    # si el botón "Generar factura" se presiona dos veces, la segunda
    # petición espera a que termine la primera en vez de chocar con ella
    # por el mismo número de factura (eso daba "Internal Server Error").
    orden = db.query(OrdenServicio).filter(OrdenServicio.id == orden_id).with_for_update().first()
    if not orden:
        flash(request, "Orden no encontrada.", "error")
        return RedirectResponse("/ordenes", status_code=303)
    reciente = (
        db.query(Factura)
        .filter(
            Factura.orden_id == orden_id, Factura.anulada == False,  # noqa: E712
            Factura.fecha_emision >= datetime.utcnow() - timedelta(minutes=2),
        )
        .order_by(Factura.id.desc())
        .first()
    )
    if reciente:
        db.rollback()
        flash(request, f"La factura {reciente.numero_documento} de esta orden ya se había generado hace un momento (el botón se presionó dos veces). No se creó otra.", "success")
        return RedirectResponse(f"/facturas/{reciente.id}", status_code=303)
    mensaje_caja = verificar_caja(db, orden.area)
    if mensaje_caja:
        flash(request, mensaje_caja, "error")
        return RedirectResponse(f"/ordenes/{orden_id}", status_code=303)
    if tipo not in ("interno", "fiscal"):
        tipo = "interno"

    cambios_abonos = _corregir_formas_abonos(db, orden, await request.form(), usuario["nombre_completo"])

    # El técnico que RECIBIÓ el equipo (orden.tecnico_id) no siempre es
    # quien hizo la reparación, así que se guarda aparte y se puede
    # corregir aquí mismo al momento de facturar.
    orden.tecnico_reparacion_id = int(tecnico_reparacion_id) if tecnico_reparacion_id else None

    # Repuesto usado (opcional): si el equipo llevó un repuesto y todavía
    # no se había registrado en la orden, se agrega aquí mismo antes de
    # calcular el total de la factura (algunos equipos solo se dejan para
    # diagnóstico y no llevan repuesto, por eso este campo no es obligatorio).
    producto_id_raw = (repuesto_producto_id or "").strip()
    if producto_id_raw:
        try:
            producto_id_val = int(producto_id_raw)
        except (TypeError, ValueError):
            producto_id_val = None
        try:
            cantidad_val = int(repuesto_cantidad or "1")
        except (TypeError, ValueError):
            cantidad_val = 0

        if not producto_id_val or cantidad_val <= 0:
            flash(request, "Cantidad inválida para el repuesto seleccionado.", "error")
            return RedirectResponse(f"/ordenes/{orden_id}/factura/nueva", status_code=303)

        producto = db.get(Producto, producto_id_val)
        if not producto:
            flash(request, "El repuesto seleccionado no existe.", "error")
            return RedirectResponse(f"/ordenes/{orden_id}/factura/nueva", status_code=303)
        if cantidad_val > producto.existencia:
            flash(request, f"No hay suficiente existencia de '{producto.nombre}' (disponible: {producto.existencia}).", "error")
            return RedirectResponse(f"/ordenes/{orden_id}/factura/nueva", status_code=303)

        precio_override = None
        precio_raw = (repuesto_precio or "").strip()
        if precio_raw:
            precio_val = to_decimal(precio_raw)
            if precio_val > 0:
                precio_override = precio_val.quantize(Decimal("0.01"))

        _agregar_repuesto_a_orden(db, orden, producto, cantidad_val, usuario["nombre_completo"], precio_override)
        db.flush()
        db.refresh(orden)
        recalcular_orden(orden)
        db.flush()

    # Servicio adicional (opcional): igual que el repuesto de arriba, por si
    # el trabajo llevó un servicio que todavía no se había registrado en la
    # orden. Se busca por nombre en el catálogo (ver Servicio); si no existe
    # todavía, se crea ahí mismo con el precio (y costo, si se escribió).
    servicio_nombre_raw = (servicio_nombre or "").strip()
    if servicio_nombre_raw:
        try:
            servicio_cantidad_val = int(servicio_cantidad or "1")
        except (TypeError, ValueError):
            servicio_cantidad_val = 0
        if servicio_cantidad_val <= 0:
            flash(request, "Cantidad inválida para el servicio.", "error")
            return RedirectResponse(f"/ordenes/{orden_id}/factura/nueva", status_code=303)

        servicio_precio_raw = (servicio_precio or "").strip()
        servicio_precio_dec = to_decimal(servicio_precio_raw) if servicio_precio_raw else to_decimal(0)
        servicio_costo_raw = (servicio_costo or "").strip()
        servicio_costo_dec = to_decimal(servicio_costo_raw) if servicio_costo_raw else None

        servicio = db.query(Servicio).filter(Servicio.nombre.ilike(servicio_nombre_raw)).first()
        if not servicio:
            servicio = Servicio(
                nombre=servicio_nombre_raw, categoria=(servicio_categoria or "").strip(),
                precio_venta=servicio_precio_dec, costo=servicio_costo_dec, activo=True,
            )
            db.add(servicio)
            db.flush()

        _agregar_servicio_a_orden(db, orden, servicio, servicio_cantidad_val, usuario["nombre_completo"], servicio_precio_dec)
        db.flush()
        db.refresh(orden)
        recalcular_orden(orden)
        db.flush()

    db.flush()
    db.expire(orden, ["pagos"])
    recalcular_orden(orden)
    # Entregar: el saldo que falta se cobra aquí mismo, junto con la factura.
    cobro_entrega = None
    if entregar == "1" and cobrar_saldo == "1" and to_decimal(orden.total or 0) > 0 and to_decimal(orden.saldo or 0) > 0:
        if not es_mixto and forma_pago == "Transferencia" and not referencia_saldo.strip():
            db.rollback()
            flash(request, "Escribe el número de referencia de la transferencia.", "error")
            return RedirectResponse(f"/ordenes/{orden_id}/factura/nueva?entregar=1", status_code=303)
        from app.routers.ordenes import _aplicar_abono, aplicar_partes_abono, bloquear_orden_para_cobro
        from app.utils.bancos import banco_si_aplica
        bloquear_orden_para_cobro(db, orden)
        if to_decimal(orden.saldo or 0) <= 0:
            db.rollback()
            flash(request, "No se generó la factura otra vez: esta orden ya se cobró hace un momento (posible doble clic).", "error")
            return RedirectResponse(f"/ordenes/{orden_id}", status_code=303)
        if es_mixto:
            # Pago mixto: un abono por forma, cada uno a su lugar.
            try:
                partes = leer_partes(efectivo=mx_efectivo, tarjeta=mx_tarjeta, banco_tarjeta=mx_banco_tarjeta,
                                     transferencia=mx_transferencia, banco_transferencia=mx_banco_transferencia,
                                     ref_transferencia=mx_ref_transferencia)
                exigir_total(partes, orden.saldo)
            except ValueError as e:
                db.rollback()
                flash(request, "No se generó la factura. " + str(e), "error")
                return RedirectResponse(f"/ordenes/{orden_id}/factura/nueva?entregar=1", status_code=303)
            cobro_entrega = to_decimal(orden.saldo)
            aplicar_partes_abono(db, orden, partes, "Cobrado al entregar y facturar", usuario["nombre_completo"])
            forma_pago = "mixto (" + texto_partes(partes) + ")"
        else:
            obs = "Cobrado al entregar y facturar" + (f" · Ref. {referencia_saldo.strip()}" if referencia_saldo.strip() else "")
            cobro_entrega = _aplicar_abono(db, orden, orden.saldo, forma_pago, obs, usuario["nombre_completo"],
                                           banco_si_aplica(db, forma_pago, banco_id))
        db.flush()
        db.expire(orden, ["pagos"])
        recalcular_orden(orden)
    bloqueo = bloqueo_factura_por_pago(orden)
    if bloqueo:
        # Nada de lo que se mandó en este formulario se guarda.
        db.rollback()
        flash(request, "No se generó la factura. " + bloqueo, "error")
        return RedirectResponse(f"/ordenes/{orden_id}", status_code=303)

    cfg = get_or_create_cfg_facturacion(db)
    cfg_general = _config_general(db)

    if tipo == "fiscal":
        error = _validar_fiscal_disponible(cfg)
        if error:
            flash(request, error, "error")
            return RedirectResponse(f"/ordenes/{orden_id}/factura/nueva", status_code=303)

    total = to_decimal(orden.total)
    tasa = to_decimal(cfg.isv_tasa or 0)
    if exento or tasa <= 0:
        importe_exento, importe_gravado, isv_monto = total, Decimal("0.00"), Decimal("0.00")
    else:
        importe_gravado = (total / (1 + tasa / Decimal(100))).quantize(Decimal("0.01"))
        isv_monto = (total - importe_gravado).quantize(Decimal("0.01"))
        importe_exento = Decimal("0.00")

    numero_documento, correlativo = generar_numero_factura(cfg, tipo)

    # El RTN se puede escribir o corregir aquí mismo al momento de facturar
    # (antes solo se podía editar yendo al registro del Cliente aparte). Si
    # la orden tiene cliente, se guarda también en su ficha para que quede
    # disponible la próxima vez que se le facture.
    cliente_rtn_final = (cliente_rtn or "").strip()
    if cliente_rtn_final.lower() == "none":  # el formulario viejo mandaba el texto "None"
        cliente_rtn_final = ""
    if orden.cliente and cliente_rtn_final != (orden.cliente.rtn or ""):
        orden.cliente.rtn = cliente_rtn_final

    factura = Factura(
        orden_id=orden.id,
        tipo=tipo,
        numero_documento=numero_documento,
        correlativo=correlativo,
        cai_usado=cfg.cai if tipo == "fiscal" else None,
        rango_autorizado_inicio=cfg.rango_autorizado_inicio if tipo == "fiscal" else None,
        rango_autorizado_fin=cfg.rango_autorizado_fin if tipo == "fiscal" else None,
        fecha_limite_emision=cfg.fecha_limite_emision if tipo == "fiscal" else None,
        rtn_emisor=cfg.rtn_taller if tipo == "fiscal" else None,
        razon_social_emisor=(cfg.razon_social or cfg.nombre_comercial) if tipo == "fiscal" else None,
        cliente_nombre=orden.cliente.nombre if orden.cliente else "Consumidor final",
        cliente_rtn=cliente_rtn_final,
        cliente_direccion=(orden.cliente.direccion or "") if orden.cliente else "",
        fecha_emision=datetime.utcnow(),
        subtotal=total,
        descuento=Decimal("0.00"),
        importe_exento=importe_exento,
        importe_gravado=importe_gravado,
        isv_tasa=tasa,
        isv_monto=isv_monto,
        total=total,
        usuario_nombre=usuario["nombre_completo"],
    )
    db.add(factura)
    db.flush()
    db.refresh(factura)

    # Único momento en que una orden genera un ingreso contable: antes se
    # generaba (y se contaba dos veces) al agregar el repuesto/servicio y
    # otra vez al cobrarlo; ahora solo se genera aquí, al emitir la
    # factura (ver CATEGORIA_VENTA_FACTURADA). Se crea un ingreso por cada
    # forma de pago distinta con que se cobró la orden, cada uno en su
    # cuenta real (Caja Chica o Banco) -- ver _crear_ingresos_factura.
    _crear_ingresos_factura(
        db, factura, orden, usuario["nombre_completo"],
        monto_neto_total=(total - isv_monto), isv_monto_total=isv_monto, forma_saldo=forma_pago if forma_pago in FORMAS_PAGO else "Efectivo",
    )

    entregada = False
    if entregar == "1" and orden.estado != "ENTREGADO":
        from app.routers.ordenes import _aplicar_cambio_estado
        _aplicar_cambio_estado(db, orden, "ENTREGADO", f"Entregado al generar la factura {numero_documento}", usuario["nombre_completo"])
        entregada = True
    db.commit()
    db.refresh(factura)
    flash(request, f"Factura {factura.numero_documento} generada correctamente."
          + (f" Se cobró L {cobro_entrega:,.2f} en {forma_pago}." if cobro_entrega else "")
          + (f" La orden {orden.numero_orden} quedó ENTREGADA." if entregada else "")
          + (" Forma de pago corregida: " + "; ".join(cambios_abonos) + "." if cambios_abonos else ""), "success")
    return RedirectResponse(f"/facturas/{factura.id}", status_code=303)


# ---------------------------------------------------------------------------
# Listado y detalle
# ---------------------------------------------------------------------------
def _parse_fecha(valor, default=None):
    if not valor:
        return default
    try:
        return datetime.strptime(valor, "%Y-%m-%d")
    except ValueError:
        return default


# Orden fijo en que se muestran los totales por forma de pago en el
# resumen de Facturas (las formas "reales" primero, en el mismo orden que
# en Órdenes/Ventas, y al final los dos casos especiales derivados).
ORDEN_RESUMEN_FORMAS_PAGO = FORMAS_PAGO + ["Mixto"]


def _forma_pago_factura(factura: Factura) -> str:
    """Determina la forma de pago a mostrar para una factura, sin agregar
    ninguna columna nueva en la base de datos:
      - Facturas de POS (venta_id): se toma directo de Venta.forma_pago.
      - Facturas de orden (orden_id): se deriva de los abonos (Pago.forma_pago)
        ya registrados en esa orden -- puede no haber ninguno todavía, uno
        solo, o varios con métodos distintos (pago mixto)."""
    if factura.venta_id and factura.venta:
        return factura.venta.forma_pago or "Efectivo"
    # Lo más fiel: cómo quedaron registrados los ingresos de esta factura
    # (una fila por forma de pago, ver _crear_ingresos_factura). Así una
    # factura emitida sin abonos previos muestra Efectivo, que es como se
    # contó, en vez de «Sin especificar».
    formas = {m.metodo_pago for m in getattr(factura, "_movs_cache", []) if m.metodo_pago}
    if not formas and factura.orden_id and factura.orden:
        formas = {p.forma_pago for p in factura.orden.pagos if p.forma_pago}
    if len(formas) == 1:
        return next(iter(formas))
    if len(formas) > 1:
        return "Mixto"
    return "Efectivo"


@router.get("/facturas")
def facturas_list(
    request: Request, tipo: str = "", desde: str = "", hasta: str = "",
    db: Session = Depends(get_db), usuario=Depends(login_required),
):
    fecha_desde = _parse_fecha(desde)
    fecha_hasta = _parse_fecha(hasta)
    if fecha_hasta:
        fecha_hasta = fecha_hasta.replace(hour=23, minute=59, second=59)

    query = db.query(Factura).options(
        joinedload(Factura.orden).joinedload(OrdenServicio.pagos),
        joinedload(Factura.venta),
    )
    if tipo in ("interno", "fiscal"):
        query = query.filter(Factura.tipo == tipo)
    if fecha_desde:
        query = query.filter(Factura.fecha_emision >= fecha_desde)
    if fecha_hasta:
        query = query.filter(Factura.fecha_emision <= fecha_hasta)
    facturas = query.order_by(Factura.id.desc()).all()

    # Resumen de totales por forma de pago (solo facturas vigentes, para que
    # una factura anulada no infle el total cobrado) + total general.
    resumen = {clave: Decimal("0.00") for clave in ORDEN_RESUMEN_FORMAS_PAGO}
    total_general = Decimal("0.00")
    movs_por_factura = {}
    if facturas:
        for m in db.query(MovimientoFinanciero).filter(MovimientoFinanciero.factura_id.in_([f.id for f in facturas])).all():
            movs_por_factura.setdefault(m.factura_id, []).append(m)
    for f in facturas:
        f._movs_cache = movs_por_factura.get(f.id, [])
        f.forma_pago_mostrar = _forma_pago_factura(f)
        if not f.anulada:
            resumen[f.forma_pago_mostrar] = resumen.get(f.forma_pago_mostrar, Decimal("0.00")) + to_decimal(f.total)
            total_general += to_decimal(f.total)

    return templates.TemplateResponse("facturacion/list.html", {
        "request": request, "facturas": facturas, "usuario": usuario, "tipo": tipo,
        "desde": desde, "hasta": hasta,
        "orden_resumen_formas_pago": ORDEN_RESUMEN_FORMAS_PAGO,
        "resumen_formas_pago": resumen, "total_general": total_general,
    })



# ---------------------------------------------------------------------------
# Anular / restaurar el cobro de una factura (además del documento)
# ---------------------------------------------------------------------------
def _otra_factura_vigente(db: Session, factura: Factura):
    if factura.orden_id:
        return db.query(Factura).filter(Factura.orden_id == factura.orden_id, Factura.id != factura.id,
                                        Factura.anulada == False).first()  # noqa: E712
    if factura.venta_id:
        return db.query(Factura).filter(Factura.venta_id == factura.venta_id, Factura.id != factura.id,
                                        Factura.anulada == False).first()  # noqa: E712
    return None


def _movs_venta_pos(db: Session, venta: Venta, excluidos: bool):
    return db.query(MovimientoFinanciero).filter(
        MovimientoFinanciero.categoria == "Venta POS", MovimientoFinanciero.referencia == venta.numero_venta,
        MovimientoFinanciero.excluir_de_contabilidad == excluidos).all()


def cobro_de_factura(db: Session, factura: Factura) -> dict:
    """Qué cobro (dinero) está detrás de la factura: los abonos vigentes de
    su orden, o la venta del Punto de Venta. activo=False si ya se anuló."""
    if factura.orden_id and factura.orden:
        pagos = list(factura.orden.pagos)
        return {"tipo": "orden", "activo": bool(pagos), "total": sum((to_decimal(p.monto) for p in pagos), Decimal("0.00")),
                "detalle": [f"{p.forma_pago or 'Efectivo'} {to_decimal(p.monto):,.2f}" for p in pagos]}
    if factura.venta_id and factura.venta:
        v = factura.venta
        return {"tipo": "venta", "activo": not v.anulada, "total": to_decimal(v.total or 0),
                "detalle": [f"Venta {v.numero_venta} · {v.forma_pago or 'Efectivo'}"]}
    return {"tipo": "", "activo": False, "total": Decimal("0.00"), "detalle": []}


def _recalcular_turnos(db: Session, turnos: dict, usuario_nombre: str, texto: str):
    from app.models import TurnoCaja, TurnoCajaEvento, TURNO_ABIERTO
    db.flush()
    for turno_id, monto in turnos.items():
        t = db.get(TurnoCaja, turno_id)
        if t and t.estado != TURNO_ABIERTO:
            from app.routers.turnos_caja import _recalcular_arqueo
            antes_e = to_decimal(t.efectivo_esperado or 0)
            _recalcular_arqueo(db, t)
            db.add(TurnoCajaEvento(turno_id=t.id, accion="edicion", usuario_nombre=usuario_nombre, fecha=datetime.utcnow(),
                                   detalle=(f"{texto} (L {monto:,.2f}). Esperado: L {antes_e:,.2f} → L {to_decimal(t.efectivo_esperado):,.2f}")))


def anular_cobro_factura(db: Session, factura: Factura, usuario_nombre: str) -> tuple:
    """El cobro de la factura deja de contar en Caja, Inicio, reportes y
    contabilidad (se anula, nunca se borra). Orden: sus abonos vigentes.
    Venta del POS: la venta y su ingreso, y los productos regresan al
    inventario. Devuelve (error | None, mensaje). No hace commit."""
    otra = _otra_factura_vigente(db, factura)
    if otra:
        return (f"No se puede: el cobro también es de la factura vigente {otra.numero_documento}. "
                "Anula esa primero si es la que está de más."), ""
    turnos, ahora = {}, datetime.utcnow()
    nota = f"ANULADO con la factura {factura.numero_documento} por {usuario_nombre}"
    if factura.orden_id and factura.orden:
        orden = factura.orden
        pagos = list(orden.pagos)
        if not pagos:
            return "Esta factura ya no tiene cobros que anular.", ""
        total = Decimal("0.00")
        for p in pagos:
            p.anulado, p.anulado_factura_id = True, factura.id
            p.observacion = f"{p.observacion or ''} · {nota}".strip(" ·")
            total += to_decimal(p.monto)
            if p.turno_caja_id:
                turnos[p.turno_caja_id] = turnos.get(p.turno_caja_id, Decimal("0")) + to_decimal(p.monto)
        db.flush()
        db.expire(orden, ["pagos"])
        recalcular_orden(orden)
        _recalcular_turnos(db, turnos, usuario_nombre, f"Se anuló el cobro de la factura {factura.numero_documento} (orden {orden.numero_orden})")
        return None, f"También se anuló su cobro: {len(pagos)} abono(s) por L {total:,.2f} ya no cuentan. La orden {orden.numero_orden} quedó con saldo L {to_decimal(orden.saldo):,.2f}."
    if factura.venta_id and factura.venta:
        v = factura.venta
        if v.anulada:
            return "La venta de este recibo ya estaba anulada.", ""
        v.anulada = True
        for m in _movs_venta_pos(db, v, False):
            m.excluir_de_contabilidad = True
            m.descripcion = f"{m.descripcion or ''} ({nota})".strip()
            eliminar_asiento_de_movimiento(db, m.id)
            if m.turno_caja_id:
                turnos[m.turno_caja_id] = turnos.get(m.turno_caja_id, Decimal("0")) + to_decimal(m.monto)
        for d in v.detalles:
            prod = db.get(Producto, d.producto_id)
            if not prod:
                continue
            antes = prod.existencia or 0
            prod.existencia = antes + d.cantidad
            db.add(MovimientoInventario(producto_id=prod.id, tipo="entrada", cantidad=d.cantidad, existencia_anterior=antes,
                                        existencia_resultante=prod.existencia, costo_unitario=prod.costo, usuario_nombre=usuario_nombre,
                                        motivo=f"Anulación de la venta {v.numero_venta} (recibo {factura.numero_documento})", fecha=ahora))
        _recalcular_turnos(db, turnos, usuario_nombre, f"Se anuló la venta {v.numero_venta} (recibo {factura.numero_documento})")
        return None, f"También se anuló la venta {v.numero_venta} por L {to_decimal(v.total):,.2f}: ya no cuenta y los productos regresaron al inventario."
    return "Esta factura no tiene un cobro asociado.", ""


def restaurar_cobro_factura(db: Session, factura: Factura, usuario_nombre: str) -> tuple:
    """Al desanular: si su cobro se había anulado con ella, vuelve a contar."""
    turnos = {}
    if factura.orden_id and factura.orden:
        pagos = db.query(Pago).filter(Pago.anulado_factura_id == factura.id, Pago.anulado == True).all()  # noqa: E712
        if not pagos:
            return None, ""
        for p in pagos:
            p.anulado, p.anulado_factura_id = False, None
            p.observacion = f"{p.observacion or ''} · RESTAURADO al desanular la factura ({usuario_nombre})".strip(" ·")
            if p.turno_caja_id:
                turnos[p.turno_caja_id] = turnos.get(p.turno_caja_id, Decimal("0")) + to_decimal(p.monto)
        db.flush()
        db.expire(factura.orden, ["pagos"])
        recalcular_orden(factura.orden)
        _recalcular_turnos(db, turnos, usuario_nombre, f"Se restauró el cobro de la factura {factura.numero_documento}")
        return None, " Sus abonos volvieron a contar."
    if factura.venta_id and factura.venta and factura.venta.anulada:
        v = factura.venta
        faltan = [f"{db.get(Producto, d.producto_id).nombre}" for d in v.detalles
                  if db.get(Producto, d.producto_id) and (db.get(Producto, d.producto_id).existencia or 0) < d.cantidad]
        if faltan:
            return "No se puede desanular: ya no hay existencia de " + ", ".join(faltan) + " para volver a sacarla.", ""
        v.anulada = False
        total, isv_total = to_decimal(factura.total or 0), to_decimal(factura.isv_monto or 0)
        for m in _movs_venta_pos(db, v, True):
            m.excluir_de_contabilidad = False
            monto = to_decimal(m.monto)
            isv_fila = (monto * isv_total / total).quantize(Decimal("0.01")) if total > 0 else Decimal("0.00")
            eliminar_asiento_de_movimiento(db, m.id)
            registrar_asiento_para_movimiento(db, m, monto_neto=(monto - isv_fila).quantize(Decimal("0.01")), isv_monto=isv_fila)
            if m.turno_caja_id:
                turnos[m.turno_caja_id] = turnos.get(m.turno_caja_id, Decimal("0")) + monto
        for d in v.detalles:
            prod = db.get(Producto, d.producto_id)
            if not prod:
                continue
            antes = prod.existencia or 0
            prod.existencia = antes - d.cantidad
            db.add(MovimientoInventario(producto_id=prod.id, tipo="salida", cantidad=d.cantidad, existencia_anterior=antes,
                                        existencia_resultante=prod.existencia, costo_unitario=prod.costo, usuario_nombre=usuario_nombre,
                                        motivo=f"Venta {v.numero_venta} restaurada al desanular {factura.numero_documento}", fecha=datetime.utcnow()))
        _recalcular_turnos(db, turnos, usuario_nombre, f"Se restauró la venta {v.numero_venta}")
        return None, f" La venta {v.numero_venta} volvió a contar y sus productos salieron otra vez del inventario."
    return None, ""


@router.get("/facturas/{factura_id}")
def facturas_detalle(factura_id: int, request: Request, db: Session = Depends(get_db), usuario=Depends(login_required)):
    factura = db.get(Factura, factura_id)
    if not factura:
        flash(request, "Factura no encontrada.", "error")
        return RedirectResponse("/facturas", status_code=303)
    return templates.TemplateResponse("facturacion/detail.html", {
        "request": request, "factura": factura, "usuario": usuario, "cobro": cobro_de_factura(db, factura),
        "otra_vigente": _otra_factura_vigente(db, factura),
    })


@router.post("/facturas/{factura_id}/anular")
def facturas_anular(
    factura_id: int, request: Request, motivo: str = Form(...), anular_cobro: str = Form(""),
    db: Session = Depends(get_db), usuario=Depends(roles_required("admin")),
):
    factura = db.get(Factura, factura_id)
    if not factura:
        flash(request, "Factura no encontrada.", "error")
        return RedirectResponse("/facturas", status_code=303)
    if factura.anulada:
        flash(request, "Esta factura ya estaba anulada.", "error")
        return RedirectResponse(f"/facturas/{factura_id}", status_code=303)
    factura.anulada = True
    factura.motivo_anulacion = motivo

    # El o los ingresos contables que generó esta factura (ver CATEGORIA_
    # VENTA_FACTURADA) ya no deben contar: se excluyen (nunca se borran)
    # igual que cualquier otro movimiento que deja de ser válido. Puede
    # haber más de uno si la orden se cobró con más de una forma de pago
    # (ver _crear_ingresos_factura: uno por cada forma de pago distinta).
    movs = db.query(MovimientoFinanciero).filter(MovimientoFinanciero.factura_id == factura.id).all()
    for mov in movs:
        mov.excluir_de_contabilidad = True
        eliminar_asiento_de_movimiento(db, mov.id)

    extra = ""
    if anular_cobro == "1":
        db.flush()
        error, extra = anular_cobro_factura(db, factura, usuario["nombre_completo"])
        if error:
            db.rollback()
            flash(request, "No se anuló nada: " + error, "error")
            return RedirectResponse(f"/facturas/{factura_id}", status_code=303)
    db.commit()
    flash(request, f"Factura {factura.numero_documento} anulada. El número de documento no se reutilizará. {extra}".strip(), "success")
    return RedirectResponse(f"/facturas/{factura_id}", status_code=303)


@router.post("/facturas/{factura_id}/anular-cobro")
def facturas_anular_cobro(factura_id: int, request: Request, db: Session = Depends(get_db), usuario=Depends(roles_required("admin"))):
    factura = db.get(Factura, factura_id)
    if not factura:
        flash(request, "Factura no encontrada.", "error")
        return RedirectResponse("/facturas", status_code=303)
    if not factura.anulada:
        flash(request, "Primero anula la factura.", "error")
        return RedirectResponse(f"/facturas/{factura_id}", status_code=303)
    error, mensaje = anular_cobro_factura(db, factura, usuario["nombre_completo"])
    if error:
        db.rollback()
        flash(request, error, "error")
    else:
        db.commit()
        flash(request, mensaje, "success")
    return RedirectResponse(f"/facturas/{factura_id}", status_code=303)


@router.post("/facturas/{factura_id}/desanular")
def facturas_desanular(
    factura_id: int, request: Request, motivo: str = Form(""),
    db: Session = Depends(get_db), usuario=Depends(roles_required("admin")),
):
    """Vuelve a activar una factura anulada por error: sus ingresos vuelven a
    contar en Caja/Banco y se rehacen sus asientos. No se permite si la
    orden o la venta ya tiene otra factura vigente (se cobraría doble)."""
    from app.models import TurnoCaja, TurnoCajaEvento, TURNO_ABIERTO
    factura = db.get(Factura, factura_id)
    if not factura:
        flash(request, "Factura no encontrada.", "error")
        return RedirectResponse("/facturas", status_code=303)
    if not factura.anulada:
        flash(request, "Esta factura no está anulada.", "error")
        return RedirectResponse(f"/facturas/{factura_id}", status_code=303)
    if not motivo.strip():
        flash(request, "Escribe por qué se desanula (por ejemplo: se anuló por error).", "error")
        return RedirectResponse(f"/facturas/{factura_id}", status_code=303)
    otra = None
    if factura.orden_id:
        otra = db.query(Factura).filter(Factura.orden_id == factura.orden_id, Factura.id != factura.id,
                                        Factura.anulada == False).first()  # noqa: E712
    elif factura.venta_id:
        otra = db.query(Factura).filter(Factura.venta_id == factura.venta_id, Factura.id != factura.id,
                                        Factura.anulada == False).first()  # noqa: E712
    if otra:
        flash(request, f"No se puede desanular: ya existe otra factura vigente ({otra.numero_documento}) para lo mismo. "
                       "Anula esa primero si es la que está de más.", "error")
        return RedirectResponse(f"/facturas/{factura_id}", status_code=303)

    error_cobro, extra_cobro = restaurar_cobro_factura(db, factura, usuario["nombre_completo"])
    if error_cobro:
        db.rollback()
        flash(request, error_cobro, "error")
        return RedirectResponse(f"/facturas/{factura_id}", status_code=303)
    ahora = datetime.utcnow()
    factura.anulada = False
    historial = (factura.motivo_anulacion or "").strip()
    factura.motivo_anulacion = (f"{historial} · " if historial else "") + \
        f"Desanulada el {(ahora - timedelta(hours=6)).strftime('%d/%m/%Y %I:%M %p')} por {usuario['nombre_completo']}: {motivo.strip()}"

    movs = db.query(MovimientoFinanciero).filter(MovimientoFinanciero.factura_id == factura.id).all()
    total = to_decimal(factura.total or 0)
    isv_total = to_decimal(factura.isv_monto or 0)
    turnos = {}
    for mov in movs:
        mov.excluir_de_contabilidad = False
        monto = to_decimal(mov.monto or 0)
        isv_fila = (monto * isv_total / total).quantize(Decimal("0.01")) if total > 0 else Decimal("0.00")
        eliminar_asiento_de_movimiento(db, mov.id)
        registrar_asiento_para_movimiento(db, mov, monto_neto=(monto - isv_fila).quantize(Decimal("0.01")), isv_monto=isv_fila)
        if mov.turno_caja_id:
            turnos[mov.turno_caja_id] = turnos.get(mov.turno_caja_id, Decimal("0")) + monto
    db.flush()
    for turno_id, monto in turnos.items():
        t = db.get(TurnoCaja, turno_id)
        if t and t.estado != TURNO_ABIERTO:
            from app.routers.turnos_caja import _recalcular_arqueo
            antes_e = to_decimal(t.efectivo_esperado or 0)
            _recalcular_arqueo(db, t)
            db.add(TurnoCajaEvento(turno_id=t.id, accion="edicion", usuario_nombre=usuario["nombre_completo"], fecha=ahora,
                                   detalle=(f"Se desanuló la factura {factura.numero_documento}: su cobro de L {monto:,.2f} vuelve a contar. "
                                            f"Esperado: L {antes_e:,.2f} → L {to_decimal(t.efectivo_esperado):,.2f}")))
    db.commit()
    flash(request, f"Factura {factura.numero_documento} activada de nuevo: vuelve a contar en Caja, Banco, Libro Diario y reportes.{extra_cobro}", "success")
    return RedirectResponse(f"/facturas/{factura_id}", status_code=303)


# NOTA: facturas_eliminar() se removió a propósito. Eliminar definitivamente
# una factura dejaba huérfanos los movimientos de Caja/Inventario que la orden
# o venta asociada ya había generado (sin relación/FK para poder limpiarlos
# automáticamente). De ahora en adelante las facturas (internas y fiscales)
# solo se pueden anular, nunca eliminar.


# ---------------------------------------------------------------------------
# PDF: carta y tirilla 80mm
# ---------------------------------------------------------------------------
def _contexto_factura(db: Session, factura_id: int):
    factura = db.get(Factura, factura_id)
    cfg = get_or_create_cfg_facturacion(db)
    cfg_general = _config_general(db)
    return factura, construir_contexto_pdf_factura(factura, cfg, cfg_general)


@router.get("/facturas/{factura_id}/pdf")
def facturas_pdf_ver(factura_id: int, db: Session = Depends(get_db), usuario=Depends(login_required)):
    factura, contexto = _contexto_factura(db, factura_id)
    pdf_bytes = generar_pdf_factura(contexto)
    return StreamingResponse(BytesIO(pdf_bytes), media_type="application/pdf",
                              headers={"Content-Disposition": f'inline; filename="{factura.numero_documento}.pdf"'})


@router.get("/facturas/{factura_id}/pdf/descargar")
def facturas_pdf_descargar(factura_id: int, db: Session = Depends(get_db), usuario=Depends(login_required)):
    factura, contexto = _contexto_factura(db, factura_id)
    pdf_bytes = generar_pdf_factura(contexto)
    return StreamingResponse(BytesIO(pdf_bytes), media_type="application/pdf",
                              headers={"Content-Disposition": f'attachment; filename="{factura.numero_documento}.pdf"'})


@router.get("/facturas/{factura_id}/pdf/tirilla")
def facturas_tirilla_ver(factura_id: int, db: Session = Depends(get_db), usuario=Depends(login_required)):
    factura, contexto = _contexto_factura(db, factura_id)
    pdf_bytes = generar_ticket_factura(contexto)
    return StreamingResponse(BytesIO(pdf_bytes), media_type="application/pdf",
                              headers={"Content-Disposition": f'inline; filename="{factura.numero_documento}_tirilla.pdf"'})


@router.get("/facturas/{factura_id}/pdf/tirilla/descargar")
def facturas_tirilla_descargar(factura_id: int, db: Session = Depends(get_db), usuario=Depends(login_required)):
    factura, contexto = _contexto_factura(db, factura_id)
    pdf_bytes = generar_ticket_factura(contexto)
    return StreamingResponse(BytesIO(pdf_bytes), media_type="application/pdf",
                              headers={"Content-Disposition": f'attachment; filename="{factura.numero_documento}_tirilla.pdf"'})
