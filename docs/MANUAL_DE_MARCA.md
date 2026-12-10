# Manual de marca — CordiDeclara

> Sus comprobantes del SRI, clasificados y listos para declarar.
>
> Instituto Universitario Cordillera · Proyecto Integrador

Este manual es la referencia para cualquier pantalla, documento o presentación del sistema. Los valores salen de
`app/marca.py` (la única fuente de colores); la hoja `app/static/css/estilos.css`, los gráficos y los reportes PDF y
Excel los toman de ahí. La prueba `tests/unit/test_marca.py` falla si el CSS se aparta de estos valores o si un par de
colores deja de cumplir el contraste mínimo.

## 1. Nombre

**CordiDeclara** une *Cordi*llera (el Instituto Universitario Cordillera) con *Declara*r (el objetivo del sistema:
dejar listos los comprobantes del SRI para la declaración). Se escribe en una sola palabra con dos mayúsculas.
En el logotipo «Cordi» va en el color del texto y «Declara» en Laguna (o en Maíz sobre Páramo).

No se usa el logo oficial del instituto: solo su nombre, como origen del proyecto.

## 2. Logo

El logo es una **imagen** con tres elementos: dos cumbres con nieve (la cordillera y el instituto), un sol de Maíz con
su anillo (la claridad de tener todo ordenado) y un **visto** de Maíz sobre la cumbre principal (la declaración lista).
Las cumbres van con degradado de Laguna a Páramo; la lejana, más clara, da profundidad.

Todas las piezas salen de un solo script, así nunca quedan versiones distintas:

```powershell
.\.venv\Scripts\python.exe -m scripts.generar_logos
```

| Archivo (`app/static/marca/`) | Uso |
|---|---|
| `simbolo.svg` / `png/simbolo-512.png` | Solo el dibujo, fondo transparente |
| `isotipo.svg` / `png/isotipo-512.png`, `png/isotipo-128.png` | Dibujo en placa blanca redondeada: menú, pestaña del navegador (`favicon.svg`), encabezado del PDF, núcleo del diagrama del acceso |
| `logotipo.svg` / `png/logotipo.png` (1200 px), `png/logotipo-320.png` | Dibujo + nombre para fondos claros: chip blanco del acceso y esquina del Excel |
| `logotipo-claro.svg` / `png/logotipo-claro.png` | Dibujo + nombre en blanco y Maíz, para fondos Páramo (presentaciones, portadas) |
| `cumbres.svg` | Trazo decorativo de fondo del panel del acceso (3 % de opacidad) |

El nombre del logotipo está convertido a trazos (Sora Bold), así se ve igual en equipos sin la fuente.

**Reglas**

- Sobre Páramo o fotos, el logotipo va dentro de un **chip blanco** (radio 12 px, relleno de 10 × 14 px), como en el acceso;
  o se usa `logotipo-claro`.
- Área libre alrededor: como mínimo el diámetro del sol.
- Tamaño mínimo: 24 px de alto para el isotipo, 140 px de ancho para el logotipo.
- No deformar, no rotar, no cambiar los colores ni separar el visto de la cumbre; sin sombras ni contornos extra.

## 2b. Pantalla de acceso

Panel Páramo (mitad izquierda) con el logotipo en su chip, el origen del proyecto, el lema y el diagrama
**«Módulos de CordiDeclara»**: ocho tarjetas propias (SRI en línea, Facturas escaneadas, Registro manual,
Contribuyentes, Clasificación IA, Documentos, Reportes y Seguridad) unidas por líneas punteadas en Maíz al núcleo
CordiDeclara. Las líneas fluyen hacia el núcleo, unos puntos claros recorren cada conexión y el núcleo late suavemente.
Pie: «Uso exclusivo del personal autorizado».

- Solo CSS y SVG (sin JavaScript), compatible con la política de seguridad.
- Si el equipo pide reducir el movimiento, el diagrama queda quieto y sin puntos.
- En pantallas angostas (celular o panel de menos de 420 px) el diagrama se oculta y queda el logo y el lema.
- El diagrama es decorativo para los lectores de pantalla; un texto oculto enumera los módulos.

## 3. Paleta

Un color de marca (Laguna) para actuar y ubicarse, un fondo profundo (Páramo) para las superficies de marca y un solo
acento cálido (Maíz). Verde, ámbar, rojo y azul son **solo estados** y siempre van acompañados de texto o icono.

