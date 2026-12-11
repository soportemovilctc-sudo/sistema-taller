"""Smoke test: Celulares y Cómputo separados en el mismo sistema (cajas,
órdenes, inventario, reportes) con bancos, clientes y numeración compartidos."""
import os
import sys
from datetime import datetime, timedelta
from decimal import Decimal

os.environ["DATABASE_URL"] = f"sqlite:///{sys.argv[1]}"
FALLOS = []


def check(nombre, condicion, detalle=""):
    print(f"[{'OK' if condicion else 'FALLO'}] {nombre}" + (f" -- {detalle}" if detalle and not condicion else ""))
    if not condicion:
        FALLOS.append(nombre)


from starlette.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.models import Usuario, Cliente, OrdenServicio, TurnoCaja, Pago, Producto, Configuracion, Tecnico  # noqa: E402
from app.security import hash_password  # noqa: E402
from app.utils.areas import sin_filtro_area  # noqa: E402

TestClient(app).__enter__()
db = SessionLocal()
for u, rol, area in (("ar_admin", "admin", None), ("ar_cel", "vendedor", "celulares"), ("ctc_computo", "vendedor", "computo")):
    db.add(Usuario(username=u, nombre_completo=u, rol=rol, area=area, activo=True, password_hash=hash_password("Clave123!")))
cli = Cliente(nombre="Cliente Areas", telefono="99995555")
db.add(cli)
cfg = db.get(Configuracion, 1)
cfg.caja_obligatoria_desde = datetime.utcnow() - timedelta(days=1)
cfg.nombre_taller = "CTC LA CASA DEL CELULAR"
cfg.nombre_computo = "CENTRO TÉCNICO EN COMPUTACIÓN"
db.commit()
cli_id = cli.id
db.close()


def entrar(u):
    c = TestClient(app)
    c.post("/login", data={"username": u, "password": "Clave123!"}, follow_redirects=False)
    return c


adm, cel, comp = entrar("ar_admin"), entrar("ar_cel"), entrar("ctc_computo")

# Cajas separadas
cel.post("/caja/turnos/abrir", data={"monto_inicial": "100"})
comp.post("/caja/turnos/abrir", data={"monto_inicial": "50"})
d = SessionLocal()
with sin_filtro_area():
    turnos = {t.area: t for t in d.query(TurnoCaja).all()}
d.close()
check("(A) cada área abre su propia caja", set(turnos) == {"celulares", "computo"}, str(turnos))


def nueva_orden(c, tipo, modelo):
    datos = {"cliente_id": str(cli_id), "tipo_equipo": tipo, "marca": "HP", "modelo": modelo, "falla_reportada": "NO ENCIENDE",
             "condicion": ["Rayones"], "cotizacion": "500", "recargo_pct": "0", "forma_pago": "Efectivo",
             "abono_efectivo": "0", "abono_transferencia": "0", "abono_tarjeta": "0", "abono_otro": "0"}
    r = c.post("/ordenes/nueva", data=datos, follow_redirects=False)
    return int(r.headers["location"].rstrip("/").split("/")[-1])


o_comp = nueva_orden(comp, "Laptop", "Pavilion")
o_cel = nueva_orden(cel, "Celular", "A15")
d = SessionLocal()
with sin_filtro_area():
    oc, ol = d.get(OrdenServicio, o_comp), d.get(OrdenServicio, o_cel)
    check("(B) la orden de Cómputo queda en Cómputo", oc.area == "computo", oc.area)
    check("(B) la de Celulares en Celulares", ol.area == "celulares", ol.area)
    check("(B) numeración de órdenes compartida, sin repetir", oc.numero_orden != ol.numero_orden, f"{oc.numero_orden} {ol.numero_orden}")
d.close()
r = comp.get("/ordenes")
check("(C) Cómputo ve su orden", "Pavilion" in r.text)
check("(C) Cómputo NO ve la de celulares", "A15" not in r.text)
r = cel.get("/ordenes")
check("(C) Celulares NO ve la de cómputo", "Pavilion" not in r.text and "A15" in r.text)
r = comp.get(f"/ordenes/{o_cel}", follow_redirects=True)
check("(C) Cómputo no puede abrir una orden de celulares", "A15" not in r.text)

# Abonos van a la caja de su área
comp.post(f"/ordenes/{o_comp}/abono", data={"monto": "200", "forma_pago": "Efectivo"})
cel.post(f"/ordenes/{o_cel}/abono", data={"monto": "300", "forma_pago": "Efectivo"})
d = SessionLocal()
with sin_filtro_area():
    pagos = d.query(Pago).all()
    por = {p.orden_id: (p.area, p.turno_caja_id) for p in pagos}
