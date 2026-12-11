// Funciones generales de la interfaz: menú móvil y búsqueda global.

// ---------- Efectos de ventana (modales) ----------
// Cierra un modal (su overlay con clase .modal-overlay) respetando el
// efecto de cierre elegido en Apariencia (ver data-efecto-cierre en
// <html>, base.html, y EFECTOS_CIERRE_VENTANA en models.py): agrega una
// clase "cerrando-<efecto>" al .modal-box, espera a que termine la
// animación (o un tiempo de respaldo, por si el navegador no dispara
// animationend) y recién ahí oculta el overlay. Si el efecto es
// "ninguno" (o el modal no tiene .modal-box), oculta de una vez como
// antes de este cambio. Se usa en los 3 modales que ya existían (ver
// orden.js, ordenes/form.html y dashboard.html) para no duplicar esta
// lógica en cada uno.
function cerrarModalConEfecto(overlay) {
  if (!overlay) return;
  var caja = overlay.querySelector(".modal-box");
  var efecto = document.documentElement.getAttribute("data-efecto-cierre") || "escala";
  if (!caja || efecto === "ninguno") {
    overlay.style.display = "none";
    return;
  }
  var clase = "cerrando-" + efecto;
  var yaTermino = false;
  function terminar() {
    if (yaTermino) return;
    yaTermino = true;
    caja.removeEventListener("animationend", terminar);
    caja.classList.remove(clase);
    overlay.style.display = "none";
  }
  caja.classList.add(clase);
  caja.addEventListener("animationend", terminar);
  setTimeout(terminar, 450);
}
window.cerrarModalConEfecto = cerrarModalConEfecto;

document.addEventListener("DOMContentLoaded", function () {
  var toggle = document.getElementById("menuToggle");
  var sidebar = document.getElementById("sidebar");
  if (toggle && sidebar) {
    // Menú lateral en el celular: se cierra tocando fuera, con la X, al
    // deslizarlo a la izquierda, al elegir una opción y con el botón
    // «atrás» del teléfono (no te saca de la página).
    var fondo = document.getElementById("sidebarFondo");
    var cerrarBtn = document.getElementById("sidebarCerrar");
    var esMovil = function () { return window.matchMedia("(max-width: 900px)").matches; };
    var abrirMenu = function () {
      sidebar.classList.add("open");
      document.body.classList.add("menu-abierto");
      if (esMovil() && !(history.state && history.state.menuAbierto)) {
        try { history.pushState({ menuAbierto: true }, ""); } catch (e) {}
      }
    };
    var cerrarMenu = function (desdeAtras) {
      if (!sidebar.classList.contains("open")) return;
      sidebar.classList.remove("open");
      document.body.classList.remove("menu-abierto");
      if (!desdeAtras && history.state && history.state.menuAbierto) {
        try { history.back(); } catch (e) {}
      }
    };
    toggle.addEventListener("click", function () {
      if (sidebar.classList.contains("open")) cerrarMenu(); else abrirMenu();
    });
    if (fondo) fondo.addEventListener("click", function () { cerrarMenu(); });
    if (cerrarBtn) cerrarBtn.addEventListener("click", function () { cerrarMenu(); });
    window.addEventListener("popstate", function () { cerrarMenu(true); });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape") cerrarMenu(); });
    // Al tocar un enlace del menú no queda el «menú abierto» en el
    // historial, así «atrás» regresa a la página anterior.
    sidebar.addEventListener("click", function (e) {
      var a = e.target.closest && e.target.closest("a[href]");
      if (!a || !esMovil() || a.getAttribute("href").charAt(0) === "#") return;
      if (history.state && history.state.menuAbierto) {
        e.preventDefault();
        sidebar.classList.remove("open");
        document.body.classList.remove("menu-abierto");
        // replace: la nueva página toma el lugar del «menú abierto».
        location.replace(a.href);
      }
    });
    // Deslizar a la izquierda para cerrar.
    var x0 = null, y0 = null;
    sidebar.addEventListener("touchstart", function (e) {
      x0 = e.touches[0].clientX; y0 = e.touches[0].clientY;
    }, { passive: true });
    sidebar.addEventListener("touchend", function (e) {
      if (x0 === null) return;
      var dx = e.changedTouches[0].clientX - x0, dy = e.changedTouches[0].clientY - y0;
      if (dx < -60 && Math.abs(dy) < Math.abs(dx)) cerrarMenu();
      x0 = y0 = null;
    }, { passive: true });
    // Al volver a la página con «atrás», el menú no debe aparecer abierto.
    window.addEventListener("pageshow", function () {
      sidebar.classList.remove("open");
      document.body.classList.remove("menu-abierto");
      if (history.state && history.state.menuAbierto) {
        try { history.replaceState(null, ""); } catch (e) {}
      }
    });
  }

  // Botón «Regresar» de la barra de arriba (sobre todo para la app
  // instalada en el celular, que no tiene la flecha del navegador).
  var atras = document.getElementById("btnAtras");
  if (atras) {
    atras.addEventListener("click", function () {
      var mismoSitio = document.referrer && document.referrer.indexOf(location.origin) === 0;
      if (mismoSitio && history.length > 1) history.back();
      else location.href = "/";
    });
  }

  // Cerrar flashes automáticamente
  document.querySelectorAll(".flash").forEach(function (el) {
    setTimeout(function () { el.style.display = "none"; }, 6000);
  });

  // Búsqueda global
  var input = document.getElementById("globalSearch");
  var resultsBox = document.getElementById("searchResults");
  if (input && resultsBox) {
    var timeoutId = null;
    input.addEventListener("input", function () {
      var q = input.value.trim();
      clearTimeout(timeoutId);
      if (q.length < 2) {
        resultsBox.classList.remove("show");
        resultsBox.innerHTML = "";
        return;
      }
      timeoutId = setTimeout(function () {
        fetch("/api/buscar?q=" + encodeURIComponent(q))
          .then(function (r) { return r.json(); })
          .then(function (data) {
            var html = "";
            if (data.ordenes && data.ordenes.length) {
              html += '<div class="grp-title">Órdenes</div>';
              data.ordenes.forEach(function (o) {
                html += '<a href="/ordenes/' + o.id + '"><b>' + o.numero_orden + '</b> · ' + o.cliente + ' · ' + o.equipo + ' · ' + o.estado + '</a>';
              });
            }
            if (data.clientes && data.clientes.length) {
              html += '<div class="grp-title">Clientes</div>';
              data.clientes.forEach(function (c) {
                html += '<a href="/clientes/' + c.id + '">' + c.nombre + ' · ' + (c.telefono || '') + '</a>';
              });
            }
            if (!html) { html = '<div class="grp-title">Sin resultados</div>'; }
            resultsBox.innerHTML = html;
            resultsBox.classList.add("show");
          });
      }, 250);
    });
    document.addEventListener("click", function (e) {
      if (!resultsBox.contains(e.target) && e.target !== input) {
        resultsBox.classList.remove("show");
      }
    });
  }
});

// Buscador con autocompletado para selects largos (clientes, repuestos,
// etc.): convierte cualquier <select class="js-buscar-select"> en un campo
// de texto con sugerencias en vivo (filtra mientras se escribe), sin
// cambiar cómo se envía el formulario: el <select> original sigue
// existiendo (oculto) y es el que se manda con el name/value de siempre
// (cliente_id, producto_id, etc.), con sus atributos data-* intactos
// (p. ej. data-precio) para que el resto del código del formulario siga
// funcionando igual que con un <select> normal.
function normalizarTextoBusqueda(s) {
  return (s || "").toString().toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "");
}

