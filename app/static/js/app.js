// Mejoras de interfaz. Todo funciona igual sin este archivo, salvo los filtros automáticos y «Agregar línea».

// Menú lateral en pantallas pequeñas.
document.addEventListener("DOMContentLoaded", function () {
  var boton = document.getElementById("btn-menu");
  var lateral = document.getElementById("lateral");
  if (!boton || !lateral) { return; }
  function abrir(si) {
    lateral.classList.toggle("abierto", si);
    boton.setAttribute("aria-expanded", si ? "true" : "false");
  }
  boton.addEventListener("click", function () { abrir(!lateral.classList.contains("abierto")); });
  var velo = document.querySelector(".velo");
  if (velo) { velo.addEventListener("click", function () { abrir(false); }); }
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && lateral.classList.contains("abierto")) { abrir(false); boton.focus(); }
  });
});

// Tablas como fichas en el celular: cada celda toma el título de su columna.
function etiquetarTablas(raiz) {
  raiz.querySelectorAll("table").forEach(function (tabla) {
    var titulos = Array.prototype.map.call(tabla.querySelectorAll("thead th"), function (th) {
      return th.textContent.trim();
    });
    if (!titulos.length) { return; }
    tabla.classList.add("fichas");
    tabla.querySelectorAll("tbody tr").forEach(function (fila) {
      Array.prototype.forEach.call(fila.cells, function (celda, i) {
        if (!celda.hasAttribute("colspan")) { celda.setAttribute("data-etiqueta", titulos[i] || ""); }
      });
    });
  });
}

// Selectores que filtran al cambiar y botón «Agregar línea» del registro manual.
document.addEventListener("DOMContentLoaded", function () {
  etiquetarTablas(document);
  document.querySelectorAll("[data-enviar-al-cambiar]").forEach(function (control) {
    control.addEventListener("change", function () { control.form.submit(); });
  });
  var agregar = document.querySelector("[data-agregar-linea]");
  var cuerpo = document.querySelector("table[data-lineas] tbody");
  if (agregar && cuerpo) {
    agregar.addEventListener("click", function () {
      if (cuerpo.rows.length >= 100) { return; }
      var fila = cuerpo.rows[cuerpo.rows.length - 1].cloneNode(true);
      fila.querySelectorAll("input").forEach(function (campo) { campo.value = ""; });
      cuerpo.appendChild(fila);
      var primero = fila.querySelector("input, select");
      if (primero) { primero.focus(); }
    });
  }
});

// Formularios: errores anunciados junto a su campo y foco en el primero.
document.addEventListener("DOMContentLoaded", function () {
  document.querySelectorAll(".campo-error").forEach(function (mensaje, i) {
    var campo = null;
    var anterior = mensaje.previousElementSibling;
    while (!campo && anterior) {
      campo = anterior.matches("input, select, textarea") ? anterior : anterior.querySelector("input, select, textarea");
      anterior = anterior.previousElementSibling;
    }
    if (!campo) { return; }
    mensaje.id = mensaje.id || "error-" + i;
    campo.setAttribute("aria-invalid", "true");
    campo.setAttribute("aria-describedby", mensaje.id);
  });
  var primero = document.querySelector("[aria-invalid=true]");
  if (primero) { primero.focus(); }
});

// Botón «Mostrar» en las contraseñas de acceso y registro.
document.addEventListener("DOMContentLoaded", function () {
  document.querySelectorAll(".auth-caja input[type=password]").forEach(function (campo) {
    var caja = document.createElement("div");
    caja.className = "con-ojo";
    campo.parentNode.insertBefore(caja, campo);
    caja.appendChild(campo);
    var boton = document.createElement("button");
    boton.type = "button";
    boton.textContent = "Mostrar";
    boton.setAttribute("aria-pressed", "false");
    boton.setAttribute("aria-label", "Mostrar la contraseña");
    boton.addEventListener("click", function () {
      var ver = campo.type === "password";
      campo.type = ver ? "text" : "password";
      boton.textContent = ver ? "Ocultar" : "Mostrar";
      boton.setAttribute("aria-pressed", ver ? "true" : "false");
    });
    caja.appendChild(boton);
  });
});