| Nombre | Valor | Uso |
|---|---|---|
| Páramo | `#0b3437` | Superficies de marca: panel del acceso, menú, encabezado del PDF |
| Laguna | `#0f6b66` | Acción principal, enlaces y foco |
| Laguna fuerte | `#0b5551` | Acción principal al pasar el cursor |
| Laguna suave | `#e4f1ef` | Fondo de lo seleccionado o activo |
| Maíz | `#e3b649` | Único acento: el sol del logo y detalles sobre Páramo (nunca texto sobre blanco) |
| Neblina | `#f4f7f6` | Fondo de la aplicación |
| Blanco | `#ffffff` | Tarjetas, tablas y formularios |
| Tinta | `#14201f` | Texto principal |
| Tinta secundaria | `#55696a` | Texto de apoyo |
| Línea | `#e1e8e6` | Bordes decorativos y divisiones |
| Línea de control | `#7e8f8d` | Borde de campos (3:1 o más) |
| Éxito | `#1d6b43` | Validado, correcto |
| Éxito suave | `#e7f3ec` | Fondo de éxito |
| Aviso | `#8a5300` | Requiere revisión |
| Aviso suave | `#fbf0dc` | Fondo de aviso |
| Error | `#a3261d` | Error, excedido, eliminar |
| Error suave | `#fbeae8` | Fondo de error |
| Información | `#1f5a87` | Mensajes informativos |
| Información suave | `#e8f0f7` | Fondo informativo |

### Círculo cromático

Laguna (≈ 177°, verde azulado) es el color base. Maíz (≈ 42°) está cerca de su complementario dividido, por eso
funciona como acento sin competir. Los estados se eligieron en posiciones separadas del círculo (verde 149°, ámbar 36°,
rojo 4°, azul 206°) y con poca saturación para que convivan con la marca. Las siete series de los gráficos
(`#0f6b66` · `#a8740f` · `#2f6db0` · `#7a4b9a` · `#b5523a` · `#4f7a22` · `#5f6f73`) recorren el círculo en saltos amplios para distinguirse entre sí, también en escala de grises por su
luminosidad distinta.

### Modo oscuro

| Variable | Valor |
|---|---|
| fondo | `#0d1817` |
| superficie | `#14211f` |
| superficie-2 | `#1a2a28` |
| texto | `#e6eeec` |
| texto-2 | `#a7b8b5` |
| linea | `#2a3c39` |
| linea-control | `#6f8582` |
| marca | `#5cc4b8` |
| marca-suave | `#173b37` |
| exito | `#6fcf97` |
| aviso | `#f0b85a` |
| error | `#ff8f84` |
| info | `#86b9e6` |

## 4. Contraste (WCAG 2.1, nivel AA)

Mínimos: 4,5:1 para texto normal; 3:1 para texto grande, bordes de campos, iconos y barras.
Todos los pares que usa la interfaz cumplen (calculados con `marca.contraste`):

| Uso | Texto o trazo | Fondo | Contraste | Mínimo |
|---|---|---|---|---|
| Texto principal en tarjetas | `#14201f` | `#ffffff` | 16,72:1 | 4,5:1 |
| Texto principal en el fondo | `#14201f` | `#f4f7f6` | 15,51:1 | 4,5:1 |
| Texto de apoyo en tarjetas | `#55696a` | `#ffffff` | 5,81:1 | 4,5:1 |
| Texto de apoyo en el fondo | `#55696a` | `#f4f7f6` | 5,39:1 | 4,5:1 |
| Botón principal | `#ffffff` | `#0f6b66` | 6,33:1 | 4,5:1 |
| Botón principal (cursor encima) | `#ffffff` | `#0b5551` | 8,63:1 | 4,5:1 |
| Enlaces | `#0f6b66` | `#ffffff` | 6,33:1 | 4,5:1 |
| Elemento activo del menú | `#0b5551` | `#e4f1ef` | 7,45:1 | 4,5:1 |
| Texto sobre Páramo | `#ffffff` | `#0b3437` | 13,46:1 | 4,5:1 |
| Texto secundario sobre Páramo | `#b9d3cf` | `#0b3437` | 8,51:1 | 4,5:1 |
| Acento sobre Páramo | `#e3b649` | `#0b3437` | 7,08:1 | 4,5:1 |
| Estado correcto | `#1d6b43` | `#e7f3ec` | 5,69:1 | 4,5:1 |
| Estado por revisar | `#8a5300` | `#fbf0dc` | 5,61:1 | 4,5:1 |
| Estado de error | `#a3261d` | `#fbeae8` | 6,32:1 | 4,5:1 |
| Mensaje informativo | `#1f5a87` | `#e8f0f7` | 6,35:1 | 4,5:1 |
| Borde de los campos | `#7e8f8d` | `#ffffff` | 3,39:1 | 3:1 |
| Modo oscuro: texto | `#e6eeec` | `#0d1817` | 15,35:1 | 4,5:1 |
| Modo oscuro: texto de apoyo | `#a7b8b5` | `#14211f` | 8,02:1 | 4,5:1 |
| Modo oscuro: enlaces | `#5cc4b8` | `#14211f` | 7,93:1 | 4,5:1 |
| Modo oscuro: botón principal | `#0d1817` | `#5cc4b8` | 8,66:1 | 4,5:1 |
| Modo oscuro: correcto | `#6fcf97` | `#14211f` | 8,72:1 | 4,5:1 |
| Modo oscuro: por revisar | `#f0b85a` | `#14211f` | 9,24:1 | 4,5:1 |
| Modo oscuro: error | `#ff8f84` | `#14211f` | 7,51:1 | 4,5:1 |
| Modo oscuro: borde de los campos | `#6f8582` | `#14211f` | 4,22:1 | 3:1 |
| Serie de gráfico 1 | `#0f6b66` | `#ffffff` | 6,33:1 | 3:1 |
| Serie de gráfico 2 | `#a8740f` | `#ffffff` | 4,06:1 | 3:1 |
| Serie de gráfico 3 | `#2f6db0` | `#ffffff` | 5,34:1 | 3:1 |
| Serie de gráfico 4 | `#7a4b9a` | `#ffffff` | 6,36:1 | 3:1 |
| Serie de gráfico 5 | `#b5523a` | `#ffffff` | 4,96:1 | 3:1 |
| Serie de gráfico 6 | `#4f7a22` | `#ffffff` | 5,07:1 | 3:1 |
| Serie de gráfico 7 | `#5f6f73` | `#ffffff` | 5,24:1 | 3:1 |