// Inicializa el buscador en UN <select>. Se puede llamar de nuevo para un
// select agregado dinámicamente (p. ej. al clonar una fila de repuestos);
// si ya estaba inicializado, no hace nada.
function inicializarBuscadorSelect(select) {
  if (!select || select.dataset.buscarListo) return;
  select.dataset.buscarListo = "1";

  var wrap = document.createElement("div");
  wrap.className = "buscar-select-wrap";

  var input = document.createElement("input");
  input.type = "text";
  input.className = "buscar-select-input";
  input.setAttribute("autocomplete", "off");
  input.placeholder = select.getAttribute("data-placeholder") || "Escribe para buscar...";

  var lista = document.createElement("div");
  lista.className = "buscar-select-resultados";

  select.parentNode.insertBefore(wrap, select);
  wrap.appendChild(input);
  wrap.appendChild(lista);
  wrap.appendChild(select);
  select.style.display = "none";

  function opciones() {
    return Array.prototype.slice.call(select.options).filter(function (o) { return o.value; });
  }

  function textoDe(valor) {
    var encontrada = null;
    opciones().some(function (o) { if (o.value === valor) { encontrada = o; return true; } return false; });
    return encontrada ? encontrada.textContent : "";
  }

  function sincronizarDesdeSelect() {
    input.value = select.value ? textoDe(select.value) : "";
    input.classList.remove("buscar-select-error");
  }

  function ocultarLista() {
    lista.classList.remove("show");
    lista.innerHTML = "";
  }

  function mostrarResultados(items) {
    if (!items.length) {
      lista.innerHTML = '<div class="buscar-select-vacio">Sin coincidencias</div>';
      lista.classList.add("show");
      return;
    }
    lista.innerHTML = "";
    // data-tarjeta="producto": cada producto en una tarjeta de 2 líneas
    // (código y nombre; abajo la categoría, las unidades que hay y el costo).
    var tarjeta = select.getAttribute("data-tarjeta") === "producto";
    var mon = select.getAttribute("data-moneda") || "L";
    function el(tag, clase, texto) { var x = document.createElement(tag); x.className = clase; x.textContent = texto; return x; }
    items.slice(0, tarjeta ? 50 : 30).forEach(function (op) {
      var item = document.createElement("div");
      item.className = "buscar-select-item";
      if (tarjeta) {
        item.classList.add("bs-prod");
        var l1 = el("div", "bs-l1", "");
        l1.appendChild(el("b", "bs-cod", op.dataset.codigo || ""));
        l1.appendChild(el("span", "bs-nom", op.dataset.nombre || op.textContent));
        var l2 = el("div", "bs-l2", "");
        var cat = (op.dataset.categoria || "").trim();
        if (cat) l2.appendChild(el("span", "bs-cat", cat));
        var hay = parseInt(op.dataset.existencia || "0", 10) || 0;
        l2.appendChild(el("span", "bs-hay" + (hay <= 0 ? " is-cero" : ""), "Hay " + hay));
        var costo = parseFloat(op.dataset.costo || "0") || 0;
        l2.appendChild(el("span", "bs-costo", "Costo " + mon + " " + costo.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })));
        item.appendChild(l1); item.appendChild(l2);
      } else {
        item.textContent = op.textContent;
      }
      item.addEventListener("mousedown", function (e) {
        e.preventDefault();
        select.value = op.value;
        input.value = op.textContent;
        input.classList.remove("buscar-select-error");
        ocultarLista();
        select.dispatchEvent(new Event("change", { bubbles: true }));
      });
      lista.appendChild(item);
    });
    lista.classList.add("show");
  }

  // Cada palabra escrita debe aparecer (en cualquier orden): «pantal a15»
  // encuentra «PANTALLA A15» y «juan perez» encuentra «JUAN CARLOS PEREZ».
  function filtrar(q) {
    if (!q) return opciones();
    var palabras = q.split(/\s+/).filter(Boolean);
    return opciones().filter(function (o) {
      var texto = normalizarTextoBusqueda(o.textContent + " " + (o.dataset.categoria || ""));
      return palabras.every(function (p) { return texto.indexOf(p) !== -1; });
    });
  }

  input.addEventListener("input", function () {
    if (select.value && textoDe(select.value) !== input.value) {
      select.value = "";
    }
    mostrarResultados(filtrar(normalizarTextoBusqueda(input.value.trim())));
  });

  input.addEventListener("focus", function () {
    mostrarResultados(filtrar(normalizarTextoBusqueda(input.value.trim())));
  });

  input.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { ocultarLista(); input.blur(); }
    if (e.key === "Enter") {
      e.preventDefault();
      var primero = lista.querySelector(".buscar-select-item");
      if (primero) primero.dispatchEvent(new Event("mousedown"));
    }
  });

  // Al salir del buscador (otra ventana, otra pestaña, otro campo) NO se
  // borra lo que se escribió: si no se eligió nada, el texto se queda y al
  // volver a tocarlo salen otra vez los mismos resultados.
  input.addEventListener("blur", function () {
    setTimeout(function () {
      if (select.value) sincronizarDesdeSelect();
      ocultarLista();
    }, 150);
  });

  select.addEventListener("change", sincronizarDesdeSelect);

  document.addEventListener("click", function (e) {
    if (!wrap.contains(e.target)) ocultarLista();
  });

  sincronizarDesdeSelect();
}
window.inicializarBuscadorSelect = inicializarBuscadorSelect;

function inicializarBuscadoresSelect() {
  document.querySelectorAll("select.js-buscar-select").forEach(inicializarBuscadorSelect);

  document.querySelectorAll("select.js-buscar-select[required]").forEach(function (select) {
    var form = select.closest("form");
    if (!form || form.dataset.validacionBuscarLista) return;
    form.dataset.validacionBuscarLista = "1";
    form.addEventListener("submit", function (e) {
      var faltantes = Array.prototype.slice.call(form.querySelectorAll("select.js-buscar-select[required]"))
        .filter(function (s) { return !s.value; });
      if (!faltantes.length) return;
      e.preventDefault();
      var faltante = faltantes[0];
      var wrapFaltante = faltante.closest(".buscar-select-wrap");
      var inputFaltante = wrapFaltante ? wrapFaltante.querySelector(".buscar-select-input") : null;
      if (inputFaltante) {
        inputFaltante.classList.add("buscar-select-error");
        inputFaltante.focus();
      }
      alert("Selecciona " + (faltante.getAttribute("data-entidad") || "una opción") + " de la lista antes de continuar.");
    });
  });
}

document.addEventListener("DOMContentLoaded", function () {
  inicializarBuscadoresSelect();
});

function claseBadgeEstado(estado) {
  return "badge badge-" + estado.toLowerCase().replace(/ /g, "-");
}

// Menú "más opciones" de la barra de acciones fija (detalle de orden y
// cualquier otra página que use .action-bar-more).
document.addEventListener("DOMContentLoaded", function () {
  document.querySelectorAll(".action-bar-more > button").forEach(function (btn) {
    var menu = btn.parentElement.querySelector(".action-bar-more-menu");
    if (!menu) return;
    btn.addEventListener("click", function (e) {
      e.stopPropagation();
      menu.classList.toggle("show");
    });
  });
  document.addEventListener("click", function () {
    document.querySelectorAll(".action-bar-more-menu.show").forEach(function (m) { m.classList.remove("show"); });
  });
});


