// Modo claro u oscuro ANTES de pintar la página (sin parpadeo). Se carga sin «defer» en <head>.
// Orden: lo que eligió la persona (localStorage) y, si no eligió, lo que pide su equipo.
(function () {
  var guardado = null;
  try { guardado = localStorage.getItem("cd-tema"); } catch (e) { /* almacenamiento bloqueado */ }
  var oscuro = guardado ? guardado === "oscuro"
    : window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
  document.documentElement.setAttribute("data-bs-theme", oscuro ? "dark" : "light");
})();