d.close()
check("(D) abono de cómputo en la caja de cómputo", por.get(o_comp) == ("computo", turnos["computo"].id), str(por))
check("(D) abono de celulares en la caja de celulares", por.get(o_cel) == ("celulares", turnos["celulares"].id), str(por))
r = comp.get("/caja/turnos")
check("(D) la caja de Cómputo muestra su título", "Cómputo" in r.text)

# Admin: vista Todo / Cómputo / Celulares
r = adm.get("/ordenes")
check("(E) admin en «Todo» ve las dos", "Pavilion" in r.text and "A15" in r.text)
adm.post("/area/vista", data={"vista": "computo"})
r = adm.get("/ordenes")
check("(E) admin en «Cómputo» ve solo cómputo", "Pavilion" in r.text and "A15" not in r.text)
adm.post("/area/vista", data={"vista": "todo"})

# Abono de admin en «Todo» a una orden de cómputo: va a la caja de cómputo
o_comp2 = nueva_orden(adm, "PC", "Optiplex")
d = SessionLocal()
with sin_filtro_area():
    check("(F) admin: una PC creada en «Todo» va a Cómputo", d.get(OrdenServicio, o_comp2).area == "computo")
d.close()
adm.post(f"/ordenes/{o_comp2}/abono", data={"monto": "100", "forma_pago": "Efectivo"})
d = SessionLocal()
with sin_filtro_area():
    p = d.query(Pago).filter(Pago.orden_id == o_comp2).first()
d.close()
check("(F) ese abono va a la caja de cómputo", p is not None and p.turno_caja_id == turnos["computo"].id, str(p and (p.area, p.turno_caja_id)))

# Inventario separado
adm.post("/area/vista", data={"vista": "computo"})
adm.post("/inventario/nuevo", data={"codigo": "SSD-480", "nombre": "Disco SSD 480GB", "costo": "500", "precio_venta": "900", "area": "computo"})
adm.post("/area/vista", data={"vista": "celulares"})
adm.post("/inventario/nuevo", data={"codigo": "PANT-A15", "nombre": "Pantalla A15", "costo": "300", "precio_venta": "700", "area": "celulares"})
r1, r2 = comp.get("/inventario"), cel.get("/inventario")
check("(G) Cómputo ve su producto y no el de celulares", "Disco SSD" in r1.text and "Pantalla A15" not in r1.text)
check("(G) Celulares ve el suyo y no el de cómputo", "Pantalla A15" in r2.text and "Disco SSD" not in r2.text)
r = comp.post("/inventario/nuevo", data={"codigo": "PANT-A15", "nombre": "Repetido", "costo": "1", "precio_venta": "2"}, follow_redirects=True)
check("(G) el código de producto sigue siendo único en las dos áreas", "Ya existe un producto con ese código" in r.text)

# Técnicos por área
adm.post("/area/vista", data={"vista": "todo"})
adm.post("/tecnicos/nuevo", data={"nombre": "Jared Lemus", "area": "computo"})
adm.post("/tecnicos/nuevo", data={"nombre": "Tecnico Cel", "area": "celulares"})
r = comp.get("/ordenes/nueva")
check("(H) Cómputo ve a su técnico al crear orden", "Jared Lemus" in r.text and "Tecnico Cel" not in r.text)

# Reportes / inicio filtrados
r = comp.get("/")
check("(I) el inicio de Cómputo abre bien", r.status_code == 200)
for ruta in ("/reportes", "/caja", "/cxc", "/inventario/reorden", "/facturas", "/compras", "/caja/movimientos", "/estados-financieros"):
    rr = comp.get(ruta)
    check(f"(I) {ruta} abre bien para Cómputo", rr.status_code == 200, str(rr.status_code))
    rr = adm.get(ruta)
    check(f"(I) {ruta} abre bien para el admin", rr.status_code == 200, str(rr.status_code))

# Cierre de caja: el esperado de cómputo no mezcla lo de celulares
comp.post(f"/caja/turnos/{turnos['computo'].id}/cerrar", data={"efectivo_contado": "350"})
d = SessionLocal()
with sin_filtro_area():
    tc = d.get(TurnoCaja, turnos["computo"].id)
    tl = d.get(TurnoCaja, turnos["celulares"].id)
    check("(J) cierre de Cómputo: esperado = 50 + 200 + 100", tc.estado != "abierta" and Decimal(tc.efectivo_esperado or 0) == Decimal("350.00"), str((tc.estado, tc.efectivo_esperado)))
    check("(J) la caja de Celulares sigue abierta", tl.estado == "abierta")