// Mascota del usuario (panda/león/ratón, elegida en Apariencia, disponible
// para cualquier rol): se puede arrastrar a cualquier parte de la pantalla
// con mouse o dedo, y recuerda en localStorage dónde quedó para que siga
// ahí al cambiar de página (el sistema recarga toda la página en cada
// navegación, no es un SPA).
//
// Interacción:
//   - toque/clic CORTO (sin arrastrar)   -> reacción al azar (ver REACCIONES)
//   - toque MANTENIDO (sin arrastrar)    -> abre el globo del asistente (consejo/vencidas al azar)
//   - arrastre                            -> mueve al panda (como antes)
//
// Además de lo anterior, el panda ahora es más "activo": de vez en cuando
// aparece solo (sin que lo toquen) para avisar algo -vencidas, un saludo,
// un consejo-, reacciona cuando se acaba de registrar un pago/orden/factura
// (lee el mensaje flash que ya deja el servidor), muestra un resumen del
// cliente en cuanto se selecciona uno en Nueva Orden/POS, sugiere frases
// ya usadas antes al describir la falla, avisa si el nombre de un cliente
// nuevo se parece a uno que ya existe, y avisa si el precio de un repuesto
// va a quedar por debajo de su costo. Todo con contenido fijo (sin conexión
// a ningún modelo de IA), igual que antes.
function inicializarPandaMascota() {
  var panda = document.getElementById("pandaCajaMascota");
  if (!panda) return;

  var CLAVE_POSICION = "pandaCajaPos";
  var CLAVE_SALUDO_RICHARD = "pandaSaludoRichardFecha";
  var CLAVE_SALUDO_PERSONAL = "pandaSaludoPersonalFecha";
  var UMBRAL_ARRASTRE = 6; // px de movimiento antes de considerarlo arrastre y no un toque
  var UMBRAL_PRESION_LARGA = 480; // ms sostenido sin arrastrar, para abrir el asistente

  // Fecha de HOY según el reloj de la computadora (no UTC: toISOString()
  // convierte a UTC y puede dar el día equivocado según la hora), para que
  // "una vez al día" se calcule con la hora real del usuario.
  function fechaLocalHoy() {
    var d = new Date();
    return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
  }

  // Cada reacción es la lista de ids de los <animate>/<animateTransform>
  // (begin="indefinite" en el SVG de base.html) que hay que disparar
  // juntos para verla completa. Todas exageradas al máximo, con 6
  // reacciones nuevas (baile, estrellas, sorpresa, risa, mareo y confeti)
  // sumadas a las 4 originales.
  var REACCIONES = [
    ["reaccionSaltoAnim", "reaccionEscalaAnim"],
    ["reaccionGiroAnim"],
    ["reaccionGuinoAnim", "reaccionSonrojoIzq", "reaccionSonrojoDer"],
    ["reaccionCorazonMov", "reaccionCorazonOpacidad", "reaccionCorazonMov2", "reaccionCorazonOpacidad2", "reaccionCorazonMov3", "reaccionCorazonOpacidad3"],
    ["reaccionBaileAnim"],
    ["reaccionEstrellaIzq", "reaccionEstrellaDer"],
    ["reaccionSorpresaOjoIzq", "reaccionSorpresaOjoDer"],
    ["reaccionRisaCuerpo", "reaccionRisaBoca"],
    ["reaccionMareoOjoIzq", "reaccionMareoOjoDer", "reaccionMareoOrbita", "reaccionMareoOrbitaOpacidad"],
    ["reaccionConfetiMov1", "reaccionConfetiGiro1", "reaccionConfetiOpacidad1", "reaccionConfetiMov2", "reaccionConfetiGiro2", "reaccionConfetiOpacidad2", "reaccionConfetiMov3", "reaccionConfetiGiro3", "reaccionConfetiOpacidad3"]
  ];

  // La mascota "Robot" tampoco es un SVG dibujado a mano (es una imagen en
  // capas: cuerpo + hélice), así que sus reacciones son clases CSS (ver
  // ".reaccion-*" en style.css) igual que antes lo eran las de
  // "Asistente" -- 9 reacciones genéricas de cuerpo completo (sin las
  // que necesitaban brazos/manos, como "pulgar arriba" o "selfie", que no
  // tienen sentido en una esfera sin extremidades) MÁS "confundido" y
  // "enojado": estas dos no solo mueven el cuerpo, también cambian la
  // cara (ver .robot-capa-confundido/.robot-capa-enojado en style.css),
  // calcadas de las expresiones del GIF que mandó Ricardo.
  var REACCIONES_ROBOT = [
    "reaccion-salto", "reaccion-giro", "reaccion-baile", "reaccion-sorpresa",
    "reaccion-risa", "reaccion-mareo", "reaccion-confeti", "reaccion-corazones",
    "reaccion-celebrar", "reaccion-confundido", "reaccion-enojado"
  ];
  var DURACION_MAX_REACCION_ROBOT = 1700; // ms: la más larga (confundido/enojado) dura 1.7s

  function dispararReaccionRobot() {
    var clase = REACCIONES_ROBOT[Math.floor(Math.random() * REACCIONES_ROBOT.length)];
    // Quita cualquier reacción anterior y fuerza un reflow antes de volver
    // a agregar la clase, para que la animación CSS se pueda repetir aunque
    // toque la misma reacción dos veces seguidas (si no, el navegador no
    // detecta el "cambio" de clase y no la vuelve a reproducir).
    REACCIONES_ROBOT.forEach(function (c) { panda.classList.remove(c); });
    panda.classList.remove("reaccionando");
    void panda.offsetWidth;
    panda.classList.add(clase);
    // "reaccionando" es la clase genérica que style.css usa para mostrar
    // la cara feliz (no puede buscar "reaccion-*" por patrón): va junto
    // con la clase específica de arriba, todo el tiempo que dure.
    panda.classList.add("reaccionando");
    clearTimeout(panda._reaccionTimeout);
    panda._reaccionTimeout = setTimeout(function () {
      panda.classList.remove(clase);
      panda.classList.remove("reaccionando");
    }, DURACION_MAX_REACCION_ROBOT);
  }

  function dispararReaccionAleatoria() {
    if (panda.classList.contains("mascota-3d")) {
      if (window.mascotaFlotante) window.mascotaFlotante.reaccionar();
      return;
    }
    if (panda.dataset.mascota === "robot") {
      dispararReaccionRobot();
      return;
    }
    var elegida = REACCIONES[Math.floor(Math.random() * REACCIONES.length)];
    elegida.forEach(function (id) {
      var el = document.getElementById(id);
      if (el && typeof el.beginElement === "function") {
        try { el.beginElement(); } catch (e) { /* navegador sin soporte SMIL: no pasa nada */ }
      }
    });
  }

  // ---------- Asistente: consejos por página + soluciones + motivación ----------
  // Bastante más variado que antes para que no se sienta repetitivo.

  var ASISTENTE_TIPS = {
    "/": [
      "Desde el Dashboard puedes ver de un vistazo cuántas órdenes están listas para entregar y cuáles llevan más días de la cuenta.",
      "Los números del Dashboard son del día de hoy; para otro rango de fechas usa Reportes.",
      "Si algo se ve raro en un total del Dashboard, revisa que no haya una orden con datos incompletos en Órdenes."
    ],
    "/pos": [
      "En el Punto de Venta puedes buscar un producto por nombre o código en la casilla de arriba antes de agregarlo.",
      "Si el cliente paga combinando efectivo y tarjeta, puedes dividir el pago al finalizar la venta.",
      "El botón \"Finalizar venta\" solo se activa cuando el monto recibido cubre el total.",
      "Puedes vender sin seleccionar cliente (\"Cliente general\") si es una venta rápida de mostrador.",
      "Revisa el cambio antes de entregarlo: el sistema lo calcula solo con el monto recibido."
    ],
    "/ordenes/nueva": [
      "Antes de guardar, revisa que el IMEI o número de serie esté bien escrito: sirve para identificar el equipo después.",
      "Puedes anotar el PIN o patrón del equipo si el cliente lo autoriza; no aparece impreso en el recibo salvo que lo actives.",
      "Marca bien la condición física al recibir: es la mejor prueba si después el cliente reclama un daño que ya traía.",
      "Si el equipo ya trae un repuesto claro que vas a usar, agrégalo aquí mismo y se suma al total de una vez.",
      "¿No aparece la marca o el modelo? Puedes escribirlo manual, o agregarlo en Catálogo para la próxima vez."
    ],
    "/ordenes": [
      "Puedes filtrar las órdenes por estado desde los botones de arriba, o buscar por número de orden, cliente o IMEI.",
      "El filtro \"Vencidas\" te muestra solo las órdenes activas que llevan más días de la cuenta sin entregarse.",
      "Si un cliente pregunta por su equipo, busca por su nombre o teléfono, no hace falta el número de orden."
    ],
    "/clientes": [
      "Busca primero si el cliente ya existe antes de crear uno nuevo, así evitas duplicados.",
      "Entre más completo el teléfono/WhatsApp del cliente, más fácil avisarle cuando su equipo esté listo."
    ],
    "/inventario": [
      "Los productos con existencia igual o menor al mínimo configurado aparecen marcados como stock bajo.",
      "Cada movimiento de inventario queda en el historial del producto: entradas, salidas y ajustes, con quién lo hizo."
    ],
    "/facturas": [
      "Una factura fiscal solo se puede emitir si hay rango de CAI disponible; si no aparece la opción, avísale a un administrador.",
      "Una factura interna se puede anular si hay un error; una fiscal solo la puede anular un administrador."
    ],
    "/catalogo": [
      "Aquí se administran las marcas y modelos que luego aparecen como opciones al crear una orden nueva."
    ],
    "/reportes": [
      "Los reportes se pueden filtrar por fecha para ver solo un día, una semana o el rango que necesites.",
      "El reporte de saldos te muestra de un vistazo qué órdenes todavía deben dinero."
    ]
  };

  var ASISTENTE_SOLUCIONES = [
    "¿Un cliente no aparece en la búsqueda? Puede estar desactivado; pídele a un administrador que lo revise en Clientes.",
    "¿No se genera la factura fiscal? Es posible que se haya agotado el rango de CAI autorizado; un administrador puede actualizarlo en Configuración.",
    "¿Un producto no aparece en el Punto de Venta? Revisa que esté activo y con existencia disponible en Inventario.",
    "¿Te equivocaste de estado en una orden? Puedes corregirlo desde el detalle de la orden; el sistema guarda el historial de cada cambio.",
    "¿No encuentras una orden? Prueba buscar por el IMEI o el número de serie, no solo por el nombre del cliente.",
    "¿La sesión se cerró sola? Por seguridad se cierra tras un tiempo sin actividad; solo inicia sesión de nuevo.",
    "¿Agregaste un repuesto por error a una orden? Desde el detalle de la orden puedes quitarlo y se repone solo al inventario (si todavía no tiene factura).",
    "¿El cliente ya pagó todo y solo falta entregar? Al marcar la orden como ENTREGADO el sistema registra el pago pendiente automáticamente.",
    "¿No cuadra un total? Revisa que el recargo (%) y los repuestos de la orden estén correctos; el total se recalcula solo.",
    "¿Necesitas reimprimir un recibo? Desde Facturas puedes volver a abrir el PDF o la tirilla de cualquier factura ya generada."
  ];

  var ASISTENTE_MOTIVACION = [
    "Un cliente bien atendido siempre vuelve (y trae a otro).",
    "Revisa dos veces el IMEI o número de serie: ahorra dolores de cabeza después.",
    "Explicarle al cliente qué se le va a hacer al equipo, en corto, evita reclamos luego.",
    "Un dato de contacto correcto (teléfono/WhatsApp) vale oro cuando el equipo ya está listo.",
    "Cuenta el efectivo antes de guardarlo, sin prisa; es lo que más dolores de cabeza evita.",
    "¡Vas bien! Cualquier duda, pregúntale a un administrador."
  ];

  var resumenPanda = null; // se llena con /api/panda/resumen

  function consultarResumenPanda() {
    fetch("/api/panda/resumen")
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (data) {
        if (!data) return;
        resumenPanda = data;
      })
      .catch(function () { /* sin conexión momentánea: el panda sigue funcionando sin el aviso */ });
  }

  function mensajeVencidas() {
    if (!resumenPanda || !resumenPanda.vencidas_total) return null;
    var detalle = resumenPanda.vencidas_detalle || [];
    var listado = detalle.slice(0, 3).map(function (o) { return o.numero_orden + " (" + o.dias + " días)"; }).join(", ");
    var n = resumenPanda.vencidas_total;
    return {
      texto: "Tienes " + n + " " + (n === 1 ? "orden activa" : "órdenes activas") +
        " que ya lleva" + (n === 1 ? "" : "n") + " " + resumenPanda.umbral_dias + " días o más sin entregarse" +
        (listado ? ": " + listado : "") + ".",
      alerta: true
    };
  }

  // ---------- Globo del asistente (se crea una sola vez, se reutiliza para
  // el consejo de presión larga Y para los avisos espontáneos/reacciones) ----------

  var EMOJI_MASCOTA = { panda: "🐼", leon: "🦁", raton: "🐭", robot: "🤖" };
  var emojiMascota = EMOJI_MASCOTA[panda.dataset.mascota] || "🐼";

  var globo = document.createElement("div");
  globo.className = "panda-asistente";
  globo.innerHTML =
    '<div class="panda-asistente-header">' +
    '<span>' + emojiMascota + ' Asistente</span>' +
    '<span class="panda-asistente-cerrar" title="Cerrar">✕</span>' +
    '</div>' +
    '<div class="panda-asistente-msg"></div>' +
    '<div class="panda-asistente-accion"></div>' +
    '<div class="panda-asistente-pie">Mantén presionado de nuevo para otro consejo.</div>';
  document.body.appendChild(globo);
  var globoMsg = globo.querySelector(".panda-asistente-msg");
  var globoAccion = globo.querySelector(".panda-asistente-accion");
  var globoPie = globo.querySelector(".panda-asistente-pie");
  globo.querySelector(".panda-asistente-cerrar").addEventListener("click", cerrarAsistente);
  var globoAutoCerrarTimer = null;
  // Dónde estaba el panda antes de caminar hacia algo que quiere señalar
  // (Inventario, Órdenes...), para regresarlo ahí mismo al cerrar el
  // globo, sea por el temporizador o porque lo cerraron a mano.
  var posicionAntesDeCaminar = null;

  function posicionarJuntoAlPanda(el) {
    var tam = panda.getBoundingClientRect();
    // se mide oculto (no con display:none, que da 0x0) para saber su
    // tamaño real antes de decidir de qué lado del panda ponerlo
    el.style.visibility = "hidden";
    el.style.display = "block";
    var elAncho = el.offsetWidth || 260;
    var elAlto = el.offsetHeight || 80;
    el.style.display = "";
    el.style.visibility = "";

    var centroX = tam.left + tam.width / 2;
    var arriba = (tam.top + tam.height / 2) > window.innerHeight / 2;
    var izquierda = centroX > window.innerWidth / 2;

    var x = izquierda ? tam.left - elAncho - 10 : tam.right + 10;
    x = Math.max(8, Math.min(x, window.innerWidth - elAncho - 8));
    var y = arriba ? tam.top - elAlto - 8 : tam.bottom + 8;
    y = Math.max(8, Math.min(y, window.innerHeight - elAlto - 8));

    el.style.left = x + "px";
    el.style.top = y + "px";
  }

  // Muestra el globo con un mensaje. opts.autoCerrar: ms para cerrarlo solo
  // (null = se queda abierto hasta que lo cierren o toquen afuera, como el
  // consejo de presión larga). opts.pie: texto del pie; si no se manda, se
  // usa el de siempre. opts.accion: {etiqueta, url} o {etiqueta, onClick}
  // opcional, un botón para un aviso proactivo que señala algo concreto:
  // con "url" navega a otra pantalla (p. ej. "Ir a Inventario →"); con
  // "onClick" ejecuta una función en la página actual (p. ej. aplicar una
  // sugerencia) y cierra el globo después.
  function mostrarGlobo(msj, opts) {
    opts = opts || {};
    clearTimeout(globoAutoCerrarTimer);
    globoMsg.textContent = msj.texto;
    globoMsg.classList.toggle("es-alerta", !!msj.alerta);
    globoAccion.innerHTML = "";
    if (opts.accion && (opts.accion.url || opts.accion.onClick)) {
      var btnAccion = document.createElement("button");
      btnAccion.type = "button";
      btnAccion.className = "panda-chat-accion-btn";
      btnAccion.textContent = opts.accion.etiqueta || "Ver más →";
      btnAccion.addEventListener("click", function (e) {
        e.stopPropagation();
        if (opts.accion.onClick) {
          opts.accion.onClick();
          cerrarAsistente();
        } else {
          window.location.href = opts.accion.url;
        }
      });
      globoAccion.appendChild(btnAccion);
    }
    globoPie.style.display = opts.pie === false ? "none" : "";
    if (opts.pie && typeof opts.pie === "string") globoPie.textContent = opts.pie;
    posicionarJuntoAlPanda(globo);
    globo.classList.add("mostrar");
    if (opts.autoCerrar) {
      globoAutoCerrarTimer = setTimeout(cerrarAsistente, opts.autoCerrar);
    }
  }

  function cerrarAsistente() {
    clearTimeout(globoAutoCerrarTimer);
    globo.classList.remove("mostrar");
    // Si se acercó caminando a señalar algo, regresa a donde estaba en
    // cuanto se cierra el globo (por tiempo o porque lo cerraron a mano).
    if (posicionAntesDeCaminar) volverPandaACasa();
  }

  document.addEventListener("click", function (e) {
    if (globo.classList.contains("mostrar") && !globo.contains(e.target) && !panda.contains(e.target)) {
      cerrarAsistente();
    }
  });

  // Reacciona (animación al azar) + muestra un mensaje que se cierra solo:
  // para eventos reales (pago, orden creada, factura, etc.), no para el
  // consejo de presión larga.
  function reaccionarConMensaje(texto, opts) {
    opts = opts || {};
    // Si el globo ya está abierto (el usuario está chateando o leyendo un
    // aviso anterior), no lo interrumpe ni le pisa el chat a medio
    // escribir: se queda callado esta vez en vez de estorbar.
    if (globo.classList.contains("mostrar")) return false;
    dispararReaccionAleatoria();
    mostrarGlobo({ texto: texto, alerta: !!opts.alerta }, { autoCerrar: opts.autoCerrar || 6000, pie: false, accion: opts.accion || null });
    return true;
  }

  // Punto de entrada genérico para que OTRAS páginas (por ejemplo orden.js,
  // al detectar que la falla escrita se parece a un servicio rápido
  // guardado) le pidan al panda que reaccione y sugiera algo con un botón
  // de acción propio, sin tener que reimplementar el globo. Devuelve false
  // (y no sugiere nada) si el panda ya está mostrando otra cosa, igual que
  // reaccionarConMensaje.
  window.pandaSugerir = function (texto, etiquetaBoton, onClick) {
    return reaccionarConMensaje(texto, { autoCerrar: 10000, accion: { etiqueta: etiquetaBoton, onClick: onClick } });
  };
  window.pandaReaccionEvento = function (tipo, detalle) {
    if (tipo === "venta") {
      reaccionarConMensaje("¡Venta " + (detalle || "") + " registrada! 🎉", {});
    }
  };

  var ultimoMensaje = null;

  function elegirMensaje() {
    var pool = [];
    var msjVencidas = mensajeVencidas();
    // se agrega dos veces para que no quede opacada entre tantos tips
    if (msjVencidas) pool.push(msjVencidas, msjVencidas);

    var pagina = panda.dataset.pagina || "/";
    var tipsPagina = ASISTENTE_TIPS[pagina] || [];
    tipsPagina.forEach(function (t) { pool.push({ texto: t, alerta: false }); });
    ASISTENTE_SOLUCIONES.forEach(function (t) { pool.push({ texto: t, alerta: false }); });
    ASISTENTE_MOTIVACION.forEach(function (t) { pool.push({ texto: t, alerta: false }); });

    if (!pool.length) {
      pool.push({ texto: "¡Sigue así! Cualquier duda, pregúntale a un administrador.", alerta: false });
    }

    var elegido = pool[Math.floor(Math.random() * pool.length)];
    if (pool.length > 1 && ultimoMensaje && elegido.texto === ultimoMensaje.texto) {
      elegido = pool[Math.floor(Math.random() * pool.length)];
    }
    ultimoMensaje = elegido;
    return elegido;
  }

  function abrirAsistente() {
    mostrarGlobo(elegirMensaje(), { autoCerrar: null });
  }

  // ---------- Aparece solo de vez en cuando (vencidas, saludo del día, o un
  // consejo), sin quedarse fijo en pantalla como antes ----------

  function saludoRichardSiToca() {
    var hoy = fechaLocalHoy();
    var ultimaFecha = null;
    try { ultimaFecha = localStorage.getItem(CLAVE_SALUDO_RICHARD); } catch (e) { ultimaFecha = null; }
    if (ultimaFecha === hoy) return false;
    // Solo se marca como "ya saludado hoy" si de verdad se alcanzó a
    // mostrar (reaccionarConMensaje no interrumpe un chat abierto); si no
    // se mostró, queda pendiente para la próxima página que visite hoy
    // mismo, en vez de perderse el día completo.
    if (!reaccionarConMensaje("Richard te manda saludos 👋 ¡Que tengas un excelente día!", { autoCerrar: 7000 })) return false;
    try { localStorage.setItem(CLAVE_SALUDO_RICHARD, hoy); } catch (e) { /* sin almacenamiento: se podría repetir, no pasa nada grave */ }
    return true;
  }

  // Saludo personalizado: al abrir el sistema (una vez al día, no en cada
  // página que visite), saluda por nombre y según la hora de la
  // computadora del usuario, no la del servidor (cada quien puede estar en
  // otra zona horaria, y da igual: lo que importa es lo que el usuario ve
  // en su propio reloj). No depende de mensajesProactivosDisponibles ni
  // de la probabilidad de pensamientoEspontaneo: se dispara solo, siempre,
  // al iniciar, para que de verdad "salude cada vez que abren el sistema".
  function saludoPersonalizado() {
    var hoy = fechaLocalHoy();
    var ultimaFecha = null;
    try { ultimaFecha = localStorage.getItem(CLAVE_SALUDO_PERSONAL); } catch (e) { ultimaFecha = null; }
    if (ultimaFecha === hoy) return false;

    var hora = new Date().getHours();
    var saludo = hora < 12 ? "Buenos días" : hora < 19 ? "Buenas tardes" : "Buenas noches";
    var nombreCompleto = (panda.dataset.usuario || "").trim();
    var primerNombre = nombreCompleto ? nombreCompleto.split(/\s+/)[0] : "";
    var texto = saludo + (primerNombre ? ", " + primerNombre : "") + ". ¡Qué bueno verte! 👋";
    // Igual que con el saludo de Richard: solo cuenta como "ya saludado
    // hoy" si en verdad se mostró (por si el usuario ya tenía el chat
    // abierto en cuanto cargó la página), para no perder el saludo del
    // día entero por esa coincidencia.
    if (!reaccionarConMensaje(texto, { autoCerrar: 7000 })) return false;
    try { localStorage.setItem(CLAVE_SALUDO_PERSONAL, hoy); } catch (e) { /* sin almacenamiento: se podría repetir, no pasa nada grave */ }
    return true;
  }

  // Recordatorios proactivos: además de las órdenes vencidas, avisa (de vez
  // en cuando, no siempre) de otras cosas que vale la pena no dejar
  // olvidadas. Cada uno solo entra a la lista si de verdad aplica ahora
  // mismo (viene de /api/panda/resumen, no se inventa nada).
  function mensajesProactivosDisponibles() {
    var lista = [];
    var msjVencidas = mensajeVencidas();
    if (msjVencidas) lista.push(msjVencidas);
    if (resumenPanda) {
      if (resumenPanda.stock_bajo_total > 0) {
        var n1 = resumenPanda.stock_bajo_total;
        lista.push({
          texto: "Tienes " + n1 + " " + (n1 === 1 ? "producto" : "productos") + " con poco stock. Cuando puedas, revisa Inventario.",
          alerta: true,
          destinoSelector: 'a.nav-link[href="/inventario"]',
          accion: { etiqueta: "Ir a Inventario →", url: "/inventario" },
        });
      }
      if (resumenPanda.saldo_pendiente_total > 0) {
        var n2 = resumenPanda.saldo_pendiente_total;
        lista.push({
          texto: "Tienes " + n2 + " " + (n2 === 1 ? "orden entregada" : "órdenes entregadas") + " con saldo pendiente por cobrar (L " +
            resumenPanda.saldo_pendiente_monto.toFixed(2) + " en total).",
          alerta: true,
          destinoSelector: 'a.nav-link[href="/ordenes"]',
          accion: { etiqueta: "Ver órdenes entregadas →", url: "/ordenes?estado=ENTREGADO" },
        });
      }
      if (resumenPanda.listas_sin_avisar_total > 0) {
        var n3 = resumenPanda.listas_sin_avisar_total;
        lista.push({
          texto: "Tienes " + n3 + " " + (n3 === 1 ? "orden lista" : "órdenes listas") + " para entregar que todavía no se le" +
            (n3 === 1 ? "" : "s") + " avisó al cliente.",
          alerta: false,
        });
      }
    }
    return lista;
  }

  // ---------- Movimiento autónomo: el panda camina hacia el enlace del
  // menú relacionado antes de mostrar un aviso proactivo (stock bajo,
  // saldo pendiente), en vez de solo aparecer un globo de la nada.
  // Reutiliza limitarYAplicar (la misma función del arrastre) para mover
  // la posición real del panda, con una clase aparte que solo activa la
  // transición mientras camina (arrastrar sigue siendo instantáneo). ----------

  function senalarElemento(el) {
    if (!el) return;
    el.classList.add("panda-destacado");
    setTimeout(function () { el.classList.remove("panda-destacado"); }, 2200);
  }

  function moverPandaHacia(targetEl, callback) {
    if (!targetEl) { callback(); return; }
    var rectTarget = targetEl.getBoundingClientRect();
    if (!rectTarget.width && !rectTarget.height) {
      // Oculto (ej. menú colapsado en móvil): no hay a dónde caminar, se
      // muestra el aviso igual pero sin desplazarse.
      callback();
      return;
    }
    var rectPanda = panda.getBoundingClientRect();
    // Guarda de dónde salió para volver ahí mismo al cerrar el globo, sin
    // depender de si ya lo habían arrastrado antes o no.
    posicionAntesDeCaminar = { x: rectPanda.left, y: rectPanda.top };

    var destX = rectTarget.left - rectPanda.width - 6;
    var destY = rectTarget.top + rectTarget.height / 2 - rectPanda.height / 2;
    panda.classList.add("panda-caminando");
    limitarYAplicar(destX, destY);
    setTimeout(function () {
      panda.classList.remove("panda-caminando");
      senalarElemento(targetEl);
      callback();
    }, 950);
  }

  function volverPandaACasa() {
    if (!posicionAntesDeCaminar) return;
    var destino = posicionAntesDeCaminar;
    posicionAntesDeCaminar = null;
    panda.classList.add("panda-caminando");
    limitarYAplicar(destino.x, destino.y);
    setTimeout(function () { panda.classList.remove("panda-caminando"); }, 950);
  }

  // Igual que reaccionarConMensaje, pero si el aviso trae a dónde apuntar
  // (destinoSelector), primero camina hacia allá y recién entonces muestra
  // el globo; si no encuentra el destino (o no aplica), se comporta igual
  // que antes.
  function mostrarProactivo(item) {
    var opts = { alerta: item.alerta, autoCerrar: 8000, accion: item.accion || null };
    var destino = item.destinoSelector ? document.querySelector(item.destinoSelector) : null;
    if (destino) {
      moverPandaHacia(destino, function () {
        // Si ya no se pudo mostrar (por ejemplo, el usuario abrió el chat
        // justo mientras caminaba), que no se quede varado junto al
        // enlace: regresa a su lugar de una vez.
        if (!reaccionarConMensaje(item.texto, opts)) volverPandaACasa();
      });
    } else {
      reaccionarConMensaje(item.texto, opts);
    }
  }

  function pensamientoEspontaneo() {
    // Prioridad: saludo del día (si toca) > un recordatorio proactivo > un
    // consejo cualquiera, y con probabilidad para que no se sienta como una
    // alarma constante.
    var hoy = fechaLocalHoy();
    var yaSaludoHoy = false;
    try { yaSaludoHoy = localStorage.getItem(CLAVE_SALUDO_RICHARD) === hoy; } catch (e) { yaSaludoHoy = false; }

    if (!yaSaludoHoy && Math.random() < 0.4) {
      saludoRichardSiToca();
      return;
    }
    var candidatos = mensajesProactivosDisponibles();
    if (candidatos.length && Math.random() < 0.6) {
      var elegido = candidatos[Math.floor(Math.random() * candidatos.length)];
      mostrarProactivo(elegido);
      return;
    }
    if (Math.random() < 0.3) {
      var pagina = panda.dataset.pagina || "/";
      var pool = (ASISTENTE_TIPS[pagina] || []).concat(ASISTENTE_MOTIVACION);
      if (pool.length) {
        reaccionarConMensaje(pool[Math.floor(Math.random() * pool.length)], { autoCerrar: 7000 });
      }
    }
    // si no tocó nada de lo anterior, no aparece: justo lo que se pidió, que
    // no esté siempre encima avisando algo.
  }

  function programarPensamientoEspontaneo() {
    var demora = 20000 + Math.random() * 35000; // entre 20 y 55 segundos
    setTimeout(function () {
      // espera a tener el resumen de vencidas cargado antes de decidir
      if (resumenPanda === null) {
        setTimeout(pensamientoEspontaneo, 1500);
      } else {
        pensamientoEspontaneo();
      }
    }, demora);
  }

  // ---------- Reacciona a eventos reales: pago, orden creada, factura ----------
  // Lee los mensajes flash que el propio servidor ya deja tras la acción
  // (no inventa nada nuevo), y en vez de solo reaccionar al azar sin
  // motivo, lo hace justo cuando pasó algo que vale la pena celebrar.

  function revisarFlashesParaReaccion() {
    var flashes = document.querySelectorAll(".content .flash.flash-success");
    if (!flashes.length) return;
    var texto = Array.prototype.map.call(flashes, function (f) { return f.textContent || ""; }).join(" | ");

    if (/pago automático/i.test(texto)) {
      reaccionarConMensaje("¡Orden entregada y saldada! Buen trabajo. 💚", {});
    } else if (/factura[^|]*generada correctamente/i.test(texto)) {
      reaccionarConMensaje("¡Factura generada! 🧾", {});
    } else if (/abono de[^|]*registrado correctamente/i.test(texto)) {
      reaccionarConMensaje("¡Pago registrado! 💰", {});
    } else if (/orden[^|]*creada correctamente/i.test(texto)) {
      reaccionarConMensaje("¡Nueva orden registrada! 💪", {});
    }
  }

  // ---------- Info del cliente al seleccionarlo (Nueva Orden / POS) ----------

  function mostrarInfoCliente(clienteId) {
    if (!clienteId) return;
    fetch("/api/panda/cliente/" + encodeURIComponent(clienteId))
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (data) {
        if (!data || !data.encontrado) return;
        var partes = [data.nombre];
        if (data.telefono) partes.push(data.telefono);
        var texto = "🧾 " + partes.join(" · ") + ". " +
          (data.ordenes_total > 0
            ? "Tiene " + data.ordenes_total + (data.ordenes_total === 1 ? " orden registrada" : " órdenes registradas") + "."
            : "Es su primera orden con nosotros.");
        if (data.saldo_pendiente > 0) {
          texto += " Debe L " + data.saldo_pendiente.toFixed(2) + " pendiente de otra orden.";
        }
        mostrarGlobo({ texto: texto, alerta: data.saldo_pendiente > 0 }, { autoCerrar: 7000, pie: false });
      })
      .catch(function () { /* sin conexión momentánea: no pasa nada, simplemente no se muestra */ });
  }

  document.addEventListener("change", function (e) {
    if (e.target && (e.target.id === "selectClienteId" || e.target.id === "posCliente") && e.target.value) {
      mostrarInfoCliente(e.target.value);
    }
  });

  // ---------- Autorelleno 1: aviso de cliente parecido al crear uno rápido ----------

  var temporizadorDuplicado = null;
  document.addEventListener("input", function (e) {
    if (!e.target || e.target.id !== "clienteRapidoNombre") return;
    clearTimeout(temporizadorDuplicado);
    var q = e.target.value.trim();
    if (q.length < 3) return;
    temporizadorDuplicado = setTimeout(function () {
      fetch("/api/buscar?q=" + encodeURIComponent(q))
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (data) {
          if (!data || !data.clientes || !data.clientes.length) return;
          var c = data.clientes[0];
          mostrarGlobo({
            texto: "Ya existe un cliente parecido: " + c.nombre + (c.telefono ? " · " + c.telefono : "") +
              ". Si es él, mejor cierra esto y selecciónalo de la lista en vez de crear uno nuevo.",
            alerta: false
          }, { autoCerrar: 8000, pie: false });
        })
        .catch(function () { /* sin conexión momentánea */ });
    }, 450);
  });

  // ---------- Autorelleno 2: frases usadas antes. Ya no es solo "Falla
  // reportada": aplica a todos los campos de texto libre donde tiene
  // sentido repetir algo ya escrito antes (diagnóstico, trabajo
  // realizado, observaciones, condición física, y la observación al
  // cambiar estado o registrar un abono). La caja siempre aparece pegada
  // justo debajo del campo que se está usando (nunca en otro lado de la
  // pantalla), y solo mientras ese campo está enfocado, para no estorbar. ----------

  var frasesFrecuentesCache = {}; // por campo: undefined = no pedido, null = pedido y en curso, [...] = ya llegó
  var cajaSugerencias = document.createElement("div");
  cajaSugerencias.className = "panda-sugerencias";
  document.body.appendChild(cajaSugerencias);

  function ocultarSugerenciasFrases() {
    cajaSugerencias.classList.remove("mostrar");
    cajaSugerencias.innerHTML = "";
  }

  // A qué campo de la API corresponde el elemento enfocado, o null si no
  // aplica. El input "observacion" del detalle de la orden se repite en
  // dos formularios distintos (cambiar estado / registrar abono): se
  // distinguen por la acción del formulario que lo contiene.
  function campoAutorellenoDe(el) {
    if (!el || !el.matches) return null;
    if (el.matches('textarea[name="falla_reportada"]')) return "falla_reportada";
    if (el.matches('textarea[name="diagnostico"]')) return "diagnostico";
    if (el.matches('textarea[name="trabajo_realizado"]')) return "trabajo_realizado";
    if (el.matches('textarea[name="observaciones"]')) return "observaciones";
    if (el.matches('textarea[name="observaciones_condicion"]')) return "observaciones_condicion";
    if (el.matches('input[name="observacion"]')) {
      var form = el.closest("form");
      var accion = (form && form.getAttribute("action")) || "";
      if (/\/abono$/.test(accion)) return "pago_observacion";
      if (/\/estado$/.test(accion)) return "historial_observacion";
    }
    return null;
  }

  function mostrarSugerenciasFrases(campo, frases) {
    if (!frases || !frases.length) return;
    cajaSugerencias.innerHTML = '<div class="panda-sugerencias-titulo">Frases usadas antes (clic para usar):</div>';
    frases.forEach(function (frase) {
      var item = document.createElement("div");
      item.className = "panda-sugerencias-item";
      item.textContent = frase;
      item.addEventListener("mousedown", function (e) {
        e.preventDefault();
        campo.value = campo.value.trim() ? campo.value.replace(/\.?\s*$/, "") + ". " + frase : frase;
        ocultarSugerenciasFrases();
      });
      cajaSugerencias.appendChild(item);
    });
    var rect = campo.getBoundingClientRect();
    cajaSugerencias.style.left = rect.left + "px";
    cajaSugerencias.style.top = (rect.bottom + 4) + "px";
    cajaSugerencias.style.width = Math.min(rect.width, 360) + "px";
    cajaSugerencias.classList.add("mostrar");
  }

  document.addEventListener("focus", function (e) {
    var nombreCampo = campoAutorellenoDe(e.target);
    if (!nombreCampo) return;
    var campo = e.target;
    var cache = frasesFrecuentesCache[nombreCampo];
    if (cache === undefined) {
      frasesFrecuentesCache[nombreCampo] = null; // evita pedirlo dos veces si enfocan rápido
      fetch("/api/panda/frases-frecuentes?campo=" + encodeURIComponent(nombreCampo))
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (data) {
          var frases = (data && data.frases) || [];
          frasesFrecuentesCache[nombreCampo] = frases;
          // si ya se salió del campo mientras se esperaba la respuesta, no
          // aparece de la nada encima de otra cosa que esté haciendo ahora
          if (document.activeElement === campo) mostrarSugerenciasFrases(campo, frases);
        })
        .catch(function () { frasesFrecuentesCache[nombreCampo] = []; });
    } else if (cache) {
      mostrarSugerenciasFrases(campo, cache);
    }
  }, true);

  document.addEventListener("blur", function (e) {
    if (!campoAutorellenoDe(e.target)) return;
    setTimeout(ocultarSugerenciasFrases, 150);
  }, true);

  // ---------- Corrección 1: vender un repuesto por debajo de su costo ----------

  document.addEventListener("focusout", function (e) {
    if (!e.target || !e.target.matches ||
        !e.target.matches(".repuesto-input-precio, #inputRepuestoPrecio, #facturaRepuestoPrecio")) return;
    var fila = e.target.closest(".repuesto-fila") || e.target.closest("form");
    if (!fila) return;
    var select = fila.querySelector('select[name="repuesto_producto_id"], select[name="producto_id"]');
    if (!select || !select.value) return;
    var opcion = select.options[select.selectedIndex];
    var costo = opcion ? parseFloat(opcion.getAttribute("data-costo")) : NaN;
    var precio = parseFloat(e.target.value);
    if (costo > 0 && precio > 0 && precio < costo) {
      mostrarGlobo({
        texto: "⚠ Ese precio (L " + precio.toFixed(2) + ") queda por debajo del costo del producto (L " + costo.toFixed(2) + "). Vas a vender con pérdida.",
        alerta: true
      }, { autoCerrar: 9000, pie: false });
    }
  }, true);

  // ---------- Corrección 2: no dejar sin marcar la condición física ----------

  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (!form || !form.querySelector) return;
    var grid = form.querySelector("#condicionGrid");
    if (!grid) return;
    var marcado = grid.querySelector('input[type="checkbox"]:checked');
    if (!marcado) {
      e.preventDefault();
      mostrarGlobo({
        texto: "Falta marcar al menos un estado en \"Condición física al recibir\" antes de guardar (es obligatorio).",
        alerta: true
      }, { autoCerrar: null });
      grid.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }, true);

  // ---------- Corrección 3: confirmar forma de pago si no es efectivo ----------

  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (!form || form.getAttribute("action") === null) return;
    if (!/\/ordenes\/\d+\/abono$/.test(form.getAttribute("action") || "")) return;
    var selectFp = form.querySelector('input[name="forma_pago"]:checked') || form.querySelector('select[name="forma_pago"]');
    var inputMonto = form.querySelector('input[name="monto"]');
    if (selectFp && selectFp.value !== "Efectivo") {
      var ok = confirm("Vas a registrar un abono de L " + (inputMonto ? inputMonto.value : "") + " vía " + selectFp.value + ". ¿Confirmas que es correcto?");
      if (!ok) e.preventDefault();
    }
  }, true);

  // ---------- Arrastrar + click corto (reacción) + presión larga (asistente) ----------

  function limitarYAplicar(x, y) {
    // panda es un <svg> inline: a diferencia de un <img>, no tiene
    // offsetWidth/offsetHeight (son API de HTMLElement, no de SVGElement),
    // así que el tamaño se lee con getBoundingClientRect().
    var tam = panda.getBoundingClientRect();
    var maxX = window.innerWidth - tam.width - 4;
    var maxY = window.innerHeight - tam.height - 4;
    x = Math.max(4, Math.min(x, maxX));
    y = Math.max(4, Math.min(y, maxY));
    panda.style.left = x + "px";
    panda.style.top = y + "px";
    panda.style.right = "auto";
    panda.style.bottom = "auto";
    if (globo.classList.contains("mostrar")) posicionarJuntoAlPanda(globo);
  }

  var posGuardada = null;
  try {
    posGuardada = JSON.parse(localStorage.getItem(CLAVE_POSICION) || "null");
  } catch (e) {
    posGuardada = null;
  }
  if (posGuardada && typeof posGuardada.x === "number" && typeof posGuardada.y === "number") {
    limitarYAplicar(posGuardada.x, posGuardada.y);
  }

  var arrastrando = false;
  var offsetX = 0, offsetY = 0;
  var inicioX = 0, inicioY = 0;
  var seArrastro = false;
  var temporizadorPresion = null;
  var presionLargaDisparada = false;

  function iniciarArrastre(clientX, clientY) {
    arrastrando = true;
    seArrastro = false;
    presionLargaDisparada = false;
    inicioX = clientX;
    inicioY = clientY;
    var rect = panda.getBoundingClientRect();
    offsetX = clientX - rect.left;
    offsetY = clientY - rect.top;
    panda.classList.add("panda-arrastrando");

    clearTimeout(temporizadorPresion);
    temporizadorPresion = setTimeout(function () {
      if (arrastrando && !seArrastro) {
        presionLargaDisparada = true;
        abrirAsistente();
      }
    }, UMBRAL_PRESION_LARGA);
  }

  function moverA(clientX, clientY) {
    if (!arrastrando) return;
    if (!seArrastro && Math.hypot(clientX - inicioX, clientY - inicioY) > UMBRAL_ARRASTRE) {
      seArrastro = true;
      clearTimeout(temporizadorPresion);
    }
    limitarYAplicar(clientX - offsetX, clientY - offsetY);
  }

  function soltar() {
    if (!arrastrando) return;
    arrastrando = false;
    clearTimeout(temporizadorPresion);
    panda.classList.remove("panda-arrastrando");
    if (seArrastro) {
      var rect = panda.getBoundingClientRect();
      try {
        localStorage.setItem(CLAVE_POSICION, JSON.stringify({ x: rect.left, y: rect.top }));
      } catch (e) {
        /* almacenamiento no disponible: simplemente no se recuerda la posición */
      }
    } else if (!presionLargaDisparada) {
      // Fue un toque/clic corto, no un arrastre ni una presión larga: reacciona.
      dispararReaccionAleatoria();
    }
    presionLargaDisparada = false;
  }

  panda.addEventListener("mousedown", function (e) {
    e.preventDefault();
    iniciarArrastre(e.clientX, e.clientY);
  });
  document.addEventListener("mousemove", function (e) { moverA(e.clientX, e.clientY); });
  document.addEventListener("mouseup", soltar);

  panda.addEventListener("touchstart", function (e) {
    var t = e.touches[0];
    iniciarArrastre(t.clientX, t.clientY);
  }, { passive: true });
  document.addEventListener("touchmove", function (e) {
    if (!arrastrando) return;
    var t = e.touches[0];
    moverA(t.clientX, t.clientY);
  }, { passive: true });
  document.addEventListener("touchend", soltar);

  // Si la ventana cambia de tamaño y la deja fuera de la pantalla, la
  // reacomoda dentro del área visible.
  window.addEventListener("resize", function () {
    var rect = panda.getBoundingClientRect();
    limitarYAplicar(rect.left, rect.top);
  });

  consultarResumenPanda();
  revisarFlashesParaReaccion();
  programarPensamientoEspontaneo();
  // Pequeña demora para que no aparezca de golpe antes de que la página
  // termine de acomodarse, pero sin depender de la espera larga/aleatoria
  // de los avisos espontáneos: este saludo siempre aparece al abrir.
  setTimeout(saludoPersonalizado, 1500);
}