**Nunca:** Maíz como texto sobre blanco (1,9:1), texto gris claro sobre Neblina, ni un estado indicado solo con color.

## 5. Tipografía

| Familia | Uso | Pesos |
|---|---|---|
| **Sora** | Títulos, cifras grandes, el nombre de la marca | 600, 700 |
| **IBM Plex Sans** | Texto, formularios, tablas | 400, 500, 600 |
| **IBM Plex Mono** | Claves de acceso, RUC, números de comprobante, chips de estado | 400, 500 |

Todas con licencia SIL Open Font License, servidas desde `app/static/fonts` (sin Google Fonts). El PDF incrusta las
mismas familias (`app/recursos/fuentes_pdf`). Escala: 0,8125 · 0,875 · 0,9375 (cuerpo) · 1,125 · 1,375 · 1,75 rem.
Cifras de dinero con números tabulares para que las columnas se alineen.

## 6. Forma y movimiento

- Radio 8 px (6 px en controles pequeños, 12 px en tarjetas grandes).
- Controles de 44 px de alto (36 px los compactos); objetivos táctiles de 44 px en el celular.
- Bordes de 1 px; el foco es un anillo de 3 px en Laguna al 28 %.
- Transiciones de 150 ms; se desactivan si el sistema pide «reducir movimiento».
- Chips de estado en mayúsculas, letra monoespaciada y fondo suave del estado.
- La retícula de fondo aparece solo en el panel de acceso.

## 7. Componentes

Basados en Bootstrap 5.3 con las variables de la marca (`--bs-primary`, `--bs-border-radius`, etc.):

- **Botones:** principal (Laguna), secundario con borde, peligro (rojo) solo para eliminar o anular.
- **Confirmaciones:** SweetAlert2 con los colores de la marca; el botón destructivo en rojo y «Cancelar» con el foco.
- **Tablas:** encabezado fijo, filas compactas, cifras alineadas a la derecha; en el celular se convierten en fichas.
- **Gráficos:** Chart.js; dona por categoría y barras mensuales con la línea del promedio; siempre con la tabla de
  valores disponible («Ver los valores»).
- **Buscador Ctrl+K**, menú lateral (desplegable en el celular) y modo claro/oscuro recordado.

## 8. Documentos (PDF y Excel)

- **PDF** (A4 horizontal): franja Páramo con el isotipo en su placa blanca, «Cordi» + «Declara» en Maíz y el título a la derecha; línea
  Maíz debajo; cifras clave arriba; tablas con encabezado Páramo que se repite en cada página, filas alternas Neblina y
  total en Laguna suave que nunca queda solo; pie con la marca, la fecha de generación y «Página n de N».
- **Excel:** logotipo arriba a la derecha (sin tapar el título), título en Páramo, encabezado blanco sobre Páramo, filas alternas, total en negrita, filtros, primera
  fila inmovilizada, impresión horizontal ajustada al ancho y pie «Página &P de &N».

## 9. Tono de voz

Español claro y en «usted». Frases cortas que dicen qué pasó y qué hacer («No se pudo leer el XML: el archivo está
dañado. Descárguelo otra vez del SRI»). Sin tecnicismos ni culpas al usuario. Los números con el formato de Ecuador:
`$ 1.234,56` y fechas `dd/mm/aaaa`.
