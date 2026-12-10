# Guía visual del sistema tributario

El PDF del proyecto (sección 6.3, Usabilidad) pide una interfaz web en español, accesible desde computador y
dispositivos móviles. Esta guía explica cómo se cumple. No cambia requisitos ni funciones.

## 1. Por qué se veía genérica

| Antes | Ahora |
|---|---|
| Login: degradado azul con una tarjeta blanca al centro, igual que miles de plantillas | Pantalla dividida con la clave de acceso del SRI explicada por partes |
| Iconos del menú hechos con símbolos de texto (☺, ⎙, ▦) | Iconos de línea propios |
| Todo en tarjetas idénticas; las tres cifras del Panel pesaban lo mismo | El gasto del año es la cifra principal, en una sola franja |
| Pendientes del Panel escritos en una línea, separados por puntos | Cuatro contadores; en ámbar los que requieren atención |
| Encabezados de tabla en MAYÚSCULAS; en Documentos no se veía la columna Origen a 1280 px | Tablas compactas con todas las columnas visibles en computador |
| La barra de un gasto excedido era azul como las demás | Barra roja, además de la etiqueta «Excedido» |
| El aviso de baja confianza era texto gris pequeño, igual que una ayuda | Campo resaltado en ámbar, contador de campos y botón «Ir al siguiente» |
| Errores de formulario poco visibles | Campo marcado, icono, mensaje y el cursor en el primer error |
| «Eliminar» y «Anular» se veían como cualquier botón | Botones de peligro en rojo |
| En el celular había botones pequeños y el Panel se salía de la pantalla | Controles de al menos 44 px y tablas convertidas en fichas |

## 2. Color

Un solo color de marca (petróleo `#0b5c66`) para actuar y ubicarse. Verde, ámbar y rojo se usan solo para estados,
siempre acompañados de texto. Los valores están como variables al inicio de `app/static/css/estilos.css`.

Contraste calculado con la fórmula de WCAG 2.1 (nivel AA: 4,5:1 en texto y 3:1 en bordes y barras):

| Uso | Texto | Fondo | Contraste |
|---|---|---|---|
| Texto principal | `#1b252d` | `#ffffff` | 15,57:1 |
| Texto secundario | `#55646e` | `#ffffff` | 6,11:1 |
| Enlaces y botón principal | `#0b5c66` | `#ffffff` | 7,67:1 |
| Menú activo | `#08454d` | `#d9ebec` | 8,66:1 |
| Éxito | `#17603a` | `#e6f4ec` | 6,68:1 |
| Aviso | `#7a4700` | `#fdf1da` | 6,88:1 |
| Error | `#9c1c17` | `#fcebea` | 7,03:1 |
| Información | `#1d4b73` | `#e8f1f8` | 7,96:1 |
| Borde de los campos | `#7d8d96` | `#ffffff` | 3,43:1 |

## 3. Tipografía y espacio

- Fuentes del propio equipo (Segoe UI en Windows), sin descargas: la política de seguridad no permite recursos externos.
- Cifras grandes en Bahnschrift; números alineados en columnas.
- Tamaños: 12, 13, 14, 16, 20 y 26 px. En el celular los campos usan 16 px para que no se haga zoom solo.
- Espaciado en pasos de 4 px: 4, 8, 12, 16, 24, 32 y 48.
- Esquinas: 4 px en etiquetas, 6 px en controles y 10 px en paneles.

## 4. Comportamiento

- **Tablas:** números a la derecha, estado vacío con una frase que explica qué falta.
- **Formularios:** una columna en el celular; el error aparece junto a su campo.
- **Envío:** el botón muestra que está trabajando y un doble clic no envía dos veces.
- **Navegación:** menú lateral en computador; en celular se abre con el botón ☰ y se cierra con Escape o tocando fuera.
- **Accesibilidad:** foco visible, enlace «Saltar al contenido» y animaciones desactivadas si el equipo lo pide.

## 5. Cómo se comprobó

Capturas con Chromium a 360, 768 y 1280 px, con datos de demostración (no con datos reales). Están en la carpeta
`capturas_informe_tributario`, junto a `sistema_tributario`. No se probó en un celular físico, en Safari ni con un
lector de pantalla.