d.close()
# Nombre propio de Cómputo
r1, r2 = comp.get("/"), cel.get("/")
check("(K) Cómputo se llama «Centro Técnico en Computación»", "CENTRO TÉCNICO EN COMPUTACIÓN" in r1.text, r1.text[:200])
check("(K) Celulares conserva su nombre", "CENTRO TÉCNICO EN COMPUTACIÓN" not in r2.text)
r = adm.get(f"/ordenes/{o_comp}/pdf")
check("(K) el PDF de una orden de cómputo sale bien", r.status_code == 200 and r.headers.get("content-type", "").startswith("application/pdf"), str(r.status_code))
adm.post("/configuracion", data={"nombre_taller": "CTC LA CASA DEL CELULAR", "nombre_computo": "CENTRO TÉCNICO EN COMPUTACIÓN", "moneda": "L", "dias_vencido_alerta": "3"})
d = SessionLocal(); cfg = d.get(Configuracion, 1)
check("(K) Configuración guarda los dos nombres", cfg.nombre_celulares == "CTC LA CASA DEL CELULAR" and cfg.nombre_computo == "CENTRO TÉCNICO EN COMPUTACIÓN", f"{cfg.nombre_celulares} / {cfg.nombre_computo}")
d.close()

# Formulario de órdenes de Cómputo sin nada de celulares
r = comp.get("/ordenes/nueva")
check("(L) Cómputo: tipos de computadora", '<option value="Laptop"' in r.text and '<option value="Impresora"' in r.text)
check("(L) Cómputo: sin «Celular» ni «Tablet»", '<option value="Celular"' not in r.text and '<option value="Tablet"' not in r.text)
check("(L) Cómputo: marcas de computadora (HP, DELL)", '<option value="HP">' in r.text and '<option value="DELL">' in r.text)
check("(L) Cómputo: accesorios de computadora, sin «Cobertor» ni «S Pen»", "Cargador" in r.text and "Cobertor" not in r.text and "S Pen" not in r.text)
r = cel.get("/ordenes/nueva")
check("(L) Celulares conserva su lista (Celular, Cobertor)", '<option value="Celular"' in r.text and "Cobertor" in r.text)
check("(L) Celulares no ve marcas solo de cómputo (DELL)", '<option value="DELL">' not in r.text)
r = adm.get("/catalogo")
check("(L) Marcas y modelos abre bien", r.status_code == 200)

# Servicios rápidos por área
comp.post("/servicios-rapidos", data={"nombre": "Activación de Office", "cotizacion": "300", "dias_plazo": "1"})
cel.post("/servicios-rapidos", data={"nombre": "Puerto de carga", "cotizacion": "500", "dias_plazo": "1"})
j1, j2 = comp.get("/servicios-rapidos").json(), cel.get("/servicios-rapidos").json()
n1, n2 = [x["nombre"] for x in j1["servicios"]], [x["nombre"] for x in j2["servicios"]]
check("(M) Cómputo ve solo sus servicios rápidos", n1 == ["Activación de Office"], str(n1))
check("(M) Celulares ve solo los suyos", n2 == ["Puerto de carga"], str(n2))
r = comp.post("/servicios-rapidos", data={"nombre": "Puerto de carga", "cotizacion": "1"})
check("(M) nombre repetido en la otra área no da error 500", r.status_code == 400, str(r.status_code))

# Modelos nuevos se guardan solos al crear la orden
from app.models import ModeloEquipo, MarcaEquipo  # noqa: E402
datos = {"cliente_id": str(cli_id), "tipo_equipo": "Laptop", "marca": "HP", "modelo": "Pavilion 15-eh1000", "falla_reportada": "LENTA",
         "condicion": ["Sin daños visibles"], "cotizacion": "300", "recargo_pct": "0", "forma_pago": "Efectivo",
         "abono_efectivo": "0", "abono_transferencia": "0", "abono_tarjeta": "0", "abono_otro": "0"}
