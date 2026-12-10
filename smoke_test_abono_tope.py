"""Smoke test: los abonos de una orden nunca suman más que su total
(doble clic, abono más grande que el saldo, pago mixto)."""
import os
import sys
from decimal import Decimal

os.environ["DATABASE_URL"] = f"sqlite:///{sys.argv[1]}"
FALLOS = []


def check(nombre, condicion, detalle=""):
    print(f"[{'OK' if condicion else 'FALLO'}] {nombre}" + (f" -- {detalle}" if detalle and not condicion else ""))
    if not condicion:
        FALLOS.append(nombre)


from starlette.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402

c = TestClient(app)
c.__enter__()
from app.database import SessionLocal  # noqa: E402
from app.models import Usuario, Cliente, OrdenServicio  # noqa: E402
from app.security import hash_password  # noqa: E402

db = SessionLocal()
db.add(Usuario(username="at_admin", nombre_completo="at_admin", rol="admin", activo=True, password_hash=hash_password("Clave123!")))
cli = Cliente(nombre="Cliente AT", telefono="99994444")
db.add(cli)
db.commit()
cli_id = cli.id
db.close()
c.post("/login", data={"username": "at_admin", "password": "Clave123!"}, follow_redirects=False)


def nueva_orden(modelo):
    datos = {"cliente_id": str(cli_id), "tipo_equipo": "Celular", "marca": "Redmi", "modelo": modelo, "falla_reportada": "PANTALLA",
             "condicion": ["Rayones"], "cotizacion": "300", "recargo_pct": "0", "forma_pago": "Efectivo",
             "abono_efectivo": "0", "abono_transferencia": "0", "abono_tarjeta": "0", "abono_otro": "0"}
    c.post("/ordenes/nueva", data=datos, follow_redirects=False)
    d = SessionLocal(); o = d.query(OrdenServicio).order_by(OrdenServicio.id.desc()).first(); oid = o.id; d.close()
    return oid


def estado(oid):
    d = SessionLocal(); o = d.get(OrdenServicio, oid)
    r = (Decimal(o.total), Decimal(o.abonado or 0), len(o.pagos)); d.close(); return r


o1 = nueva_orden("Redmi 10")
check("orden de L 300", estado(o1)[0] == Decimal("300.00"), str(estado(o1)))
r1 = c.post(f"/ordenes/{o1}/abono", data={"monto": "300", "forma_pago": "Efectivo"}, follow_redirects=True)
r2 = c.post(f"/ordenes/{o1}/abono", data={"monto": "300", "forma_pago": "Efectivo"}, follow_redirects=True)
t, ab, n = estado(o1)
check("(A) el primer abono de 300 entra", n >= 1 and ab >= Decimal("300"), str(estado(o1)))
check("(A) el segundo abono igual (doble clic) NO entra", n == 1 and ab == Decimal("300.00"), str(estado(o1)))
check("(A) avisa que la orden ya está pagada", "ya está pagada" in r2.text)

o2 = nueva_orden("Redmi 11")
r = c.post(f"/ordenes/{o2}/abono", data={"monto": "400", "forma_pago": "Efectivo"}, follow_redirects=True)
check("(B) abono mayor que el total NO entra", estado(o2)[2] == 0, str(estado(o2)))
check("(B) avisa cuánto falta", "más que lo que falta por pagar" in r.text)
c.post(f"/ordenes/{o2}/abono", data={"monto": "100", "forma_pago": "Efectivo"}, follow_redirects=True)
r = c.post(f"/ordenes/{o2}/abono", data={"monto": "250", "forma_pago": "Efectivo"}, follow_redirects=True)
check("(C) 100 + 250 > 300: el segundo NO entra", estado(o2)[1] == Decimal("100.00"), str(estado(o2)))
c.post(f"/ordenes/{o2}/abono", data={"monto": "200", "forma_pago": "Efectivo"}, follow_redirects=True)
check("(C) 100 + 200 = 300 sí entra", estado(o2)[1] == Decimal("300.00"), str(estado(o2)))

o3 = nueva_orden("Redmi 12")
r = c.post(f"/ordenes/{o3}/abono", data={"monto": "0", "forma_pago": "Mixto", "mx_efectivo": "200", "mx_tarjeta": "200"}, follow_redirects=True)
check("(D) pago mixto que pasa del total NO entra", estado(o3)[2] == 0, str(estado(o3)))
# (E) Abono duplicado (sobra) en una orden ya facturada: se puede anular.
from app.models import Pago  # noqa: E402
d = SessionLocal()
dup = Pago(orden_id=o1, monto=Decimal("300.00"), forma_pago="Efectivo", usuario_nombre="x", observacion="duplicado de prueba")
d.add(dup); d.commit(); dup_id = dup.id
from app.utils.calculations import recalcular_orden  # noqa: E402
o = d.get(OrdenServicio, o1); d.refresh(o); recalcular_orden(o); d.commit(); d.close()
rf = c.post(f"/ordenes/{o1}/factura/nueva", data={"tipo": "interno"}, follow_redirects=True)
d = SessionLocal(); from app.models import Factura  # noqa: E402
tiene_factura = d.query(Factura).filter(Factura.orden_id == o1, Factura.anulada == False).count() > 0  # noqa: E712
primer = d.query(Pago).filter(Pago.orden_id == o1, Pago.id != dup_id).first().id; d.close()
r = c.get(f"/ordenes/{o1}")
check("(E) se ve el botón Anular en el abono que sobra", f"/abonos/{dup_id}/anular" in r.text)
r = c.post(f"/ordenes/{o1}/abonos/{dup_id}/anular", data={"motivo": "abono duplicado"}, follow_redirects=True)
check("(E) el abono duplicado se anula", estado(o1)[1] == Decimal("300.00") and estado(o1)[2] == 1, str(estado(o1)))
if tiene_factura:
    r = c.post(f"/ordenes/{o1}/abonos/{primer}/anular", data={"motivo": "prueba"}, follow_redirects=True)
    check("(E) el abono que sí paga la factura NO se puede anular", estado(o1)[1] == Decimal("300.00"), str(estado(o1)))
else:
    print("(E) aviso: no se generó factura en la prueba; se omite la última comprobación")

print()
print("TODO BIEN" if not FALLOS else f"FALLARON {len(FALLOS)}: {FALLOS}")
sys.exit(1 if FALLOS else 0)
