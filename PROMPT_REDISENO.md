# Prompt para el rediseño de segunda vuelta

Copie todo lo que está bajo la línea y péguelo en una conversación nueva de Claude Code abierta en la carpeta `sistema_tributario`.

---

Actúa como diseñador de producto senior y desarrollador front-end. Rediseña la capa visual de `sistema_tributario` (FastAPI + Jinja2 + `app/static/css/estilos.css` + `app/static/js/app.js`, sin frameworks). La versión actual es correcta y accesible, pero se ve genérica: sin identidad, sin ideas. Quiero un producto que parezca hecho en 2026 por una fintech europea o estadounidense.

## Lo que NO se toca
- Rutas, lógica Python, validaciones, textos funcionales y requisitos del PDF `Proyecto Integrador/PROYECTO_INTEGRADOR_TRIBUTARIO 1.pdf`.
- Los ids y textos que usan las pruebas: `ia-pendientes`, `ia-revision`, `ocr-por-revisar`, `kpi-gasto`, `kpi-documentos`, `gasto-real`, `ventas-registradas`; los enlaces del menú con el formato `<a href="/ruta" class="...">`; «Confianza baja (40 %)»; `<td>Manual</td>`.
- CSP: sin fuentes ni CDN externos, sin `<script>` en línea. Solo CSS propio y JS estático. Los iconos y gráficos son SVG en línea.
- Interfaz en español, con diseño adaptable a 360, 768 y 1280 px (PDF §6.3), objetivos táctiles de al menos 44 px y contraste WCAG AA.
- Antes de editar cada archivo, léelo de nuevo: otro hilo edita validaciones y textos de las mismas plantillas.

## Referencias (qué tomar de cada una, sin copiar marcas ni logos)
- **Pennylane (Francia)**: fondo verde petróleo muy oscuro con un único acento vivo (verde lima) y titulares enormes y seguros; la propia interfaz del producto como protagonista. Tomar: contraste audaz entre superficie oscura y un solo color de acento.
- **Qonto (Francia)**: bloques oscuros de gran formato y texto muy claro, mucho aire. Tomar: jerarquía tipográfica y zonas oscuras para lo importante.
- **Mercury (EE. UU.)**: se cita como referente de «calma visual» al tratar dinero. Tomar: pocos colores, mucho espacio, nada que compita con las cifras.
- **Stripe (EE. UU.)**: cifras alineadas a la derecha en tabulares, minigráficos (sparklines) dentro de la fila, detalle al hacer clic. Tomar: tablas y reportes.
- **Ramp (EE. UU.)**: cola de trabajo («qué debo hacer ahora»). Tomar: el Panel como lista priorizada de pendientes, no como colección de tarjetas.
- **Linear / Vercel**: densidad alta con poco adorno, paleta de comandos (Ctrl+K), modo oscuro cuidado, divulgación progresiva (mostrar lo esencial y desplegar el detalle).
- Tendencias 2026 recurrentes en los análisis: menos tarjetas blancas idénticas y más estructura por rejilla tipo bento, mayor densidad, divulgación progresiva y paneles según el rol.

## Dirección de diseño que debes proponer y aplicar
1. **Identidad**: una paleta con una superficie oscura profunda (petróleo casi negro) y UN acento vivo; el resto, neutros cálidos. Define tokens nuevos y verifica contraste con script (no a ojo).
2. **Tipografía con carácter**: titulares grandes con peso y espaciado ajustado, cifras en tabulares, una escala clara. Solo fuentes del sistema (Segoe UI Variable, Bahnschrift, etc.); nada externo.
3. **Panel**: una cifra principal enorme (gasto del periodo) con minigráfico, y debajo una **cola de pendientes** ordenada por urgencia con acción directa. Rejilla bento de tamaños distintos, no cuatro tarjetas iguales.
4. **Login**: composición editorial a pantalla completa, con la clave de acceso de 49 dígitos del SRI como motivo gráfico y un solo llamado a la acción. Debe ser lo más pulido de todo (es lo que se evalúa).
5. **Tablas**: densidad alta, cifras tabulares a la derecha, estado con punto de color, acciones al pasar el cursor y fila expandible; en móvil, fichas.
6. **Navegación**: menú lateral compacto con iconos de línea y paleta de comandos Ctrl+K para saltar de pantalla; en móvil, menú deslizable y barra inferior.
7. **Modo oscuro** opcional con `prefers-color-scheme` y un interruptor, usando los mismos tokens.
8. **Microinteracciones discretas**: transiciones de 120–180 ms, respetando `prefers-reduced-motion`; estados vacíos útiles; errores de formulario claros.

## Cómo trabajar
1. Antes de tocar nada, entrega una propuesta breve (paleta, tipografía, 2 bocetos en capturas) y espera mi visto bueno.
2. Aplica pantalla por pantalla en este orden: Login → Panel → Documentos → Sincronización SRI → Escaneadas → Registro manual → Reportes → Contribuyentes → Configuración.
3. Después de cada pantalla: capturas a 360, 768 y 1280 px, sin desbordamiento horizontal, sin objetivos táctiles menores de 44 px y sin errores en consola.
4. Al final: corre `.venv\Scripts\python.exe -m pytest -q` (deben pasar las 647 pruebas), actualiza `GUIA_VISUAL.md` y entrega las capturas en `capturas_informe_tributario`.
5. Dime con honestidad qué no pudiste verificar (teléfono real, Safari, lector de pantalla).