document.addEventListener("DOMContentLoaded", function () {
  inicializarPandaMascota();
});


// ---------- Tablas como tarjetas en celular: cada celda lleva el nombre de su columna ----------
(function llenarEtiquetasTablas() {
  function llenar() {
    document.querySelectorAll("table.responsive-table").forEach(function (t) {
      var titulos = [];
      t.querySelectorAll("thead th").forEach(function (th) {
        for (var k = 0; k < (th.colSpan || 1); k++) titulos.push(k === 0 ? th.textContent.trim() : "");
      });
      t.querySelectorAll("tbody tr").forEach(function (tr) {
        var i = 0;
        tr.querySelectorAll("td").forEach(function (td) {
          if (!td.hasAttribute("data-label")) td.setAttribute("data-label", (td.colSpan || 1) > 1 ? "" : (titulos[i] || ""));
          i += td.colSpan || 1;
        });
      });
    });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", llenar); else llenar();
})();

// ---------------------------------------------------------------------------
// Antes de marcar una orden como ENTREGADO se pregunta si el cliente ya
// pagó en caja (aplica a todos los formularios que cambian el estado:
// detalle de la orden, lista de órdenes e Inicio). Si se confirma, el
// formulario se envía con confirma_pago=1; el servidor exige ese campo.
// ---------------------------------------------------------------------------
(function () {
  var RE = /\/ordenes\/\d+\/estado$/;
  function lempiras(n) {
    var v = Number(n || 0);
    return "L " + v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }
  function esc(t) { var d = document.createElement("div"); d.textContent = t == null ? "" : String(t); return d.innerHTML; }

  function abrirModal(form, select, valorAnterior) {
    var total = Number(form.dataset.total || 0), saldo = Number(form.dataset.saldo || 0);
    var pagado = Math.max(total - saldo, 0);
    var aviso = "";
    if (total <= 0) {
      aviso = '<p class="ent-aviso ent-aviso-bad">Esta orden está en <b>L 0.00</b>. Si se cobró un servicio o repuesto, agrégalo a la orden y registra el pago <b>antes</b> de entregar; si no, la caja no lo va a contar.</p>';
    } else if (saldo > 0) {
      aviso = '<p class="ent-aviso">Tiene un saldo de <b>' + lempiras(saldo) + '</b>. Al confirmar pasas a la factura: ahí eliges cómo pagó, y el cobro, la factura y la entrega se registran juntos.</p>';
    } else {
      aviso = '<p class="ent-aviso ent-aviso-ok">La orden ya está pagada completa. Si todavía no tiene factura, al confirmar pasas a generarla y queda entregada.</p>';
    }
    var ov = document.createElement("div");
    ov.className = "modal-overlay ent-modal";
    ov.innerHTML =
      '<div class="modal-box card" role="dialog" aria-modal="true" aria-labelledby="entTitulo">' +
      '<div class="ent-orden">' + esc(form.dataset.num || "") + '</div>' +
      '<h3 id="entTitulo" class="ent-titulo">¿El cliente ya pagó en caja?</h3>' +
      '<div class="ent-cifras"><div><span>Total</span><b>' + lempiras(total) + '</b></div>' +
      '<div><span>Pagado</span><b>' + lempiras(pagado) + '</b></div>' +
      '<div><span>Saldo</span><b class="' + (saldo > 0 ? "m-bad" : "") + '">' + lempiras(saldo) + '</b></div></div>' +
      aviso +
      '<div class="ent-acciones"><button type="button" class="btn btn-outline" data-ent="no">Todavía no</button>' +
      '<button type="button" class="btn btn-primary" data-ent="si">Sí, ya pagó · Marcar entregado</button></div></div>';
    document.body.appendChild(ov);
    var cerrar = function (enviar) {
      document.removeEventListener("keydown", tecla);
      ov.remove();
      if (enviar) {
        var h = form.querySelector('input[name="confirma_pago"]');
        if (!h) { h = document.createElement("input"); h.type = "hidden"; h.name = "confirma_pago"; form.appendChild(h); }
        h.value = "1";
        HTMLFormElement.prototype.submit.call(form);
      } else if (select && valorAnterior != null) {
        select.value = valorAnterior;
      }
    };
    var tecla = function (e) { if (e.key === "Escape") cerrar(false); };
    document.addEventListener("keydown", tecla);
    ov.addEventListener("click", function (e) {
      if (e.target === ov) return cerrar(false);
      var b = e.target.closest("[data-ent]");
      if (b) cerrar(b.getAttribute("data-ent") === "si");
    });
    var btn = ov.querySelector('[data-ent="si"]');
    if (btn) btn.focus();
  }

  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (!(form instanceof HTMLFormElement) || !RE.test(form.getAttribute("action") || "")) return;
    var campo = form.elements["nuevo_estado"];
    if (!campo || campo.value !== "ENTREGADO" || form.dataset.estado === "ENTREGADO") return;
    var conf = form.elements["confirma_pago"];
    if (conf && conf.value === "1") return;
    e.preventDefault();
    var select = campo.tagName === "SELECT" ? campo : null;
    abrirModal(form, select, select ? form.dataset.estado : null);
  }, true);
})();