comp.post("/ordenes/nueva", data=datos, follow_redirects=False)
datos2 = dict(datos, marca="Gateway", modelo="NE56R", tipo_equipo="Laptop")
comp.post("/ordenes/nueva", data=datos2, follow_redirects=False)
d = SessionLocal()
mo = d.query(ModeloEquipo).join(MarcaEquipo).filter(MarcaEquipo.nombre == "HP", ModeloEquipo.nombre == "Pavilion 15-eh1000").first()
mg = d.query(MarcaEquipo).filter(MarcaEquipo.nombre == "GATEWAY").first()
check("(N) el modelo nuevo quedó guardado en Cómputo", mo is not None and mo.area == "computo", str(mo and mo.area))
check("(N) la marca nueva también (en Cómputo)", mg is not None and mg.area == "computo" and len(mg.modelos) == 1)
d.close()
r = comp.get("/ordenes/nueva")
check("(N) ya sale en el buscador de Cómputo", "Pavilion 15-eh1000" in r.text and "NE56R" in r.text)
r = cel.get("/ordenes/nueva")
check("(N) no sale en Celulares", "Pavilion 15-eh1000" not in r.text)
comp.post("/ordenes/nueva", data=dict(datos, modelo="pavilion 15-EH1000"), follow_redirects=False)
d = SessionLocal()
n = d.query(ModeloEquipo).join(MarcaEquipo).filter(MarcaEquipo.nombre == "HP", ModeloEquipo.nombre.ilike("pavilion 15-eh1000")).count()
check("(N) no se duplica si se escribe igual con otras mayúsculas", n == 1, str(n))
d.close()

# Cartera de clientes por área
d = SessionLocal()
d.add(Cliente(nombre="SOLO CELULARES", telefono="9911-2233"))
d.commit(); d.close()
r = comp.post("/clientes/rapido", data={"nombre": "ANA COMPUTO", "telefono": "88776655"})
id_ana = r.json()["id"]
r1, r2 = comp.get("/clientes"), cel.get("/clientes")
check("(O) Cómputo ve su cliente nuevo y no el de celulares", "ANA COMPUTO" in r1.text and "SOLO CELULARES" not in r1.text)
check("(O) Celulares no ve el cliente de cómputo", "ANA COMPUTO" not in r2.text and "SOLO CELULARES" in r2.text)
check("(O) el cliente con órdenes en las dos áreas sale en las dos", "Cliente Areas" in r1.text and "Cliente Areas" in r2.text)
r = comp.post("/clientes/rapido", data={"nombre": "Repetido", "telefono": "+504 9911 2233"})
j = r.json()
d = SessionLocal()
with sin_filtro_area():
    n = d.query(Cliente).filter(Cliente.telefono.like("%2233%")).count()
    c = d.query(Cliente).filter(Cliente.nombre == "SOLO CELULARES").first()
d.close()
check("(O) mismo teléfono en la otra área: usa el cliente existente, sin repetir", j.get("ya_existia") and n == 1 and c.area == "ambas", f"{j} n={n} area={c.area}")
r = adm.get("/clientes")
check("(O) admin en «Todo» ve toda la cartera", "ANA COMPUTO" in r.text and "SOLO CELULARES" in r.text)

# Catálogo de servicios por área
comp.post("/servicios/nuevo", data={"nombre": "MANTENIMIENTO CPU", "precio_venta": "1000"})
r1, r2 = comp.get("/servicios"), cel.get("/servicios")
check("(P) el servicio de Cómputo sale en Cómputo y no en Celulares", "MANTENIMIENTO CPU" in r1.text and "MANTENIMIENTO CPU" not in r2.text)

# Permiso «Inventario completo» (ctc_computo)
d = SessionLocal()
u = d.query(Usuario).filter(Usuario.username == "ctc_computo").first(); u.inventario_completo = True; d.commit(); d.close()
comp2 = entrar("ctc_computo")
for ruta in ("/compras", "/compras/nueva", "/ajustes-inventario", "/proveedores", "/inventario/reorden"):
    r = comp2.get(ruta, follow_redirects=False)
    check(f"(Q) Cómputo con inventario completo entra a {ruta}", r.status_code == 200, str(r.status_code))
    r = cel.get(ruta, follow_redirects=False)
    check(f"(Q) la caja de Celulares sin permiso NO entra a {ruta}", r.status_code in (302, 303), str(r.status_code))
r = comp2.get("/inventario")
check("(Q) en Inventario le salen los botones de Compras y Ajustes", 'href="/compras"' in r.text and 'href="/ajustes-inventario"' in r.text)

# Los cambios de permiso se aplican sin cerrar sesión
import time as _t  # noqa: E402
d = SessionLocal()
u = d.query(Usuario).filter(Usuario.username == "ar_cel").first(); u.inventario_completo = True; d.commit(); d.close()
from app.utils import areas as _areas  # noqa: E402
_orig = _t.time
_t.time = lambda: _orig() + 120  # simula que pasó más de un minuto
r = cel.get("/compras", follow_redirects=False)
_t.time = _orig
check("(R) al darle el permiso, Celulares entra a Compras sin cerrar sesión", r.status_code == 200, str(r.status_code))

print()
print("TODO BIEN" if not FALLOS else f"FALLARON {len(FALLOS)}: {FALLOS}")
sys.exit(1 if FALLOS else 0)