// Envío en curso: se ve que está trabajando y un doble clic no envía dos veces.
// No se desactiva el botón, para no perder su nombre y valor («Guardar» o «Validar»).
document.addEventListener("submit", function (e) {
  var formulario = e.target;
  if (e.defaultPrevented || formulario.method !== "post") { return; }
  if (formulario.dataset.enviando) { e.preventDefault(); return; }
  formulario.dataset.enviando = "1";
  if (e.submitter) { e.submitter.classList.add("enviando"); e.submitter.setAttribute("aria-busy", "true"); }
});
window.addEventListener("pageshow", function () {
  document.querySelectorAll("form[data-enviando]").forEach(function (f) { delete f.dataset.enviando; });
  document.querySelectorAll(".enviando").forEach(function (b) {
    b.classList.remove("enviando");
    b.removeAttribute("aria-busy");
  });
});

// Revisión de escaneos: cuántos campos conviene comprobar y salto al siguiente.
document.addEventListener("DOMContentLoaded", function () {
  var formulario = document.getElementById("revision");
  var dudosos = formulario ? formulario.querySelectorAll(".dudoso input:not([readonly])") : [];
  if (!dudosos.length) { return; }
  var aviso = document.createElement("div");
  aviso.className = "revisar";
  var texto = document.createElement("span");
  texto.textContent = dudosos.length === 1 ? "1 campo por comprobar contra la imagen."
    : dudosos.length + " campos por comprobar contra la imagen.";
  var boton = document.createElement("button");
  boton.type = "button";
  boton.className = "btn sec";
  boton.textContent = "Ir al siguiente";
  var i = 0;
  boton.addEventListener("click", function () { dudosos[i % dudosos.length].focus(); i += 1; });
  aviso.appendChild(texto);
  aviso.appendChild(boton);
  formulario.insertBefore(aviso, formulario.firstChild);
});

// Sincronización SRI: mientras haya trabajos en curso se actualiza solo la bitácora.
document.addEventListener("DOMContentLoaded", function () {
  if (!document.getElementById("hay-activas")) { return; }
  function ciclo() {
    fetch(location.href, { credentials: "same-origin" }).then(function (r) { return r.text(); }).then(function (t) {
      var d = new DOMParser().parseFromString(t, "text/html");
      var nuevo = d.getElementById("bitacora"), actual = document.getElementById("bitacora");
      if (nuevo && actual && d.getElementById("hay-activas")) {
        actual.innerHTML = nuevo.innerHTML;
        etiquetarTablas(actual);
        setTimeout(ciclo, 3000);
      } else {
        location.reload();
      }
    }).catch(function () { setTimeout(ciclo, 5000); });
  }
  setTimeout(ciclo, 3000);
});

/* Avisos de éxito: se atenúan solos a los 6 s (los de error se quedan). */
document.addEventListener("DOMContentLoaded", function () {
  document.querySelectorAll(".alerta.ok, .alerta.info").forEach(function (a) {
    setTimeout(function () {
      a.style.transition = "opacity .4s";
      a.style.opacity = "0";
      setTimeout(function () { a.hidden = true; }, 450);
    }, 6000);
  });
});

/* Esqueleto de carga al cambiar un filtro que envía solo el formulario. */
document.addEventListener("change", function (e) {
  if (e.target.matches("[data-enviar-al-cambiar]")) document.body.classList.add("cargando");
});
window.addEventListener("pageshow", function () { document.body.classList.remove("cargando"); });

/* Chips de filtros activos: un chip por filtro distinto de «Todos»; la × lo quita. */
document.addEventListener("DOMContentLoaded", function () {
  var f = document.querySelector("form.filtros");
  if (!f || f.method.toLowerCase() !== "get") return;
  var activos = [];
  f.querySelectorAll("select").forEach(function (s) {
    if (s.value && s.selectedIndex > 0 && s.name !== "anio") activos.push({ s: s, texto: s.previousElementSibling.textContent + ": " + s.options[s.selectedIndex].text });
  });
  if (!activos.length) return;
  var caja = document.createElement("div");
  caja.className = "chips";
  caja.setAttribute("aria-label", "Filtros aplicados");
  activos.forEach(function (a) {
    var b = document.createElement("button");
    b.type = "button"; b.className = "chip"; b.textContent = a.texto;
    b.setAttribute("aria-label", "Quitar filtro " + a.texto);
    b.addEventListener("click", function () { a.s.selectedIndex = 0; document.body.classList.add("cargando"); f.submit(); });
    caja.appendChild(b);
  });
  f.insertAdjacentElement("afterend", caja);
});