// ---------------------------------------------------------------------------
// Selector de banco (templates/_bancos.html): se muestra solo cuando la
// forma de pago o la cuenta elegida NO es Efectivo / Caja Chica.
// ---------------------------------------------------------------------------
(function () {
  function esEfectivo(v) { return !v || v === "Efectivo" || v === "caja_chica" || v === "Crédito" || v === "Mixto"; }
  function valorDe(form, nombre) {
    var els = form ? form.querySelectorAll('[name="' + nombre + '"]') : [];
    for (var i = 0; i < els.length; i++) {
      var el = els[i];
      if (el.type === "radio" || el.type === "checkbox") { if (el.checked) return el.value; }
      else return el.value;
    }
    return "";
  }
  function actualizar() {
    document.querySelectorAll(".campo-banco[data-segun]").forEach(function (c) {
      var form = c.closest("form") || document;
      var nombres = c.getAttribute("data-segun").split(",");
      var mostrar = nombres.some(function (n) {
        var n2 = n.trim();
        if (n2.indexOf("monto:") === 0) { var v = parseFloat(valorDe(form, n2.slice(6))); return v > 0; }
        return !esEfectivo(valorDe(form, n2));
      });
      c.style.display = mostrar ? "" : "none";
    });
  }
  document.addEventListener("change", actualizar);
  document.addEventListener("input", function (e) { if (e.target && e.target.type === "number") actualizar(); });
  document.addEventListener("DOMContentLoaded", actualizar);
  window.actualizarSelectorBanco = actualizar;
})();

