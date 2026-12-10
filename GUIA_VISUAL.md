# Guía visual de CordiDeclara

El PDF del proyecto (sección 6.3, Usabilidad) pide una interfaz web en español, accesible desde computador y
dispositivos móviles. Esta guía resume cómo se cumple tras el rediseño de diciembre de 2026. No cambia requisitos ni
funciones (RF/RN). La identidad completa (logo, paleta, círculo cromático, contraste, tipografía y tono) está en
**[docs/MANUAL_DE_MARCA.md](docs/MANUAL_DE_MARCA.md)**.

## 1. Qué cambió

| Antes | Ahora |
|---|---|
| Sin nombre ni logo propio | Marca **CordiDeclara**: logo con imagen (cumbres, sol y visto), en SVG y PNG |
| CSS escrito a mano, fuentes del sistema | Bootstrap 5.3 con un tema propio, Sora + IBM Plex Sans + IBM Plex Mono |
| Confirmaciones del navegador (`confirm`) | SweetAlert2 con los colores de la marca; «Cancelar» con el foco |
| Gráficos dibujados con barras de CSS | Chart.js: dona por categoría y barras mensuales con promedio, con tabla de valores |
| Solo modo claro | Modo claro y oscuro (se recuerda), buscador de pantallas con Ctrl+K |
| Subir archivos con el control del navegador | Zonas para arrastrar y soltar que muestran los archivos elegidos |
| PDF y Excel sin formato | Reportes con la identidad: franja de marca, cifras clave, filas alternas, «Página n de N» |

## 2. Librerías (todas locales, sin CDN)

| Librería | Versión | Carpeta |
|---|---|---|
| Bootstrap | 5.3.9 | `app/static/vendor/bootstrap` |
| Bootstrap Icons | 1.13.2 | `app/static/vendor/bootstrap-icons` |
| SweetAlert2 | 11.26.26 | `app/static/vendor/sweetalert2` |
| Chart.js | 4.6.3 | `app/static/vendor/chartjs` |
| Sora, IBM Plex Sans, IBM Plex Mono | OFL | `app/static/fonts` |
| ReportLab (PDF) | ≥ 4.2 | `requirements.txt` |

La política de seguridad (CSP) sigue sin permitir scripts en línea ni recursos externos; los datos de los gráficos
viajan en bloques `<script type="application/json">`.

## 3. Pantallas

- **Acceso:** pantalla dividida 50/50; panel Páramo con el logotipo en un chip blanco, el lema y un diagrama animado
  de los ocho módulos que alimentan a CordiDeclara (quieto si el equipo pide menos movimiento, oculto en el celular);
  formulario de 420 px.
- **Menú:** lateral fijo en computador; en el celular se abre como panel (offcanvas). Iconos de Bootstrap Icons.
- **Panel:** cifra principal del gasto, contadores de pendientes (ámbar si requieren atención), gráficos y uso de
  los límites con la etiqueta «Excedido».
- **Documentos:** pestañas por estado, filtros plegables en el celular, selección múltiple con contador, columna
  combinada de fecha y tipo para que todo quepa a 1280 px.
- **Detalle de documento:** clave de acceso con botón para copiar, descargas con icono y aviso de cifrado.
- **Contribuyentes:** iniciales en un círculo, identificación en letra monoespaciada; «Zona de peligro» separada.
- **Reportes:** exportación en grupo de botones, tablas largas con encabezado fijo.

## 4. Comportamiento

- **Tablas:** números a la derecha; en el celular se convierten en fichas con la etiqueta de cada dato.
- **Formularios:** una columna en el celular; el error aparece junto a su campo y el cursor va al primero.
- **Envío:** el botón muestra que está trabajando y un doble clic no envía dos veces.
- **Acciones peligrosas:** piden confirmación con SweetAlert2 y usan botones rojos.
- **Accesibilidad:** foco visible, «Saltar al contenido», etiquetas en todos los campos, gráficos con texto
  alternativo y tabla, contraste AA comprobado y animaciones desactivadas si el equipo lo pide.

## 5. Cómo se comprueba

- `tests/unit/test_marca.py`: el CSS usa los colores de `app/marca.py`, los 31 pares cumplen WCAG AA y no hay
  recursos externos en las plantillas.
- `tests/unit/test_exportacion_marca.py`: PDF y Excel con la marca, sin base de datos.
- `tests/ui` (Playwright, `python -m pytest -m ui`): las pantallas principales a 360, 768 y 1280 px sin desbordes,
  sin errores de consola, con controles de 32 px o más y campos con etiqueta; Ctrl+K, modo oscuro, gráficos,
  confirmaciones y permisos por rol.
- Capturas: `python -m scripts.capturas` (en `capturas_informe_tributario/cordideclara`, junto a `sistema_tributario`).

No se probó en un celular físico, en Safari ni con un lector de pantalla.
