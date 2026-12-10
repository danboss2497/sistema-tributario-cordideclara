/* CordiDeclara · comportamiento de la interfaz.
   Todo funciona sin este archivo (formularios y enlaces normales); aquí solo se mejora la experiencia.
   La política de seguridad no permite JavaScript en línea: todo vive en este archivo. */
(function () {
  "use strict";

  function cada(selector, fn, raiz) { Array.prototype.forEach.call((raiz || document).querySelectorAll(selector), fn); }
  function listo(fn) { if (document.readyState !== "loading") { fn(); } else { document.addEventListener("DOMContentLoaded", fn); } }

  /* ---------------------------------------------------------------- avisos con SweetAlert2 */
  var Aviso = {
    toast: function (texto, icono) {
      if (!window.Swal) { return; }
      window.Swal.fire({ toast: true, position: "bottom-end", timer: 3200, showConfirmButton: false,
        icon: icono || "success", title: texto, timerProgressBar: true });
    },
    confirmar: function (texto, peligro) {
      if (!window.Swal) { return Promise.resolve(window.confirm(texto)); }
      return window.Swal.fire({
        title: "¿Confirma esta acción?", text: texto, icon: "warning", showCancelButton: true, focusCancel: true,
        confirmButtonText: peligro ? "Sí, continuar" : "Continuar", cancelButtonText: "Cancelar",
        reverseButtons: true, buttonsStyling: false,
        customClass: { confirmButton: "btn " + (peligro ? "btn-danger" : "btn-primary"), cancelButton: "btn btn-outline-secondary" }
      }).then(function (r) { return r.isConfirmed; });
    }
  };
  window.CordiDeclara = { aviso: Aviso };

  /* ---------------------------------------------------------------- confirmaciones (data-confirmar) */
  // Se registra en fase de captura para decidir ANTES que el aviso de «enviando».
  document.addEventListener("submit", function (e) {
    var f = e.target;
    var texto = f.getAttribute("data-confirmar");
    if (!texto || f.dataset.confirmado === "1") { return; }
    e.preventDefault();
    e.stopImmediatePropagation();
    var boton = e.submitter;
    Aviso.confirmar(texto, f.hasAttribute("data-peligro")).then(function (si) {
      if (!si) { return; }
      f.dataset.confirmado = "1";
      if (f.requestSubmit) { f.requestSubmit(boton || undefined); } else { f.submit(); }
    });
  }, true);

  /* ---------------------------------------------------------------- envío en curso (sin doble envío) */
  // No se desactiva el botón para no perder su nombre y valor («Guardar» o «Validar»).
  document.addEventListener("submit", function (e) {
    var f = e.target;
    if (e.defaultPrevented || f.method !== "post") { return; }
    if (f.dataset.enviando) { e.preventDefault(); return; }
    f.dataset.enviando = "1";
    if (e.submitter) { e.submitter.classList.add("enviando"); e.submitter.setAttribute("aria-busy", "true"); }
  });
  window.addEventListener("pageshow", function () {
    cada("form[data-enviando]", function (f) { delete f.dataset.enviando; delete f.dataset.confirmado; });
    cada(".enviando", function (b) { b.classList.remove("enviando"); b.removeAttribute("aria-busy"); });
    document.body.classList.remove("cargando");
  });

  /* ---------------------------------------------------------------- modo oscuro */
  function iconoTema() {
    var oscuro = document.documentElement.getAttribute("data-bs-theme") === "dark";
    cada("[data-cambiar-tema] .bi", function (i) { i.className = "bi " + (oscuro ? "bi-sun" : "bi-moon-stars"); });
    cada("[data-cambiar-tema]", function (b) { b.setAttribute("aria-pressed", oscuro ? "true" : "false"); });
  }
  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-cambiar-tema]");
    if (!b) { return; }
    var oscuro = document.documentElement.getAttribute("data-bs-theme") !== "dark";
    document.documentElement.setAttribute("data-bs-theme", oscuro ? "dark" : "light");
    try { localStorage.setItem("cd-tema", oscuro ? "oscuro" : "claro"); } catch (err) { /* sin almacenamiento */ }
    iconoTema();
    document.dispatchEvent(new CustomEvent("cd:tema"));
  });

  /* ---------------------------------------------------------------- tablas como fichas en el celular */
  function etiquetarTablas(raiz) {
    cada("table", function (tabla) {
      var titulos = Array.prototype.map.call(tabla.querySelectorAll("thead th"), function (th) { return th.textContent.trim(); });
      if (!titulos.length) { return; }
      tabla.classList.add("fichas");
      cada("tbody tr", function (fila) {
        Array.prototype.forEach.call(fila.cells, function (celda, i) {
          if (!celda.hasAttribute("colspan")) { celda.setAttribute("data-etiqueta", titulos[i] || ""); }
        });
      }, tabla);
    }, raiz);
  }

  /* ---------------------------------------------------------------- paleta de comandos (Ctrl+K) */
  function iniciarPaleta() {
    var modal = document.getElementById("paleta");
    if (!modal || !window.bootstrap) { return; }
    var entrada = document.getElementById("paleta-buscar");
    var lista = document.getElementById("paleta-lista");
    var plantilla = document.getElementById("paleta-acciones");
    var opciones = [];
    cada("#menu-principal a", function (a) {
      opciones.push({ texto: a.textContent.trim(), href: a.getAttribute("href"), icono: a.dataset.icono || "bi-arrow-right", grupo: "Pantalla" });
    });
    if (plantilla) {
      cada(".accion-paleta", function (a) {
        opciones.push({ texto: a.textContent.trim(), href: a.getAttribute("href"), icono: a.dataset.icono, grupo: a.dataset.grupo });
      }, plantilla.content);
    }
    var visibles = [], marcado = 0;
    function normal(t) { return t.toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, ""); }
    function pintar() {
      var q = normal(entrada.value.trim());
      visibles = opciones.filter(function (o) { return !q || normal(o.texto).indexOf(q) !== -1; });
      marcado = Math.min(marcado, Math.max(visibles.length - 1, 0));
      lista.textContent = "";
      if (!visibles.length) {
        var vacio = document.createElement("li");
        vacio.className = "muted px-3 py-2";
        vacio.textContent = "Sin resultados. Pruebe con otra palabra.";
        lista.appendChild(vacio);
        return;
      }
      visibles.forEach(function (o, i) {
        var li = document.createElement("li");
        var a = document.createElement("a");
        a.href = o.href; a.setAttribute("role", "option"); a.id = "paleta-op-" + i;
        a.setAttribute("aria-selected", i === marcado ? "true" : "false");
        var ic = document.createElement("i"); ic.className = "bi " + o.icono; ic.setAttribute("aria-hidden", "true");
        var tx = document.createElement("span"); tx.textContent = o.texto;
        var gr = document.createElement("small"); gr.textContent = o.grupo;
        a.appendChild(ic); a.appendChild(tx); a.appendChild(gr);
        li.appendChild(a); lista.appendChild(li);
      });
      entrada.setAttribute("aria-activedescendant", "paleta-op-" + marcado);
    }
    entrada.addEventListener("input", function () { marcado = 0; pintar(); });
    entrada.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown") { marcado = (marcado + 1) % Math.max(visibles.length, 1); pintar(); e.preventDefault(); }
      else if (e.key === "ArrowUp") { marcado = (marcado - 1 + visibles.length) % Math.max(visibles.length, 1); pintar(); e.preventDefault(); }
      else if (e.key === "Enter" && visibles[marcado]) { window.location.href = visibles[marcado].href; e.preventDefault(); }
    });
    modal.addEventListener("shown.bs.modal", function () { entrada.value = ""; marcado = 0; pintar(); entrada.focus(); });
    document.addEventListener("keydown", function (e) {
      var escribiendo = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName);
      if (((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") || (e.key === "/" && !escribiendo)) {
        e.preventDefault();
        window.bootstrap.Modal.getOrCreateInstance(modal).show();
      }
    });
  }

  /* ---------------------------------------------------------------- gráficos (Chart.js) */
  function colorVar(nombre) { return getComputedStyle(document.documentElement).getPropertyValue(nombre).trim(); }
  var graficos = [];
  function pintarGraficos() {
    if (!window.Chart) { return; }
    graficos.forEach(function (g) { g.destroy(); });
    graficos = [];
    var Chart = window.Chart;
    Chart.defaults.font.family = colorVar("--fuente") || "IBM Plex Sans, sans-serif";
    Chart.defaults.color = colorVar("--texto-2");
    Chart.defaults.borderColor = colorVar("--linea");
    var reducir = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    var dinero = function (v) { return "$ " + Number(v).toLocaleString("es-EC", { minimumFractionDigits: 2, maximumFractionDigits: 2 }); };
    cada("canvas[data-grafico]", function (lienzo) {
      var fuente = document.getElementById(lienzo.dataset.grafico);
      if (!fuente) { return; }
      var d = JSON.parse(fuente.textContent);
      var conf;
      if (d.tipo === "dona") {
        conf = { type: "doughnut", data: { labels: d.etiquetas, datasets: [{ data: d.valores, backgroundColor: d.colores,
          borderColor: colorVar("--superficie"), borderWidth: 2, hoverOffset: 6 }] },
          options: { cutout: "66%", maintainAspectRatio: false, animation: reducir ? false : { duration: 500 },
            plugins: { legend: { display: false }, tooltip: { callbacks: { label: function (c) { return " " + c.label + ": " + dinero(c.parsed); } } } } } };
      } else {
        var marca = colorVar("--laguna"), fuerte = colorVar("--paramo") || marca;
        var maximo = Math.max.apply(null, d.valores);
        conf = { type: "bar", data: { labels: d.etiquetas, datasets: [{ label: d.serie || "Gasto", data: d.valores,
          backgroundColor: d.valores.map(function (v) { return v === maximo && v > 0 ? (document.documentElement.getAttribute("data-bs-theme") === "dark" ? colorVar("--maiz") : fuerte) : marca; }),
          borderRadius: 6, maxBarThickness: 34 }] },
          options: { maintainAspectRatio: false, animation: reducir ? false : { duration: 500 },
            scales: { y: { beginAtZero: true, ticks: { callback: function (v) { return dinero(v); } }, grid: { color: colorVar("--linea-suave") } },
                      x: { grid: { display: false } } },
            plugins: { legend: { display: false }, tooltip: { callbacks: { label: function (c) { return " " + dinero(c.parsed.y); } } } } } };
        if (d.promedio) {
          conf.data.datasets.push({ type: "line", label: "Promedio", data: d.valores.map(function () { return d.promedio; }),
            borderColor: colorVar("--aviso-borde"), borderDash: [6, 4], borderWidth: 2, pointRadius: 0, fill: false });
        }
      }
      graficos.push(new Chart(lienzo, conf));
    });
  }
  document.addEventListener("cd:tema", pintarGraficos);

  /* ---------------------------------------------------------------- arranque */
  listo(function () {
    iconoTema();
    etiquetarTablas(document);
    iniciarPaleta();
    pintarGraficos();

    // Volver (páginas de error)
    cada("[data-volver]", function (b) { b.addEventListener("click", function () { history.back(); }); });

    // Copiar al portapapeles (clave de acceso, etc.)
    cada("[data-copiar]", function (b) {
      b.addEventListener("click", function () {
        if (!navigator.clipboard) { return; }
        navigator.clipboard.writeText(b.getAttribute("data-copiar")).then(function () { Aviso.toast("Copiado al portapapeles"); });
      });
    });

    // Zonas para arrastrar archivos: envuelven cada input[type=file] (sin JavaScript queda el control nativo)
    cada("input[type=file]", function (entrada) {
      if (entrada.closest(".zona-carga")) { return; }
      var zona = document.createElement("div");
      zona.className = "zona-carga";
      var tipos = (entrada.getAttribute("accept") || "").replace(/\./g, "").toUpperCase().split(",").join(", ");
      zona.innerHTML = '<i class="bi bi-cloud-arrow-up" aria-hidden="true"></i><span class="zona-titulo"></span><span class="zona-detalle"></span>';
      zona.querySelector(".zona-titulo").textContent = entrada.multiple ? "Arrastre los archivos aquí o haga clic para elegirlos" : "Arrastre el archivo aquí o haga clic para elegirlo";
      zona.querySelector(".zona-detalle").textContent = tipos ? "Formatos: " + tipos : "";
      entrada.parentNode.insertBefore(zona, entrada);
      zona.appendChild(entrada);
      var detalle = zona.querySelector(".zona-detalle"), original = detalle.textContent;
      entrada.addEventListener("change", function () {
        var n = entrada.files ? entrada.files.length : 0;
        zona.classList.toggle("con-archivos", n > 0);
        detalle.textContent = n === 0 ? original : n === 1 ? entrada.files[0].name : n + " archivos: " +
          Array.prototype.slice.call(entrada.files, 0, 3).map(function (a) { return a.name; }).join(", ") + (n > 3 ? "…" : "");
      });
      ["dragenter", "dragover"].forEach(function (ev) { zona.addEventListener(ev, function () { zona.classList.add("encima"); }); });
      ["dragleave", "drop"].forEach(function (ev) { zona.addEventListener(ev, function () { zona.classList.remove("encima"); }); });
    });

    // Selección múltiple en tablas: «seleccionar todos» y contador visible
    cada("[data-seleccionar-todo]", function (todo) {
      var nombre = todo.getAttribute("data-seleccionar-todo");
      var casillas = function () { return document.querySelectorAll("input[type=checkbox][name='" + nombre + "']"); };
      var contador = document.querySelector("[data-contador-sel='" + nombre + "']");
      var actualizar = function () {
        var total = casillas().length, marcadas = 0;
        casillas().forEach(function (c) { if (c.checked) { marcadas++; } });
        todo.checked = total > 0 && marcadas === total;
        todo.indeterminate = marcadas > 0 && marcadas < total;
        if (contador) { contador.textContent = marcadas ? "· " + marcadas + (marcadas === 1 ? " seleccionado" : " seleccionados") : ""; }
      };
      todo.addEventListener("change", function () {
        casillas().forEach(function (c) { c.checked = todo.checked; });
        actualizar();
      });
      casillas().forEach(function (c) { c.addEventListener("change", actualizar); });
      actualizar();
    });

    // Selectores que filtran al cambiar
    cada("[data-enviar-al-cambiar]", function (c) {
      c.addEventListener("change", function () { document.body.classList.add("cargando"); c.form.submit(); });
    });

    // «Agregar línea» del registro manual
    var agregar = document.querySelector("[data-agregar-linea]");
    var cuerpo = document.querySelector("table[data-lineas] tbody");
    if (agregar && cuerpo) {
      agregar.addEventListener("click", function () {
        if (cuerpo.rows.length >= 100) { return; }
        var fila = cuerpo.rows[cuerpo.rows.length - 1].cloneNode(true);
        cada("input", function (campo) { campo.value = ""; }, fila);
        cuerpo.appendChild(fila);
        var primero = fila.querySelector("input, select");
        if (primero) { primero.focus(); }
      });
    }

    // Errores de formulario junto a su campo y foco en el primero
    cada(".campo-error", function (mensaje, i) {
      var campo = null, anterior = mensaje.previousElementSibling;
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

    // «Mostrar» en las contraseñas de acceso y registro
    cada(".auth-caja input[type=password]", function (campo) {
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

    // Revisión de escaneos: cuántos campos conviene comprobar y salto al siguiente
    var revision = document.getElementById("revision");
    var dudosos = revision ? revision.querySelectorAll(".dudoso input:not([readonly])") : [];
    if (dudosos.length) {
      var aviso = document.createElement("div");
      aviso.className = "revisar";
      var texto = document.createElement("span");
      texto.textContent = dudosos.length === 1 ? "1 campo por comprobar contra la imagen."
        : dudosos.length + " campos por comprobar contra la imagen.";
      var ir = document.createElement("button");
      ir.type = "button"; ir.className = "btn btn-outline-secondary btn-sm"; ir.textContent = "Ir al siguiente";
      var n = 0;
      ir.addEventListener("click", function () { dudosos[n % dudosos.length].focus(); n += 1; });
      aviso.appendChild(texto); aviso.appendChild(ir);
      revision.insertBefore(aviso, revision.firstChild);
    }

    // Sincronización SRI: mientras haya trabajos en curso se actualiza solo la bitácora
    if (document.getElementById("hay-activas")) {
      var ciclo = function () {
        fetch(location.href, { credentials: "same-origin" }).then(function (r) { return r.text(); }).then(function (t) {
          var d = new DOMParser().parseFromString(t, "text/html");
          var nuevo = d.getElementById("bitacora"), actual = document.getElementById("bitacora");
          if (nuevo && actual && d.getElementById("hay-activas")) {
            actual.innerHTML = nuevo.innerHTML;
            etiquetarTablas(actual);
            setTimeout(ciclo, 3000);
          } else { location.reload(); }
        }).catch(function () { setTimeout(ciclo, 5000); });
      };
      setTimeout(ciclo, 3000);
    }

    // Avisos de éxito: se atenúan solos a los 6 s (los de error se quedan)
    cada("[data-flash=ok], [data-flash=info]", function (a) {
      setTimeout(function () {
        a.style.transition = "opacity .4s";
        a.style.opacity = "0";
        setTimeout(function () { a.hidden = true; }, 450);
      }, 6000);
    });

    // Chips de filtros activos: uno por filtro distinto de «Todos»; la × lo quita
    var f = document.querySelector("form.filtros");
    if (f && f.method.toLowerCase() === "get") {
      var activos = [];
      cada("select", function (s) {
        var etiqueta = s.previousElementSibling;
        if (s.value && s.selectedIndex > 0 && s.name !== "anio" && etiqueta) {
          activos.push({ s: s, texto: etiqueta.textContent + ": " + s.options[s.selectedIndex].text });
        }
      }, f);
      if (activos.length) {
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
      }
    }

    // Tooltips de Bootstrap donde se pidan
    if (window.bootstrap) { cada("[data-bs-toggle=tooltip]", function (el) { new window.bootstrap.Tooltip(el); }); }
  });
})();