// ---------------------------------------------------------------------------
// Pago mixto (templates/_pago_mixto.html): se muestra al elegir «Mixto»,
// suma las partes y dice cuánto efectivo recibe la cajera.
// ---------------------------------------------------------------------------
(function () {
  function n(v) { var x = parseFloat(v); return isNaN(x) ? 0 : Math.round(x * 100) / 100; }
  function L(v) { return "L " + v.toLocaleString("es-HN", { minimumFractionDigits: 2, maximumFractionDigits: 2 }); }
  function elegido(form, nombre) {
    var r = form.querySelector('[name="' + nombre + '"]:checked') || form.querySelector('select[name="' + nombre + '"]');
    return r ? r.value : "";
  }
  function actualizar() {
    document.querySelectorAll(".pago-mixto[data-segun]").forEach(function (box) {
      var form = box.closest("form"); if (!form) return;
      var activo = elegido(form, box.getAttribute("data-segun")) === "Mixto";
      box.style.display = activo ? "" : "none";
      box.querySelectorAll("input,select").forEach(function (i) { i.disabled = !activo; });
      var campo = box.getAttribute("data-monto") ? form.querySelector('[name="' + box.getAttribute("data-monto") + '"]') : null;
      if (campo) { campo.readOnly = activo; }
      if (!activo) return;
      var ef = n(box.querySelector('[name="mx_efectivo"]').value), ta = n(box.querySelector('[name="mx_tarjeta"]').value),
          tr = n(box.querySelector('[name="mx_transferencia"]').value), suma = Math.round((ef + ta + tr) * 100) / 100;
      var ref = box.querySelector('[name="mx_ref_transferencia"]'); if (ref) ref.required = tr > 0;
      if (campo) campo.value = suma ? suma.toFixed(2) : "";
      var total = box.hasAttribute("data-total") ? n(box.getAttribute("data-total")) : null;
      var html = "Suma: <b>" + L(suma) + "</b>";
      if (total !== null) {
        var dif = Math.round((total - suma) * 100) / 100;
        html += dif === 0 ? ' <span class="m-ok">✓ completo</span>'
          : (dif > 0 ? ' <span class="m-bad">faltan ' + L(dif) + "</span>" : ' <span class="m-bad">sobran ' + L(-dif) + "</span>");
      }
      html += '<br>La cajera recibe en efectivo: <b>' + L(ef) + "</b>";
      if (ta + tr > 0) html += ' · Al banco: <b>' + L(Math.round((ta + tr) * 100) / 100) + "</b>";
      box.querySelector(".pm-resumen").innerHTML = html;
    });
  }
  document.addEventListener("change", actualizar);
  document.addEventListener("input", actualizar);
  document.addEventListener("DOMContentLoaded", actualizar);
  // No se manda un pago mixto que no cuadra con el total.
  document.addEventListener("submit", function (e) {
    var box = e.target.querySelector && e.target.querySelector(".pago-mixto[data-total]");
    if (!box || box.style.display === "none") return;
    var suma = 0;
    ["mx_efectivo", "mx_tarjeta", "mx_transferencia"].forEach(function (k) { suma += n(box.querySelector('[name="' + k + '"]').value); });
    var total = n(box.getAttribute("data-total"));
    if (Math.round(suma * 100) !== Math.round(total * 100)) {
      e.preventDefault(); e.stopImmediatePropagation();
      alert("Las partes del pago mixto deben sumar " + L(total) + " (ahora suman " + L(Math.round(suma * 100) / 100) + ").");
    }
  }, true);
})();

// ---------------------------------------------------------------------------
// App instalable en el celular (ver app/routers/pwa.py).
// Android/Chrome: botón «Instalar app» que abre el aviso del navegador.
// iPhone/iPad (Safari): el mismo botón muestra los pasos (Apple no deja
// instalar con un botón).
// ---------------------------------------------------------------------------
(function () {
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", function () {
      navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(function () {});
    });
  }
  var instalada = (window.matchMedia && window.matchMedia("(display-mode: standalone)").matches) || window.navigator.standalone === true;
  var botones = Array.prototype.slice.call(document.querySelectorAll("[data-instalar-app]"));
  if (instalada || !botones.length) return;

  var ua = navigator.userAgent || "";
  var esIos = /iPhone|iPad|iPod/.test(ua) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  var aviso = null;

  function mostrar(si) { botones.forEach(function (b) { b.hidden = !si; }); }

  function ayudaIos() {
    var capa = document.createElement("div");
    capa.className = "pwa-ayuda";
    capa.innerHTML =
      '<div class="pwa-ayuda-caja" role="dialog" aria-label="Instalar en iPhone">' +
      '<h3>Instalar en el iPhone</h3>' +
      '<ol>' +
      '<li>Abre esta página en <b>Safari</b>.</li>' +
      '<li>Toca el botón <b>Compartir</b> <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v12M8 7l4-4 4 4"/><path d="M6 11H5v10h14V11h-1"/></svg> (abajo o arriba).</li>' +
      '<li>Elige <b>«Agregar a inicio»</b> y luego <b>Agregar</b>.</li>' +
      '</ol>' +
      '<button type="button" class="btn btn-primary">Entendido</button>' +
      '</div>';
    capa.addEventListener("click", function (e) {
      if (e.target === capa || e.target.tagName === "BUTTON") capa.remove();
    });
    document.body.appendChild(capa);
  }

  window.addEventListener("beforeinstallprompt", function (e) {
    e.preventDefault();
    aviso = e;
    mostrar(true);
  });
  window.addEventListener("appinstalled", function () { aviso = null; mostrar(false); });
  if (esIos) mostrar(true);

  botones.forEach(function (b) {
    b.addEventListener("click", function (e) {
      e.preventDefault();
      if (aviso) {
        aviso.prompt();
        aviso.userChoice.finally(function () { aviso = null; mostrar(false); });
      } else if (esIos) {
        ayudaIos();
      }
    });
  });
})();

// ---------------------------------------------------------------------------
// Evitar envíos dobles: al tocar «Guardar», «Registrar abono», «Cobrar»…
// el botón se bloquea hasta que cargue la página siguiente. Así un doble
// toque (o el internet lento en el celular) no registra el mismo abono o
// cobro dos veces.
// ---------------------------------------------------------------------------
(function () {
  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (e.defaultPrevented || !form || (form.method || "").toLowerCase() !== "post") return;
    if (form.target && form.target !== "_self") return;
    if (form.hasAttribute("data-permitir-doble")) return;
    if (form.dataset.envioGlobal === "1") { e.preventDefault(); return; }
    form.dataset.envioGlobal = "1";
    var botones = form.querySelectorAll('button[type="submit"], button:not([type]), input[type="submit"]');
    // Se desactivan un instante después para que el valor del botón
    // pulsado sí viaje con el formulario.
    setTimeout(function () {
      botones.forEach(function (b) { b.disabled = true; b.classList.add("enviando"); });
    }, 0);
    // Por si la respuesta no cambia de página (descargas): se libera solo.
    setTimeout(function () {
      form.dataset.envioGlobal = "";
      botones.forEach(function (b) { b.disabled = false; b.classList.remove("enviando"); });
    }, 8000);
  });
  window.addEventListener("pageshow", function () {
    document.querySelectorAll("form[data-envio-global='1']").forEach(function (f) {
      f.dataset.envioGlobal = "";
      f.querySelectorAll(".enviando").forEach(function (b) { b.disabled = false; b.classList.remove("enviando"); });
    });
  });
})();
