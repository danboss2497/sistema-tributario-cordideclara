# CordiDeclara — Proyecto Integrador Tributario — Fases 1 (usuarios y seguridad), 2 (SRI y documentos), 3 (IA), 4 (registro manual y facturas escaneadas) y 5 (reportes)

Aplicación web en **FastAPI + SQLAlchemy + Alembic + plantillas Jinja2/CSS**. Fuente de verdad: el documento
*PROYECTO_INTEGRADOR_TRIBUTARIO* (requerimientos RF-USR, RF-SEG, RF-SRI, RF-DOC, RF-IA, RF-REG, RF-OCR y RF-REP). El diseño visual se describe en `GUIA_VISUAL.md`.

> ## ⚠ Lo más importante de la Fase 2
> **El portal real del SRI NO se pudo probar**: hacerlo exige el usuario y la clave reales de un contribuyente y esos datos
> solo los debe usar su titular. Todo el flujo (inicio de sesión, filtros, páginas, descarga de XML/RIDE, captcha, sesión que
> expira, errores 503, cambios del portal) está probado con un **portal simulado** y un navegador Chromium real, y la lectura
> del XML con comprobantes de ejemplo que siguen la estructura oficial. Los *selectores* del portal real
> (`app/modules/sri/portal/selectores.py`) son una **suposición sin verificar**: es normal que haya que ajustarlos la primera
> vez (se hace en un archivo JSON, sin tocar el código; ver «Cómo ajustar los selectores»).
> Lea también **«Riesgos y condiciones de uso del SRI»** antes de usarlo con credenciales reales.

**Diseño visual:** rediseño total con la marca **CordiDeclara** (Bootstrap 5, SweetAlert2, Chart.js, todo local). Ver
`GUIA_VISUAL.md` y el manual de marca `docs/MANUAL_DE_MARCA.md`.

## Rediseño CordiDeclara y arquitectura para pruebas (diciembre 2026)

### Actualizar (Windows + VS Code)

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-dev.txt   # agrega reportlab y pytest-xdist
.\.venv\Scripts\python.exe -m uvicorn app.main:app
```

### Ver el sistema con datos de demostración (sin tocar su base real)

```powershell
.\.venv\Scripts\python.exe -m scripts.datos_demo       # crea data/demo.db con un año de comprobantes de ejemplo
.\.venv\Scripts\python.exe -m scripts.servidor_demo    # http://127.0.0.1:8010
```
Usuarios: `admin@`, `contador@` y `titular@cordideclara.demo`, contraseña `Demo2026` (solo de la demostración).

### Entornos (`APP_ENV` en `.env`)

| Valor | Para qué |
|---|---|
| `desarrollo` (por defecto) | Su equipo |
| `pruebas` | Lo fija pytest: IA, SRI y OCR simulados, sin red |
| `demo` | La base de demostración |
| `produccion` | **No arranca** si falta una `SECRET_KEY` propia, la `ENCRYPTION_KEY`, `COOKIE_SECURE=true` o `SRI_PORTAL=real` |

### Arquitectura para pruebas

- `app/main.py` tiene la fábrica `crear_app(config)`; `app = crear_app()` sigue siendo lo que arranca uvicorn.
- `app/dependencias.py` define los puertos inyectables (`Reloj`, `Exportador`) que las rutas reciben con `Depends`;
  una prueba los reemplaza con `app.dependency_overrides` (ejemplo en `tests/test_dependencias.py`). La IA, la visión
  y el SRI ya tenían su punto de simulación (transporte HTTP falso y portal simulado); la tabla está en ese archivo.
- `app/marca.py` es la única fuente de los colores (CSS, gráficos, PDF y Excel).
- Pruebas por capas: `tests/unit` (sin base ni servidor), `tests/` (integración con FastAPI y SQLite temporal) y
  `tests/ui` (navegador real con Playwright contra la base de demostración, fuera por defecto).

## Correcciones y auditoría de seguridad (diciembre 2026)

### Actualizar (Windows + VS Code)

1. Detenga el servidor en la terminal con `Ctrl + C`.
2. Vuelva a iniciarlo: `.\.venv\Scripts\python.exe -m uvicorn app.main:app`. La base se actualiza sola (migración 0008).
3. Abra http://127.0.0.1:8000 e ingrese de nuevo.

### Supuestos (confírmelos con quien califica)

- **Consentimiento (versión 1.1):** ahora dice que imágenes y datos de comprobantes pueden enviarse a OpenAI. Los
  consentimientos anteriores siguen vigentes para las credenciales del SRI; la pantalla del contribuyente pide aceptar el
  texto nuevo.
- **Clave de acceso leída por OCR o IA:** si no son 49 dígitos con dígito verificador correcto se deja vacía y se avisa.
  Nunca se completa ni se corrige sola.
- **Propina, servicio e ICE:** van en campos aparte. La regla es `subtotal + IVA + ICE + propina = total`; sin ellos es la
  de siempre (`subtotal + IVA = total`). «ICE» incluye cualquier impuesto del XML que no sea IVA. No se suman a los gastos
  por categoría (que siguen siendo base + IVA). La plantilla de Excel y las notas de crédito manuales no los piden. Las
  facturas importadas antes de este cambio quedan con 0.
- **Actividad del proveedor:** se envía a la IA solo si se conoce (campo adicional «actividad» del XML, lectura del
  escaneo o escrita a mano en la compra). La mayoría de XML del SRI no la trae y no se inventa.
- **Beneficiario en Vivienda:** al clasificar una factura de compra como Vivienda se guarda al titular como persona
  beneficiaria; se puede cambiar en el detalle del documento. Se identifica la categoría por el nombre «Vivienda» (si el
  administrador la renombra, deja de pedirse). Nunca se envía a OpenAI.

### Seguridad aplicada

- Si falta `SECRET_KEY` (o es la de ejemplo) se usa una aleatoria en lugar de una pública.
- Tope de tamaño de cada petición antes de recibirla (2 MB sin sesión; las pantallas con archivos tienen el suyo).
- Cabeceras de seguridad (CSP, sin marcos, sin caché en las páginas). Si se agregan fuentes o scripts de otro sitio, la
  CSP los bloqueará: póngalos en `app/static`.
- Freno por IP: 20 ingresos fallidos cada 10 minutos y 10 cuentas nuevas por hora.
- Un ZIP con contraseña o un número desmesurado en un XML se informan sin romper la carga.

### Pendiente antes de publicarlo en Internet

- Usar HTTPS y poner `COOKIE_SECURE=true`.
- El registro es libre (RF-USR-01): cualquiera crea una cuenta de contador y puede gastar la clave de OpenAI del
  servidor hasta el tope (`IA_LIMITE_GLOBAL_MENSUAL_USD`).
- Cerrar sesión no invalida una copia de la cookie (caduca por inactividad).
- El mensaje de cuenta bloqueada permite saber que ese correo existe.

### Rendimiento: lotes de 500 comprobantes (§6.3)

```powershell
.\.venv\Scripts\python.exe -m scripts.prueba_de_carga
```

Usa una base temporal, con el SRI y OpenAI simulados (no gasta). Resultado en este equipo (2026-12-08), 500 por cada vía:
Cargar XML 12 s, ZIP 11 s, por claves 20 s; 500 clasificaciones 60 s; ningún fallo al usar la app mientras tanto (peor
ingreso 4,4 s); pantallas y reportes con 1500 documentos en menos de 1 s; 247 MB de memoria. Con el SRI real, la descarga
por claves suma 0,5 s de pausa por clave (unos 4 minutos) y lo que tarde el SRI.

La IA clasifica en lotes de 20 por clic (500 documentos = 25 clics) para cuidar el gasto; se cambia con
`IA_MAX_DOCUMENTOS_LOTE` e `IA_MAX_ITEMS_LOTE`.

### Revisar la seguridad otra vez

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m bandit -r app scripts
.\.venv\Scripts\python.exe -m pip_audit
.\.venv\Scripts\python.exe -m pytest --cov=app --cov-branch
```

## SRI real: descargar por claves de acceso (recomendado)

No necesita guardar la clave del SRI en el sistema ni cambiar el `.env`.
1. En **su navegador**: SRI en línea → *Facturación electrónica* → *Comprobantes electrónicos recibidos*. Elija año, mes, día
   y tipo, pulse **Consultar** y luego **Descargar reporte**.
2. En la aplicación: *Sincronización SRI → Descargar por claves de acceso*, elija el contribuyente, suba ese archivo y pulse
   **Descargar XML**. La primera vez pruebe con **un solo día**.
3. Revise la bitácora y *Documentos*.

Cómo funciona: el sistema saca las claves de 49 dígitos del archivo (no depende de sus columnas) y pide cada XML al
**servicio web oficial de autorización** (`app/modules/sri/servicio_web.py`). Es de solo lectura, sin credenciales ni captcha;
al SRI solo se le envía la clave de acceso.

Límites:
- El servicio no entrega comprobantes antiguos: el 8/12/2026 aceptaba emisiones desde abril de 2026 y rechazaba marzo.
  Lo anterior se carga con *Cargar XML manualmente*.
- No entrega el RIDE (PDF).
- El formato real de «Descargar reporte» y la descarga de un comprobante real **faltan de probar** con una cuenta real.

## SRI real: web scraping con Playwright, asistido (con fines educativos)

*Sincronización SRI → Sincronización con el portal*, con **Navegador visible (asistido)** marcado. Elija un contribuyente
suyo, el tipo, el año y un **mes** (puede acotar con fechas) y pulse **Sincronizar ahora**. Se abre Google Chrome (si no se
puede, Microsoft Edge; para preferir Edge ponga `SRI_NAVEGADOR=msedge` en el `.env`):
1. Si guardó sus credenciales (cifradas), el sistema las escribe; si no, inicie sesión usted en la ventana.
2. Si aparece una verificación, resuélvala usted. Si el portal no acepta la consulta automática, pulse usted **Consultar**.
   Una franja amarilla en la ventana (y la bitácora) dice qué se espera de usted (4 minutos).
3. El sistema lee los resultados y descarga XML y PDF con pausas entre acciones. Solo lee.

El sistema **no** evade captchas, no usa servicios que los resuelvan ni oculta que el navegador está automatizado.
Revise las condiciones de uso del SRI (sección 6.2 del PDF) antes de usarlo.

Estado (8/12/2026): la página real de inicio de sesión carga en Edge y Chrome visibles y sus campos coinciden; el Chromium
invisible no la cargó. **La consulta, la tabla y las descargas reales no están verificadas** (requieren su sesión). Si algo no
coincide, se guarda en `diagnostico_sri/` un `.txt` solo con etiquetas e identificadores de la página (sin textos ni valores)
para ajustar los selectores. Con `SRI_HEADLESS=false` en el `.env`, las ejecuciones programadas también abren la ventana y
esperan que usted esté presente. Respaldo: «Descargar por claves de acceso».

## Ajustes contrastados con el PDF

Se revisó lo construido (RF-USR, RF-SRI, RF-IA, RF-DOC, RF-SEG y RN-01 a RN-07) contra el documento y se corrigió esto:

| Punto del PDF | Qué cambió |
|---|---|
| Sección 3, criterios de categorías | La IA recibe los criterios (licores y tabaco fuera de Alimentación, sector salud, arte en Educación, artículos de lujo, cruce Turismo/alimentación) |
| Sección 3, «Otros / No deducible: sujeto a revisión manual» | Lo que la IA ponga ahí queda «Requiere revisión» aunque tenga confianza alta (`IA_CATEGORIAS_REVISION`) |
| RN-02, el XML del SRI prevalece | Al importar el XML se reemplaza un registro manual o escaneado del mismo comprobante (misma clave, o mismo emisor, tipo y número), y se anota en la bitácora |
| RF-DOC-05 y RN-03 | En el *Panel*, «Gasto por categoría (datos reales)»: facturas de compra menos sus notas de crédito, por contribuyente y año |
| RF-USR-04, validar antes de usar | Un token guardado en *Configuración* solo se usa después de **Probar conexión**. El botón también prueba la clave del `.env` (la consulta no gasta crédito) |
| RF-SEG-05, respaldos periódicos | El servidor crea un respaldo al iniciar y luego cada 24 h, y conserva 14 (`RESPALDO_CADA_HORAS`, `RESPALDO_CONSERVAR`; 0 lo apaga). Solo funciona con el servidor encendido |

La base se actualiza sola al reiniciar el servidor (migración `0005`: agrega una columna).

**Pendiente de confirmar con el docente o cliente** (no se inventó nada):
- «Vivienda: requiere identificar a la persona beneficiaria» (sección 3). No hay dónde registrar un beneficiario y no se implementó.
- RF-IA-01 pide la actividad del proveedor, que el XML del SRI no trae.
- El texto del consentimiento (RF-SEG-03) no menciona el envío de datos a OpenAI. Conviene añadirlo (con una versión nueva del texto).
- Registro manual: la sección 6.1 dice que el alcance (ventas y retenciones de compra) debe confirmarse. Se construyó el
  alcance máximo (ver Fase 4: las facturas de **compra** manuales se pueden desactivar con una variable).

**Cifrado en tránsito (sección 6.3).** En su computadora la aplicación usa HTTP local. Para publicarla use HTTPS: con un
certificado propio, `uvicorn app.main:app --ssl-keyfile clave.pem --ssl-certfile certificado.pem`, y `COOKIE_SECURE=true`.

Todos los módulos del PDF existen. Los reportes están en la sección siguiente.

## Fase 5 — Reportes y consolidación (RF-REP)

*Reportes* muestra cinco reportes con filtros por contribuyente, año, mes y origen, y cada uno se exporta a **Excel, PDF y
CSV**. El *Panel* grafica sus datos reales. Los reportes solo consultan: no cambian datos ni usan la IA (no gastan crédito).

### Actualizar (Windows + VS Code)
1. Si el servidor está encendido, deténgalo (**Ctrl+C** en su terminal).
2. Inícielo otra vez:
   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn app.main:app
   ```
No hay nada nuevo que instalar ni migración (la base no cambia). Antes de los cambios se guardó
`respaldos/respaldo_20261208_154054.zip` (datos) y `respaldos/codigo_antes_reportes_20261208.zip` (código).

### Cómo probarlo a mano
1. Con un contribuyente que ya tenga documentos (p. ej. los de `ejemplos_xml/`), abra *Documentos* y asigne categoría a una
   o dos compras con **Reclasificar los seleccionados** (es a mano: no gasta crédito).
2. *Reportes → Gastos por categoría*: base, IVA y total por categoría y por mes; la nota de crédito resta. Pruebe los filtros.
3. Como administrador, en *Configuración → Parámetros* ponga un valor de referencia para ese año y una categoría. Luego
   *Reportes → Comparación con valores de referencia*: muestra el porcentaje usado.
4. *Retenciones de ventas recibidas* (la retención de `ejemplos_xml/`) y *Ventas y retenciones de compra* (lo que registre en
   *Registro manual*).
5. *Inconsistencias*: lo pendiente de revisar, repetidos y totales que no cuadran; el número lleva al documento.
6. En cada reporte pulse **Excel**, **PDF** y **CSV** y abra los archivos.
7. *Panel*: gasto por categoría, evolución mensual y uso del valor de referencia, con selector de año.

### RF-REP: qué quedó cubierto
| RF | Qué hace | Estado |
|---|---|---|
| RF-REP-01 | Gasto por categoría por año y por mes: base imponible, IVA y total, con los documentos incluidos y su origen | ✅ |
| RF-REP-02 / RN-06 | Gasto acumulado frente al valor anual configurado: porcentaje, disponible y excedido | ✅ (los valores los pone el administrador) |
| RF-REP-03 / RN-05 | Retenciones recibidas (renta, IVA e ISD) por periodo fiscal y por agente de retención | ✅ |
| RF-REP-04 | Ventas (facturas menos notas de crédito) y retenciones de compra | ✅ |
| RF-REP-05 | Excel (una hoja por tabla), PDF (A4 horizontal) y CSV | ✅ |
| RF-REP-06 | Panel con gráficos de gasto por categoría y evolución mensual | ✅ |
| RF-REP-07 | Pendientes de revisión, posibles duplicados, totales que no cuadran y escaneos sin registrar | ✅ |
| RF-DOC-05 / RN-03 | Las notas de crédito de compra restan; el Panel y los reportes usan la misma regla | ✅ |

### Decisiones de los reportes (donde el PDF era ambiguo, elegí lo más simple; confírmelas)
- **«Gasto» frente al valor de referencia** = base imponible **+ IVA** (confirmado por Daniel el 08/12/2026).
- Con un mes elegido, la comparación es **acumulada** de enero a ese mes.
- **Nota de crédito**: resta en el mes y año de la factura que modifica. Sin su factura registrada no resta y se avisa.
- Los documentos que **requieren revisión** sí suman, y el reporte dice cuántos son.
- **Duplicados**: como los exactos ya se rechazan al registrar, se listan los que repiten tipo, emisor y número.
- **Totales que no cuadran**: base + IVA distinto del total puede ser legítimo (propina, 10 % de servicio, ICE).
- **CSV**: separador `;` y coma decimal (Excel en español de Ecuador). Todas las tablas van en un solo archivo.
- El **PDF** se genera con código propio (`app/modules/reportes/pdf.py`), sin instalar librerías. Solo muestra caracteres
  del alfabeto latino (tildes y ñ sí; otros alfabetos o emojis salen como «?»).
- Cada exportación queda en la bitácora. El rol **contribuyente** consulta y exporta solo lo suyo, sin la lista de escaneos.

## Fase 4, parte 2 — Facturas escaneadas (RF-OCR)

Sube fotos o escaneos (PDF, JPG, PNG), revisa lo leído junto a la imagen, corrige y valida. Al validar se crea el
documento con origen **Escaneado** y las compras pasan a la clasificación con IA.

### Actualizar (Windows + VS Code)
1. Si el servidor está encendido, deténgalo (**Ctrl+C** en su terminal).
2. Instale lo nuevo (`pypdfium2` y `Pillow`):
   ```powershell
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```
3. Inicie el servidor. La base se actualiza sola (migración `0007`: una columna y dos tablas nuevas, no borra nada).
   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn app.main:app
   ```
Antes de los cambios se copió la base a `respaldos/app_antes_ocr.db` y `respaldos/app_antes_ocr_20261208.db`.

### Cómo se lee cada archivo (siempre lo gratis primero)
1. **Comprobación sin gastar:** tipo real, tamaño, páginas, píxeles y calidad (borrosa, oscura, en blanco, muy pequeña).
2. **PDF con texto** (como un RIDE descargado): se lee en su equipo, gratis.
3. **Tesseract**, si está instalado: gratis, en su equipo.
4. **Visión de OpenAI**: solo si lo anterior no bastó **y** usted marcó «Autorizo enviar la imagen a OpenAI».
   La imagen va completa (con los datos personales que muestre); se pide a OpenAI no guardar la respuesta.

### Costo (estimado con los precios de `IA_PRECIOS`; verifíquelos en OpenAI)
| Detalle | Por página, aprox. | Nota |
|---|---|---|
| `high` (predeterminado) | US$ 0,006 a 0,007 | Lee mejor. Aun así **la clave de 49 dígitos puede leerse mal**: compruébela o déjela vacía |
| `low` | US$ 0,001 | La imagen se reduce mucho; se elige al **Reprocesar** o con `OCR_DETALLE=low` |

Topes: 10 llamadas y US$ 0,05 por lote, 30 llamadas y US$ 0,10 por día (todo el sistema), más los topes mensuales de la
Fase 3. Con detalle alto eso son **unas 8 fotos por lote y 17 al día**; lo que pase del tope no se envía y se puede
reprocesar después (o subir `OCR_LIMITE_LOTE_USD` y `OCR_LIMITE_DIARIO_USD`). Los PDF con texto siguen gratis. Para **no gastar nada**: no marque la casilla, o ponga `OCR_MOTOR=local` en `.env`. Todas las variables `OCR_*`
están en `.env.example`.

### OCR local con Tesseract (opcional)
No hace falta para usar el sistema. Sin él, las fotos se leen con la visión o se completan a mano.
1. Instale Tesseract para Windows (instalador de *UB Mannheim*: <https://github.com/UB-Mannheim/tesseract/wiki>) y marque
   el idioma **Spanish** durante la instalación.
2. Deje la ruta por defecto (`C:\Program Files\Tesseract-OCR`) y reinicie el servidor: se detecta solo. Si lo instaló en
   otra carpeta, ponga la ruta completa a `tesseract.exe` en `OCR_TESSERACT_CMD`.

Este paso **no se probó con Tesseract real** (no está instalado en el equipo donde se construyó); las pruebas lo simulan.

### Cómo probarlo a mano
1. Genere facturas inventadas (use el RUC y nombre de su contribuyente):
   ```powershell
   .\.venv\Scripts\python.exe -m scripts.generar_ejemplos_ocr --ruc 1712345678001 --nombre "Su Contribuyente"
   ```
2. *Facturas escaneadas*: suba `ejemplos_ocr/factura_texto.pdf` **sin** marcar la casilla. Se lee gratis y queda
   «Por revisar». Cambie un dato, pulse **Guardar** y mire el historial. Cambie el total para ver que no cuadra.
3. Corrija y pulse **Validar y registrar**: aparece en *Documentos* y *Panel* como «Escaneado». La clasificación con IA
   gasta un poco de crédito.
4. Suba otra vez el mismo archivo: queda «Duplicado».
5. Suba los `mala_*`: se rechazan con su motivo, sin gastar.
6. Suba `factura_foto.jpg` sin marcar la casilla: queda para completar a mano. Marcándola, hace **una** llamada.

### Prueba opcional con la API real (la corre usted)
Una sola imagen inventada, sin reintentos, tope de US$ 0,02. Muestra la estimación y pide escribir `SI`.
```powershell
.\.venv\Scripts\python.exe -m scripts.probar_ocr_real
```
Con `--detalle low` puede comparar cuántos campos acierta. No toca la base ni aparece en «Consumo de IA».

### RF-OCR: qué quedó cubierto
| RF | Qué hace | Estado |
|---|---|---|
| RF-OCR-01 | Carga individual o por lotes de PDF, JPG y PNG, en segundo plano, con estado por archivo | ✅ |
| RF-OCR-02 | RUC y razón social, número, fecha, autorización o clave, ítems, subtotal, IVA, total y forma de pago | ⚠ Parcial: con la API real, RUC, número, ítems y valores se leyeron bien; la clave de 49 dígitos no es confiable |
| RF-OCR-03 | Imagen junto al formulario editable, con alertas; se conserva lo extraído y cada corrección | ✅ |
| RF-OCR-04 | RUC de 13 dígitos, número 000-000-000000000, clave de 49, fecha, subtotal + IVA = total (1 centavo), ítems | ✅ |
| RF-OCR-05 | Duplicados por clave o por RUC + número + fecha, contra SRI, manual y escaneados; el SRI prevalece | ✅ |
| RF-OCR-06 | Rechaza o advierte imágenes malas con el motivo, sin gastar | ✅ (umbrales calibrados con imágenes inventadas) |
| RF-OCR-07 | Al validar una compra se envía a clasificar; baja confianza queda «Requiere revisión» | ✅ |

### Decisiones de esta parte (donde algo era ambiguo, elegí lo más simple)
- Solo **facturas** (compra o venta). Notas de crédito y retenciones se cargan por SRI o registro manual.
- Nada se registra solo: siempre lo valida una persona.
- Subtotal + IVA debe ser igual al total: una factura con **propina, 10 % de servicio o ICE** no se puede validar aquí.
- Un documento escaneado ya validado **no se edita ni se elimina**: se **anula** (con motivo obligatorio) desde su detalle
  o desde el escaneo. Queda visible como «Anulado», no cuenta en Panel ni reportes y **libera su clave y número** para
  registrar bien la factura (se vuelve a subir el archivo). Es distinto de un manual anulado, que sigue ocupando su número.
- Si después llega el XML del SRI, reemplaza al escaneado (RN-02) y el archivo escaneado se conserva.
- «Eliminar documento» solo aparece en registros **manuales**, y una venta manual no puede tener como cliente al propio
  contribuyente.
- Tras reiniciar el servidor, lo que estaba leyéndose queda en «Error» para que usted pulse **Reprocesar** (nunca gasta
  crédito solo).

## Fase 4 — Registro manual (RF-REG)

Para comprobantes que no vienen del SRI ni de un escaneo: **facturas** (de venta y, por confirmar, de compra), **notas de
crédito de venta** y **retenciones de compra**; a mano o con **Excel**.

### Actualizar (Windows + VS Code)
1. Si el servidor está encendido, deténgalo (**Ctrl+C** en su terminal).
2. Instale lo nuevo (`openpyxl`):
   ```powershell
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```
3. Inicie el servidor. La base se actualiza sola (migración `0006`: agrega columnas y una tabla, no borra nada).
   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn app.main:app
   ```
Antes de los cambios se copió la base a `respaldos/app_antes_fase4.db`.

| Variable (`.env`, opcional) | Por defecto | Para qué |
|---|---|---|
| `REG_PERMITIR_COMPRAS` | `true` | `false` = las facturas manuales solo pueden ser de venta |
| `REG_ADJUNTO_MAX_MB` | `5` | Tamaño máximo del respaldo (tope 10) |
| `REG_EXCEL_MAX_MB` / `REG_EXCEL_MAX_FILAS` | `2` / `1000` | Límites de la importación |

### Cómo probarlo a mano
Use un contribuyente con RUC `1712345678001`. Solo el paso 6 usa la IA (y gasta crédito).
1. *Registro manual → Factura*: tipo **Venta**, RUC `1790012345001`, nombre, fecha, número `001-001-000000100`, una línea con
   base `100` y tarifa 15, IVA `15`, total `115`. Adjunte un PDF. **Guardar**. En el detalle, **Descargar respaldo**.
2. Guarde otra vez la misma factura: se rechaza por duplicada. Pruebe un total `120`, una fecha futura o un RUC terminado en
   `002` para ver los mensajes.
3. *Nota de crédito de venta*: elija la factura, motivo, base `10`, IVA `1.50`, total `11.50`. El detalle de la factura
   muestra el **total neto** (103,50). Una nota de base `200` se rechaza.
4. *Retención de compra*: periodo `10/2026`, Renta, código y porcentaje de su comprobante (p. ej. `312`, `1.75`), base `100`,
   retenido `1.75`, número del comprobante de sustento.
5. *Panel*: aparecen «Ventas registradas» y «Retenciones de compra registradas» (por periodo `10/2026`), con filtro por origen.
   *Documentos*: filtre por **origen = Manual**.
6. (Opcional, usa la IA) Registre una factura con tipo **Compra** (RUC y razón social del proveedor): queda «Pendiente de
   clasificación» hasta que pulse **Clasificar** o **Clasificar pendientes**.
7. En el detalle de un registro manual: **Editar**, **Anular** (pide motivo) y **Eliminar**. En *Configuración → Bitácora*
   verá quién, cuándo y los valores antes → después.
8. *Registro manual → Subir desde Excel*: **Descargar plantilla**, llene 2 filas (una con un error), **Revisar archivo**,
   revise la vista previa y **confirme**.
9. RN-02: cargue en *Sincronización SRI* el XML de un comprobante que ya registró a mano (misma clave, o mismo emisor, tipo y
   número): no se duplica, pasa a origen **SRI** y conserva el adjunto.

### RF-REG: qué quedó cubierto

| RF | Qué se hizo | Estado |
|---|---|---|
| RF-REG-01 | Facturas de venta (formulario y Excel): cliente, identificación, fecha, número, detalle, base por tarifa, IVA y total | ✅ |
| RF-REG-02 | Notas de crédito de venta ligadas a su factura, con motivo | ✅ |
| RF-REG-03 | Retenciones de compra: proveedor, sustento, periodo fiscal, impuesto (renta/IVA), código, porcentaje, base y valor | ✅ |
| RF-REG-04 | Campos obligatorios, identificación, número, fechas, totales (±1 centavo), valor retenido y clave de acceso opcional | ✅ |
| RF-REG-05 / RN-07 | Editar, anular y eliminar con auditoría; nada se borra de la base; lo anulado o eliminado no suma | ✅ |
| RF-REG-06 | Respaldo PDF/PNG/JPG: extensión y contenido, tamaño máximo, nombre aleatorio, cifrado, descarga con permiso | ✅ |
| RF-REG-07 | Origen guardado, mostrado y filtrable en Documentos y Panel | ✅ |
| RN-01 / RN-02 / RN-03 / RN-05 | Sin duplicados · el SRI prevalece · nota ligada sin exceder la factura (y total neto) · periodo del comprobante | ✅ |
| Facturas de **compra** manuales | Se clasifican con la IA de la Fase 3 y suman al gasto | 🟡 Alcance por confirmar (`REG_PERMITIR_COMPRAS`) |

### Formato de las plantillas de Excel
Hoja `Datos`, encabezados exactos (use **Descargar plantilla**). La fila que dice `EJEMPLO` se ignora.

| Tipo | Columnas |
|---|---|
| Factura | `numero, fecha, tipo_operacion, tipo_identificacion, identificacion, nombre, descripcion, cantidad, base_imponible, tarifa_iva, iva, total, clave_acceso` |
| Nota de crédito | `numero, fecha, numero_factura_modificada, motivo, descripcion, cantidad, base_imponible, tarifa_iva, iva, total, clave_acceso` |
| Retención | `numero, fecha, periodo_fiscal, tipo_identificacion, identificacion, proveedor, sustento_numero, sustento_fecha, impuesto, codigo, porcentaje, base_imponible, valor_retenido, clave_acceso` |

- Varias filas con el mismo `numero` = un solo comprobante (en compras, además, mismo RUC). Los datos de cabecera van en la
  primera fila; si otra fila los repite con otro valor, se rechaza el comprobante completo.
- `iva` y `total` son de todo el comprobante. En retenciones el total es la suma de lo retenido.
- Fechas `dd/mm/aaaa`; periodo `MM/AAAA`; tarifa `15` (no un porcentaje con formato de Excel); sin separador de miles.
- `tipo_operacion`: `venta` (o vacío) o `compra`. `tipo_identificacion`: `cedula`, `ruc`, `pasaporte`, `consumidor_final`.
- La vista previa no guarda documentos. Al confirmar se importa solo lo que se mostró como válido (y lo siga siendo). El
  archivo espera **cifrado** hasta 1 hora. Requiere `ENCRYPTION_KEY`.

### Decisiones de la Fase 4 (donde algo era ambiguo, elegí lo más simple)
- **Duplicado (RN-01)**: se **rechaza** (no solo se avisa) el mismo tipo + RUC emisor + número + fecha, o la misma clave. Una
  cédula y su RUC (`…001`) cuentan como el mismo emisor. Un anulado sigue ocupando su número; un eliminado no.
- **Clave de acceso**: opcional; si se escribe, debe tener dígito verificador correcto y coincidir con tipo, RUC emisor,
  número y fecha.
- **El SRI prevalece (RN-02)** también sobre un manual anulado (vuelve a estar vigente); la bitácora guarda los valores
  anteriores. Lo que ya es del SRI no se edita desde Registro manual.
- **Notas de crédito**: solo sobre facturas de venta vigentes del mismo contribuyente (manuales o del SRI), con fecha igual o
  posterior. La factura con notas no se anula ni elimina, y no se le cambia número ni cliente.
- **Identificación**: la cédula se valida con dígito verificador; el RUC, por largo, provincia y terminación `001` (sin dígito
  verificador). Consumidor final solo en facturas de venta. En compras el proveedor exige RUC.
- **Fechas**: ni futuras ni anteriores al 01/01/2000. **Tarifas de IVA**: solo las activas en *Parámetros*.
- **Retenciones**: impuesto renta o IVA; el código se escribe como viene en el comprobante (no hay catálogo: no se inventó).
- **Textos que empiezan con `= + - @`**: se les quitan esos signos iniciales (formulario y Excel) para que nunca actúen como
  fórmula si se exportan. De Excel se leen valores guardados; ninguna fórmula se calcula.
- **Estados**: ventas y retenciones quedan «Pendiente de clasificación», como en las Fases 2 y 3, y **no** se envían a la IA.
  Una compra manual no se clasifica sola; si se cambian sus líneas o proveedor, vuelve a «Pendiente».
- **Anulado**: no se edita ni se puede revertir (se puede eliminar). Reemplazar un adjunto borra el archivo anterior.
- **Permisos**: registran administrador y contador; el rol contribuyente solo consulta y descarga.
- **Documentos del SRI**: el botón «Eliminar documento» de la Fase 2 (borrado lógico) sigue igual; «solo lo manual se edita,
  anula o elimina» se aplica en Registro manual.

## Fase 3 — Clasificación de gastos con IA

> **La API real de OpenAI no se probó**: todas las pruebas automáticas usan una OpenAI simulada y no gastan crédito.
> La primera comprobación con la API real la hace usted (ver «Prueba opcional con la API real»).

### Configurar (Windows + VS Code)
1. Abra la carpeta `sistema_tributario` en VS Code y una terminal (**Terminal → Nueva terminal**).
2. Abra `.env` y agregue (la clave va **solo** ahí; el archivo está en `.gitignore`):
   ```
   OPENAI_API_KEY=pegue-aqui-su-clave
   OPENAI_MODEL=gpt-4o-mini
   ```
   Si no pone `OPENAI_API_KEY`, se usa el token que cada usuario guardó en *Configuración → General* (cifrado).
3. Inicie el servidor (la base se actualiza sola con la migración `0004`, que solo **crea** tablas nuevas):
   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn app.main:app
   ```
No hace falta instalar nada nuevo. En *Configuración → General* verá qué clave está en uso (nunca su valor).

Opciones del `.env` (todas con valor por defecto; reinicie al cambiarlas):

| Variable | Por defecto | Para qué |
|---|---|---|
| `OPENAI_MODEL` | `gpt-4o-mini` | Modelo. Es económico y la documentación de OpenAI indica que admite salida estructurada |
| `OPENAI_REASONING_EFFORT` | (vacío) | Solo para modelos que «razonan» (p. ej. `none` o `low`) |
| `IA_UMBRAL_CONFIANZA` | `0.7` | Por debajo, el documento queda «Requiere revisión» |
| `IA_CATEGORIAS_REVISION` | `Otros / No deducible` | Categorías que, propuestas por la IA, siempre piden revisión |
| `IA_LIMITE_MENSUAL_USD` | `1.00` | Tope **estimado** por usuario y mes |
| `IA_LIMITE_GLOBAL_MENSUAL_USD` | `4.00` | Tope estimado de todo el sistema por mes |
| `IA_PRECIOS` | ver `.env.example` | `modelo:entrada:salida` en US$ por millón de tokens |
| `IA_MAX_DOCUMENTOS_LOTE` / `IA_MAX_ITEMS_LOTE` | `20` / `200` | Tamaño máximo de «Clasificar pendientes» |
| `IA_ITEMS_POR_PETICION` | `30` | Las facturas largas se envían en varias peticiones |
| `IA_TIMEOUT_SEGUNDOS`, `IA_MAX_INTENTOS`, `IA_REINTENTO_SEGUNDOS` | `30`, `3`, `2` | Espera y reintentos (la pausa se duplica) |
| `IA_MAX_INTENTOS_RESPUESTA` | `2` | Intentos si el JSON no es válido |
| `IA_MAX_SALIDA_TOKENS` | `4000` | Tope de salida por petición |

**Precios y topes son estimaciones.** Los precios por defecto se leyeron de la página de precios de OpenAI en diciembre de
2026; verifíquelos en <https://developers.openai.com/api/docs/pricing>. Un modelo sin precio configurado se calcula como
caro (5 / 15) por prudencia. Las llamadas que fallan sin respuesta (p. ej. tiempo agotado) no se suman, aunque OpenAI
podría cobrarlas. El tope que de verdad protege su dinero es el de su cuenta de OpenAI (crédito prepago, sin recarga
automática).

### Cómo probarlo a mano
1. Cree un contribuyente con RUC `1712345678001` y cargue los XML de `ejemplos_xml/` (*Sincronización SRI → Cargar XML manualmente*).
2. *Documentos* → **Clasificar pendientes** (o abra una factura → **Clasificar**). Esto **sí** consume crédito (fracciones de centavo).
3. En el detalle verá categoría, confianza, justificación, origen y la categoría de cada ítem.
4. Cambie la categoría con **Recordar para este proveedor** marcado. En *Reglas* aparece la regla: la próxima factura de
   ese proveedor se clasifica sin consultar a la IA.
5. Para ver «Requiere revisión» sin esperar un caso dudoso, ponga `IA_UMBRAL_CONFIANZA=0.99`, reinicie y reclasifique:
   **Validar** se rechazará hasta que pulse **Revisé: la categoría es correcta** o corrija la categoría.
6. La nota de crédito de ejemplo toma la categoría de su factura. La retención no se clasifica.
7. *Consumo IA* muestra tokens y costo estimado. Con `IA_LIMITE_MENSUAL_USD=0` no se llama a la IA y el documento queda en cola.

### Prueba opcional con la API real (la corre usted)
Clasifica 2 facturas inventadas en una base temporal, con tope de US$ 0,02 y sin reintentos. Lee la clave del `.env` y no
la imprime. Está excluida de las pruebas normales y además exige la variable `IA_PRUEBA_REAL`:
```powershell
$env:IA_PRUEBA_REAL = "1"
```
```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_ia_api_real.py -m api_real -s --tb=short
```
```powershell
Remove-Item Env:IA_PRUEBA_REAL
```

### Qué se envía a OpenAI (RF-IA-01 y RF-IA-10)
Solo: razón social del proveedor y, por cada ítem, descripción, valor sin impuestos e IVA (con `store: false`).
**No** se envían la clave de acceso, el número, la fecha, el RUC del emisor, los datos del receptor o del contribuyente,
códigos de producto, correos, direcciones ni teléfonos. En las descripciones se enmascaran correos, direcciones web,
números de 7 o más dígitos, el nombre y la identificación del receptor y del contribuyente, y lo que sigue a etiquetas como
`paciente:`, `alumno:` o `dirección:`. **El saneado es de mejor esfuerzo**: un nombre de un tercero escrito sin etiqueta
(p. ej. «Pensión de Juan») no se detecta.

### RF-IA: qué quedó cubierto

| RF | Qué se hizo | Estado |
|---|---|---|
| RF-IA-01 | Solo proveedor, ítems y valores (`app/modules/ia/privacidad.py`) | 🟡 La **actividad** del proveedor no viene en el XML del SRI, así que no se envía |
| RF-IA-02 | Categorías permitidas = las **activas** en Parámetros (de fábrica, las 7 del PDF) | ✅ |
| RF-IA-03 | JSON estructurado estricto, validado con Pydantic; reintento y luego «pendiente de revisión manual» | ✅ con IA simulada |
| RF-IA-04 | Categoría por ítem y reparto de base e IVA que suma exacto al centavo | ✅ |
| RF-IA-05 / RN-04 | Umbral configurable; baja confianza no se valida sin revisión de un usuario | ✅ |
| RF-IA-06 | Corrección por documento o ítem, con origen, usuario, fecha e historial | ✅ |
| RF-IA-07 | Reglas por proveedor y contribuyente, antes de la IA; activar, desactivar, borrar | ✅ |
| RF-IA-08 | Tokens y costo estimado por usuario y mes, con topes que se comprueban antes de gastar | ✅ (estimación) |
| RF-IA-09 | Reintentos con espera creciente, cola persistida y mensajes claros | ✅ con errores simulados |
| RF-IA-10 | Sin claves ni datos personales innecesarios; hay pruebas del contenido exacto | 🟡 Ver el límite del saneado |
| RF-DOC-04 | Estados y botón **Validar** | ✅ para gastos (ventas y retenciones no cambian de estado) |
| RF-DOC-06 | Asignar categoría a varios documentos seleccionados (hasta 200) | ✅ |
| RF-DOC-05 | Restar notas de crédito en totales por categoría | ✅ En el Panel y en los reportes |
| RF-SEG-01 | La bitácora registra clasificar, corregir, confirmar, validar, lotes y reglas | ✅ |

### Decisiones de la Fase 3 (donde algo era ambiguo, elegí lo más simple)
- **Se clasifica al pulsar un botón** (uno o en lote), no al importar: así nada gasta crédito sin que usted lo pida.
- **Solo facturas y notas de crédito de compra.** Las ventas no son gasto y las retenciones no se clasifican.
- **Nota de crédito**: hereda la categoría de su factura (ítem por ítem si coincide la descripción; si no, la principal), sin
  consultar a la IA. Sin factura clasificada, espera (o se asigna a mano). Sigue los cambios de su factura salvo que alguien la haya revisado.
- **Categoría del documento** mixto: la de mayor base imponible. **Confianza**: la menor de sus ítems.
- **Revisión**: corregir la categoría o pulsar «Revisé: la categoría es correcta». Después se puede **Validar**.
- **Reclasificar** exige confirmación si la categoría la decidió una persona o el documento está validado. Las reglas siguen
  teniendo prioridad sobre la IA: para consultar a la IA, desactive la regla.
- **Reglas**: por contribuyente y RUC del proveedor; se crean solo al corregir una factura completa con «Recordar» marcado
  (la corrección de un ítem o el cambio masivo no crean reglas). Borrar es borrado lógico.
- **Clave**: `OPENAI_API_KEY` (del `.env` o del entorno de Windows); si no hay, el token de quien pide la clasificación. El
  consumo se carga a esa persona.
- **Cola**: se procesa de uno en uno en segundo plano. Tras reiniciar el servidor no se reanuda sola (gastaría crédito):
  pulse «Clasificar pendientes».
- El mes del consumo se cuenta en hora UTC.


## Fase 1 — Qué RF quedó cubierto

| RF | Qué se hizo | Estado |
|---|---|---|
| RF-USR-01 | Registro, inicio y cierre de sesión (se conservó). El primer usuario registrado es administrador. | ✅ Cubierto |
| RF-USR-02 | CRUD de contribuyentes por usuario (cédula 10 / RUC 13, nombres o razón social, tipo), con validación y pantalla conectada. | ✅ Cubierto |
| RF-USR-03 | Usuario y clave del SRI guardados **cifrados (Fernet)** y solo si el titular dio su consentimiento. | ✅ Cubierto |
| RF-USR-04 | Configuración: token de OpenAI cifrado + botón **Probar conexión** (sin token avisa con un mensaje claro). | ✅ Cubierto |
| RF-USR-05 | Roles administrador, contador/operador y contribuyente (solo consulta) en rutas y menú. | ✅ Cubierto |
| RF-USR-06 | Parámetros editables por el administrador: las 7 categorías, porcentajes de IVA y valores de referencia anuales. | ✅ Cubierto |
| RF-SEG-01 | Bitácora de auditoría (solo se agrega, no se edita) y borrado lógico (RN-07). | ✅ Audita usuarios, contribuyentes, credenciales, consentimientos, token, parámetros, documentos, sincronizaciones, (Fase 3) clasificaciones y (Fase 4) altas, cambios, anulaciones, adjuntos e importaciones del registro manual. |
| RF-SEG-02 | Cifrado en reposo de credenciales, token y **archivos** (`app/security/archivos.py`). | ✅ En la Fase 2 ya se usa con los XML/RIDE de los documentos; las facturas escaneadas también se guardan cifradas. |
| RF-SEG-03 | Registro de consentimiento: fecha, versión del texto y huella del texto aceptado; se puede revocar. | ✅ Cubierto |
| RF-SEG-04 | Cierre por inactividad (verificado en servidor, 30 min) y bloqueo tras intentos fallidos (5 → 15 min). | ✅ Cubierto y verificado con pruebas |
| RF-SEG-05 | Respaldo de la base y de los archivos: automático con el servidor encendido y a mano (`python -m scripts.respaldo`). | ✅ Para respaldar con el servidor apagado, prográmelo en Windows (ver abajo). |
| RF-SEG-06 | Exportar (JSON) o eliminar los datos y credenciales de un titular, desde la pantalla del contribuyente. | ✅ Cubierto |

## Fase 2 — Qué RF quedó cubierto

| RF | Qué se hizo | Estado |
|---|---|---|
| RF-SRI-01 | Inicio de sesión automático en el portal con las credenciales cifradas del contribuyente (Playwright, `app/modules/sri/portal/`). | 🟡 Hecho y probado con el **portal simulado**; **no verificado con el SRI real** |
| RF-SRI-02 | Elegir tipo: facturas de compra, retenciones de ventas (recibidas) y notas de crédito de compras. | 🟡 Igual: simulado sí, real no |
| RF-SRI-03 | Filtrar por año, mes («todo el año») y rango de fechas de emisión. El rango se recorre mes a mes y se filtra por la fecha de cada fila. | 🟡 Igual: simulado sí, real no |
| RF-SRI-04 | Descarga XML y, si existe, RIDE (PDF); ambos se guardan **cifrados** como respaldo original. | ✅ Cubierto (carga manual y simulador) |
| RF-SRI-05 | Lectura del XML **sin IA**: RUC y razón social del emisor, número, clave de acceso, fecha, ítems, base imponible, IVA y total. Factura, nota de crédito y retención (v1.0.0 y v2.0.0), con o sin sobre `<autorizacion>`. | ✅ Cubierto, con XML de ejemplo que sigue la estructura oficial; **pruébelo con XML reales suyos** |
| RF-SRI-06 | Sin duplicados por clave de acceso (49 dígitos, con dígito verificador): restricción única en la base y no se descarga lo que ya existe. | ✅ Cubierto |
| RF-SRI-07 | Detecta credenciales rechazadas, captcha, cambio del portal, sesión caída y errores 5xx/429; reintenta de forma controlada (3 intentos, pausas de 5 s y 10 s) solo lo que es temporal; el resto se detiene y **avisa** («Se requiere su intervención» con botones Reintentar / Entendido). | 🟡 Hecho y probado con el simulador; la detección del captcha real depende de los selectores. El aviso es dentro de la aplicación (no envía correos) |
| RF-SRI-08 | Ejecución manual («Sincronizar ahora») y programada diaria, semanal o mensual (pausar/reanudar). | ✅ Cubierto (corre mientras el servidor está encendido) |
| RF-SRI-09 | Bitácora por sincronización: fecha y hora, usuario, tipo, descargados, duplicados, errores, resultado y detalle de cada error. | ✅ Cubierto |
| RF-SRI-10 | Cada nota de crédito se liga a la factura que modifica (emisor + número del documento modificado), aunque llegue antes que la factura. | ✅ Cubierto |
| RF-DOC-01 | Listado con filtros por tipo, fechas, categoría, estado, origen y contribuyente; paginado. | ✅ Cubierto (el filtro de categoría incluye facturas mixtas) |
| RF-DOC-02 | Búsqueda por RUC, razón social, número o clave de acceso. | ✅ Cubierto |
| RF-DOC-03 | Detalle con ítems/retenciones y descarga del XML y RIDE originales (descifrados al vuelo). | ✅ Cubierto |
| RF-DOC-04 | Estados (pendiente de clasificación, clasificado, requiere revisión, validado). | ✅ Con la Fase 3 (todo documento nuevo queda «Pendiente de clasificación») |
| RF-DOC-05 | Restar las notas de crédito en los totales por categoría. | ✅ Panel y *Reportes → Gastos por categoría* |
| RF-DOC-06 | Reclasificar varios documentos a la vez. | ✅ Con la Fase 3 |
| RF-SEG-01 | Auditoría de documentos: quién creó, restauró o eliminó cada uno (y cada sincronización). | ✅ La clasificación se audita desde la Fase 3 |
| RF-SEG-02 | XML y RIDE de los documentos cifrados en disco. | ✅ Cubierto |
| RF-SEG-06 | La exportación del titular incluye sus documentos; **eliminar sus datos** borra los archivos originales y anonimiza los documentos. | ✅ Cubierto |
| RN-01, RN-02, RN-03, RN-05 (periodo fiscal) y RN-07 | Clave única; el XML del SRI prevalece sobre lo manual o escaneado; nota de crédito ligada a factura y restada en el gasto; retención con su periodo fiscal; borrado lógico de documentos. | ✅ |
| Rendimiento | Lotes de 500+ comprobantes en segundo plano: la web sigue respondiendo (probado: 600 XML cargados en ~10 s con la página abierta; 520 comprobantes con el navegador real). | ✅ |

## Fase 2 — Cómo probarlo (de más fácil a más real)

**Primera vez** (instala lo nuevo: Playwright y defusedxml, y el navegador Chromium que usa la sincronización):
```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium
```
Al iniciar el servidor, la base se actualiza sola (migración `0003`). Antes de actualizar una base con datos reales se hizo una copia en `respaldos/`.

### A) Cargar XML a mano (no necesita portal ni credenciales)
1. Cree un contribuyente (p. ej. RUC `1712345678001`). Si va a probar con los ejemplos, use **ese** RUC.
2. En la carpeta `ejemplos_xml/` hay 4 XML y 1 PDF listos. Para otro RUC: `.\.venv\Scripts\python.exe -m scripts.generar_ejemplos_xml --ruc SU_RUC`.
3. *Sincronización SRI → Cargar XML manualmente*: seleccione **todos** los archivos de `ejemplos_xml/` → **Importar**.
4. En la bitácora aparece «Completada» (4 nuevos). Vuelva a importar: «4 duplicados omitidos».
5. *Documentos*: verá la factura, la nota de crédito (en negativo) y la retención; abra la nota de crédito y pulse **Ver la factura relacionada**; en la factura, descargue el XML y el RIDE.
También acepta un `.zip` con cientos de XML (con sus PDF del mismo nombre): se procesa en segundo plano.

### B) Con el portal simulado (prueba la sincronización completa, con navegador real)
1. En una terminal: `.\.venv\Scripts\python.exe -m scripts.portal_simulado --ruc 1712345678001 --cantidad 40`
2. En `.env` ponga `SRI_PORTAL=simulado` y reinicie el servidor. La pantalla mostrará «Modo de práctica».
3. En el contribuyente (RUC `1712345678001`) → *Editar* → credenciales del SRI: usuario `demo`, clave `demo` (y el consentimiento).
4. *Sincronización SRI*: tipo «Facturas de compra», año 2026, mes **Noviembre** → **Sincronizar ahora**. La bitácora se actualiza sola.
5. Repita con «Notas de crédito» y «Retenciones»; pruebe una **frecuencia** (queda en «Programaciones» con su próxima fecha).
6. Para provocar problemas: reinicie el simulador con `--captcha` (verá «Se requiere su intervención»), `--fallos-503 2` (se reintenta y termina), `--expirar-sesion 3` (se recupera sin duplicar), `--portal-cambiado` (avisa qué selector ajustar).

### C) Con el portal real (solo usted, con sus propias credenciales)
Antes lea «SRI real: descargar por claves de acceso», al inicio: es la vía recomendada. Lo siguiente es experimental.

1. `SRI_PORTAL=real` (valor por defecto) y, para ver lo que hace el navegador, `SRI_HEADLESS=false`.
2. Guarde **usted mismo** las credenciales en el contribuyente (con el consentimiento del titular). Nadie más debe escribirlas.
3. Haga una primera sincronización de un mes pequeño. Lo más probable es que falle con un mensaje como «No se encontró en el portal el elemento «login_usuario»»: ajuste los selectores (siguiente sección) y repita.
4. Si el portal muestra un captcha: con `SRI_HEADLESS=false` y `SRI_ESPERA_MANUAL_SEGUNDOS=120`, el sistema espera a que **usted** lo resuelva en la ventana del navegador; si no, se detiene y avisa. **Nunca** intenta resolverlo ni evitarlo.

### Cómo ajustar los selectores (sin tocar el código)
Todo lo que depende del aspecto del portal está en `app/modules/sri/portal/selectores.py` (direcciones, campos de inicio de sesión, filtros, tabla de resultados, enlaces XML/PDF, botón «siguiente», captcha). Para cambiar algo:
1. Copie `config/sri_selectores.ejemplo.json` a `config/sri_selectores.json` y deje **solo** las líneas que quiera cambiar, p. ej. `{"login_usuario": "#miCampo", "consulta_buscar": "button#consultar"}`.
2. Reinicie el servidor (se leen al iniciar cada sincronización: basta con volver a sincronizar).
3. Con `SRI_DIAGNOSTICO=true`, cuando el portal cambie se guarda una captura en `diagnostico_sri/` para ver qué había en pantalla (puede mostrar datos personales: bórrela después).
Un campo mal escrito en el JSON se avisa con la lista de los válidos.

### Cómo funciona por dentro
- **Segundo plano**: el botón responde de inmediato; un grupo de hilos ejecuta la sincronización y la carga de lotes. Mientras corre, la bitácora se refresca sola. Un solo recorrido del portal a la vez.
- **Programación**: un planificador revisa cada 30 s. Cada ejecución programada descarga desde el día 1 del mes anterior hasta hoy y omite lo ya descargado. Si el servidor estuvo apagado, ejecuta **una** vez al volver. Las horas son las del servidor. **Solo corre si el servidor está encendido**. Una programación se pausa sola si pide intervención (captcha, credenciales, cambio del portal) para no insistir cada día.
- **Reinicio del servidor**: lo que estaba en cola se retoma; lo que estaba en curso queda «Fallida (interrumpida)» y se puede repetir sin duplicar nada.
- **Reintentos**: solo errores temporales (portal caído, 5xx/429, sesión caída). **Credenciales rechazadas y captcha no se reintentan** (repetirlos podría bloquear la cuenta del SRI).
- **Credenciales**: se descifran en memoria solo durante la sincronización; los mensajes de error se limpian de ellas antes de guardarse (hay pruebas).

## Riesgos y condiciones de uso del SRI (léalo)
- **Condiciones de uso**: el SRI ofrece este servicio para uso personal del contribuyente a través de su portal; **no ofrece una API pública** para estos comprobantes. La automatización (web scraping) con la clave de un contribuyente puede ir contra los términos de uso del portal y, si el SRI lo detecta, **podría limitar o bloquear la cuenta**. No se revisaron los términos vigentes del SRI desde este entorno: **revíselos usted** o consulte con el SRI antes de usarlo con cuentas de clientes. Úselo solo con consentimiento expreso del titular (el sistema lo exige y lo registra).
- **Captcha**: el portal puede pedirlo en cualquier momento (y es probable en la consulta de comprobantes). El sistema **no lo elude**: se detiene, avisa y espera su intervención. Esto puede volver la sincronización diaria poco confiable; la alternativa más estable es **descargar usted los XML** desde el portal (o con el SRI) y cargarlos con la opción A (admite `.zip`).
- **Cambios del portal**: el SRI puede cambiar su sitio sin aviso; los selectores sin verificar y las pruebas contra un simulador no garantizan que hoy funcione. El sistema lo detecta y lo dice, pero alguien tendrá que ajustar.
- **Bloqueo por intentos fallidos**: por eso no se reintentan las credenciales rechazadas, y se hace un solo recorrido a la vez.
- **Credenciales**: se guardan cifradas (Fernet), nunca se muestran ni se escriben en bitácoras, mensajes o logs. Si se pierde `ENCRYPTION_KEY`, hay que volver a registrarlas y no se podrán abrir los XML/PDF ya guardados.
- **Datos**: los XML y PDF contienen datos personales; están cifrados en disco, se entregan solo a quien tiene permiso sobre el contribuyente y siempre como descarga.

## Cómo ejecutarlo (Windows + VS Code)

1. Abra la carpeta `sistema_tributario` en VS Code y abra una terminal (**Terminal → Nueva terminal**, PowerShell).
2. Primera vez (instalar lo que falta): 
   ```powershell
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```
3. Cree el archivo `.env` (si no existe) copiando `.env.example` y genere la clave de cifrado:
   ```powershell
   Copy-Item .env.example .env
   .\.venv\Scripts\python.exe -m scripts.generar_clave
   ```
   Pegue la clave que imprime en `ENCRYPTION_KEY=` dentro de `.env` y cambie `SECRET_KEY` por un texto largo.
   **Guarde `ENCRYPTION_KEY` en un lugar seguro: sin ella no se pueden leer las credenciales ni los archivos cifrados.**
4. Inicie el servidor:
   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn app.main:app
   ```
5. Abra <http://127.0.0.1:8000>.

Las tablas se crean/actualizan solas con **Alembic** al iniciar. También puede hacerlo a mano: `.\.venv\Scripts\python.exe -m alembic upgrade head`.
Si su base ya existía de la entrega anterior, se conserva y el usuario más antiguo pasa a **administrador**.

Variables (`.env`): `SECRET_KEY`, `ENCRYPTION_KEY`, `DATABASE_URL`, `SESSION_MAX_AGE_MINUTES`, `MAX_FAILED_ATTEMPTS`,
`LOCK_MINUTES`, `COOKIE_SECURE`, `FILES_DIR`, `BACKUP_DIR`, `RESPALDO_CADA_HORAS`, `RESPALDO_CONSERVAR`. Con HTTPS ponga `COOKIE_SECURE=true`.
Variables del registro manual (`REG_*`) y de las facturas escaneadas (`OCR_*`): ver sus secciones y `.env.example`.
Variables del módulo SRI (`SRI_PORTAL`, `SRI_HEADLESS`, `SRI_ESPERA_MANUAL_SEGUNDOS`, `SRI_TIMEOUT_SEGUNDOS`, `SRI_MAX_INTENTOS`, `SRI_REINTENTO_SEGUNDOS`, `SRI_PLANIFICADOR`, `SRI_DIAGNOSTICO`): ver `.env.example`.

### PostgreSQL más adelante
Instale `pip install "psycopg[binary]"` y ponga `DATABASE_URL=postgresql+psycopg://usuario:clave@localhost:5432/tributario`;
luego `alembic upgrade head`. Las migraciones y los modelos usan solo tipos estándar. El respaldo usa `pg_dump` en ese caso.

## Pruebas automáticas

```powershell
.\.venv\Scripts\python.exe -m pytest -n 6         # las rápidas, en paralelo (unos 4 min)
.\.venv\Scripts\python.exe -m pytest -m ui         # interfaz en un navegador real (~2 min)
.\.venv\Scripts\python.exe -m pytest -m lento      # + 520 comprobantes con el navegador real (~3 min más)
```
Por defecto corren **725 pruebas** con una base temporal: no tocan sus datos, ni el portal real, ni OpenAI (cualquier intento de
conexión fuera de su equipo hace fallar la prueba). Quedan fuera la lenta (`-m lento`), las de interfaz (`-m ui`, 31) y la de la API real (`-m api_real`). Para
probar solo la Fase 3: `.\.venv\Scripts\python.exe -m pytest tests/test_ia_clasificacion.py tests/test_ia_privacidad.py tests/test_ia_errores_cola.py tests/test_ia_endpoints.py`.
Qué prueba cada archivo:

| Archivo | Requerimientos |
|---|---|
| `tests/test_ia_clasificacion.py` | RF-IA-02..07, RN-03/04: JSON válido e inválido, categoría y confianza fuera de rango, reintento y revisión manual, umbral, validación, caché, correcciones e historial, reglas, reparto por ítem al centavo, notas de crédito |
| `tests/test_ia_privacidad.py` | RF-IA-01/10: contenido exacto que se envía, enmascarado de datos personales, de dónde sale la clave y que no aparece en pantallas, logs ni base |
| `tests/test_ia_errores_cola.py` | RF-IA-08/09: 429, 5xx, timeout, sin red, 401, sin saldo, cola sin pérdidas, segundo plano, topes de consumo y de lote |
| `tests/test_ia_endpoints.py` | Otro usuario no ve ni modifica nada, roles, sesión, CSRF, cambio masivo, pantallas y escapado |
| `tests/test_ia_api_real.py` | Opcional, con la API real (excluida por defecto) |
| `tests/test_registro_validaciones.py` | RF-REG-04: cédula, RUC, numeración, fechas, periodo, clave de acceso, totales, retenciones, textos tipo fórmula |
| `tests/test_registro_manual.py` | RF-REG-01/02/03/05/07, RN-01/03/05/07, permisos entre usuarios, roles, sesión, CSRF, escapado |
| `tests/test_registro_sri_ia.py` | RN-02 (el SRI prevalece) e integración con la IA simulada: compra sí, venta y retención no |
| `tests/test_registro_adjuntos.py` | RF-REG-06: extensión falsa, tamaño, cifrado, rutas maliciosas, descarga ajena |
| `tests/test_registro_edicion.py` | Editar con el formulario tal como lo arma la pantalla: clave vacía o propia, clave o número ajenos |
| `tests/test_registro_excel.py` | Plantillas, vista previa y confirmación, errores por fila y columna, archivos inválidos o enormes, inyección de fórmulas |
| `tests/test_ajustes_pdf.py` | Sección 3, RN-02, RF-DOC-05/RN-03, RF-USR-04 y RF-SEG-05 |
| `tests/test_reportes.py` | RF-REP-01..07 y RF-DOC-05: cifras, filtros, las tres exportaciones, textos tipo fórmula, panel, permisos entre usuarios y roles |
| `tests/test_ocr_carga.py` | RF-OCR-01/06: formatos, firma falsa, tamaño, páginas, píxeles, calidad, lotes, permisos entre usuarios, CSRF |
| `tests/test_ocr_extraccion.py` | RF-OCR-02: orden de motores, visión simulada, respuestas no válidas, consentimiento de envío, topes de gasto |
| `tests/test_ocr_revision.py` | RF-OCR-03/04/05/07, RN-01/02/04/07: corrección con historial, validaciones, duplicados, clasificación, derechos del titular |
| `tests/test_ocr_script_real.py` | El script de la prueba real, con la API simulada: confirmación, tope y una sola llamada |
| `tests/test_pendientes_menores.py` | No venderse a sí mismo; «Eliminar» solo para registros manuales |
| `tests/test_login.py` | RF-USR-01, RF-SEG-04 (bloqueo) |
| `tests/test_contribuyentes.py` | RF-USR-02 (validación, aislamiento entre usuarios, borrado lógico, XSS, CSRF) |
| `tests/test_credenciales_sri.py` | RF-USR-03, RF-SEG-02, RF-SEG-03 (cifrado, consentimiento, sin clave de cifrado, secretos fuera de bitácora y logs) |
| `tests/test_openai_token.py` | RF-USR-04 (formato, cifrado, probar con OpenAI simulado: 200/401/429/500/sin red/sin token) |
| `tests/test_roles.py` | RF-USR-05 (menú y rutas por rol, solo consulta, último administrador, primer usuario = administrador) |
| `tests/test_parametros.py` | RF-USR-06 (7 categorías, IVA, valores de referencia, solo administrador edita) |
| `tests/test_auditoria.py` | RF-SEG-01 (qué/quién/cuándo, bitácora inmodificable, pantalla del administrador) |
| `tests/test_sesion_inactividad.py` | RF-SEG-04 (cierre por inactividad con reloj simulado, desbloqueo) |
| `tests/test_cifrado_archivos.py` | RF-SEG-02 (texto y archivos cifrados, clave incorrecta, rotación de claves, archivo alterado) |
| `tests/test_respaldo.py` | RF-SEG-05 |
| `tests/test_titular.py`, `tests/test_titular_documentos.py` | RF-SEG-06 (también con documentos: exportar y eliminar archivos originales) |
| `tests/test_migraciones.py` | Alembic: esquema = modelos (incluye las tablas de la Fase 2), base antigua se actualiza sin perder datos |
| `tests/test_sri_parser.py` | RF-SRI-05 y RN-01: clave de 49 dígitos y dígito verificador, factura/nota de crédito/retención (v1 y v2), con y sin sobre, rechazo de XML dañado, de otro tipo, con DTD/«billion laughs», demasiado grande o con clave que no coincide |
| `tests/test_documentos_importacion.py` | RF-SRI-04/06/10, RN-01/03, RF-DOC, RF-SEG-01/02: cifrado en disco, duplicados, restauración tras borrado lógico, comprobantes ajenos, ZIP, nota de crédito antes/después de su factura, permisos por rol, CSRF, filtros y búsqueda (incluidos intentos de inyección), paginación y **lote de 600 en segundo plano sin bloquear la web** |
| `tests/test_sri_sincronizacion.py` | RF-SRI-01..03, 07..09 con un portal falso: bitácora, no re-descargar, RIDE opcional, tipos y rangos, filtros inválidos, reintentos con pausas, sesión caída sin recontar, captcha / credenciales / cambio de portal (sin reintentar y con aviso), **credenciales fuera de mensajes y logs**, programación (cálculo, vencimiento, pausa automática, servidor apagado), recuperación tras reinicio, 520 comprobantes |
| `tests/unit/` | Marca (CSS = `app/marca.py`, contraste WCAG, sin CDN), PDF y Excel con la marca, entornos |
| `tests/test_dependencias.py` | Inyección de dependencias, fábrica de la app, producción insegura no arranca |
| `tests/ui/` | Interfaz con Playwright: 360/768/1280 px, consola, etiquetas, Ctrl+K, modo oscuro, gráficos, confirmaciones, roles |
| `tests/test_sri_playwright.py` | RF-SRI-01..04 y 07 con **Chromium real contra el portal simulado**: login, páginas, descarga XML/PDF, filtros, captcha (y espera manual), 503, sesión que expira, portal cambiado, selector corregido por JSON, credenciales malas, navegador no instalado |

## Cómo probar cada requerimiento a mano

1. **RF-USR-01** — Entre a `/registro` y cree una cuenta (la primera es administrador). Cierre sesión y vuelva a entrar.
2. **RF-USR-02** — *Contribuyentes → + Nuevo contribuyente*. Pruebe un RUC de 13 dígitos, una cédula de 10 y datos inválidos (letras, 11 dígitos, nombre vacío) para ver los mensajes. Edite y elimine.
3. **RF-USR-03 / RF-SEG-03** — En *Editar* un contribuyente, sección «Credenciales del portal del SRI»: sin marcar el consentimiento no deja guardar; al marcarlo y guardar, el estado pasa a «Configuradas» y se registra fecha y versión. La clave nunca se vuelve a mostrar. «Revocar consentimiento» borra las credenciales.
4. **RF-USR-04** — *Configuración → General*. Pulse **Probar conexión** sin token: aparece «Aún no hay un token guardado». Guarde un token `sk-...` y pruebe de nuevo (con un token inventado, OpenAI lo rechaza y se muestra el aviso; con uno real, «Conexión correcta»).
5. **RF-USR-05** — Como administrador: *Configuración → Usuarios y roles*, cambie un usuario a «Contribuyente». Entre con ese usuario: el menú solo muestra Panel, Contribuyentes, Documentos y Reportes, no ve botones de editar y las demás rutas muestran «Acceso denegado». Para que vea contribuyentes, ponga su correo en el campo «Correo del titular».
6. **RF-USR-06** — *Configuración → Parámetros*: agregue/renombre/desactive categorías, agregue IVA y elija el predeterminado, guarde valores de referencia por año y categoría. Con un usuario contador la pantalla es de solo lectura.
7. **RF-SEG-01** — *Configuración → Bitácora* (administrador): cada acción anterior aparece con usuario, fecha, IP y detalle. Al eliminar un contribuyente la fila se conserva en la base marcada como eliminada (borrado lógico).
8. **RF-SEG-02** — Mire la base: `credenciales_sri` y `usuarios.openai_token_cifrado` solo contienen texto cifrado que empieza con `gAAAA`.
9. **RF-SEG-04** — Deje la sesión sin usar más de 30 minutos (o ponga `SESSION_MAX_AGE_MINUTES=1` en `.env`, reinicie y espere 1 min): la siguiente acción lo envía al login con el aviso. Para el bloqueo, falle la contraseña 5 veces.
10. **RF-SEG-05** — `.\.venv\Scripts\python.exe -m scripts.respaldo` crea `respaldos/respaldo_FECHA.zip` (base + archivos cifrados). `--conservar 10` mantiene los 10 últimos. Para programarlo todos los días a las 2:00 en Windows:
    ```powershell
    schtasks /Create /SC DAILY /ST 02:00 /TN "RespaldoTributario" /TR "cmd /c cd /d C:\ruta\a\sistema_tributario && .venv\Scripts\python.exe -m scripts.respaldo --conservar 14"
    ```
    El respaldo **no incluye** `.env` ni la clave de cifrado: guárdelos aparte. Para restaurar, descomprima el .zip y copie `base_de_datos.sqlite` a `data/app.db` y la carpeta `archivos/` a `data/archivos/`.
11. **RF-SEG-06** — En *Editar* un contribuyente, sección «Derechos del titular»: **Exportar** descarga un JSON; **Eliminar datos del titular** (escribiendo ELIMINAR) borra credenciales y anonimiza el registro.

## Reglas de seguridad aplicadas
- Contraseñas con argon2; sesión firmada, `HttpOnly`, `SameSite=Lax`; token **CSRF** en todos los formularios POST.
- Credenciales del SRI, token de OpenAI y archivos: cifrados con Fernet; la clave solo vive en `ENCRYPTION_KEY` (admite varias claves separadas por coma para rotarla: la primera cifra, todas descifran).
- Nunca se muestran ni se registran credenciales o tokens: ni en pantallas, ni en la bitácora, ni en los logs, ni en los mensajes de error (hay pruebas que lo verifican).
- Todas las entradas se validan en el servidor (largos, formato, rangos); la plantilla escapa el HTML.
- Cada contribuyente solo lo ve su dueño (o el administrador); otro usuario recibe 404.

## Decisiones que tomé donde el PDF era ambiguo (lo más simple)
- **Token de OpenAI por usuario** (cada contador guarda el suyo), no uno global del sistema.
- **Valores de referencia anuales por año y categoría**, sin valores precargados: los define el administrador (no inventé cifras legales). Por defecto: IVA 0 %, 5 % y 15 % (predeterminado 15 %).
- **Rol «contribuyente»**: ve (solo lectura) los contribuyentes cuyo «correo del titular» coincide con su correo.
- **Cédula/RUC**: se valida largo, solo dígitos, provincia (01–24 o 30) y que el RUC no termine en 000; **no** se valida el dígito verificador (módulo 10/11).
- **Exportación del titular**: incluye sus datos y el estado de las credenciales, pero **no** el valor del usuario/clave del SRI (para cumplir «nunca mostrar credenciales»).
- **Eliminar contribuyente** es borrado lógico y borra sus credenciales; **Eliminar datos del titular** además anonimiza nombre e identificación. La bitácora se conserva sin datos personales.
- El respaldo periódico se programa con el Programador de tareas de Windows (el script no se agenda solo).

### Decisiones de la Fase 2 (donde algo era ambiguo, elegí lo más simple)
- **Clave de acceso única por contribuyente** (no global): el mismo comprobante puede estar en el comprador y en el vendedor si ambos usan el sistema. La clave es opcional solo para documentos manuales/escaneados futuros.
- **Un comprobante debe pertenecer al contribuyente**: su RUC/cédula tiene que ser el emisor o el receptor; si no, se rechaza (evita cargar XML ajenos por error). Cédula y RUC de persona natural se consideran la misma persona (10 primeros dígitos).
- **Compra o venta**: factura/nota de crédito donde el contribuyente es el receptor = compra; donde es el emisor = venta. Retención donde es el sujeto retenido = «retención de ventas» (recibida).
- **Importes de la retención**: base e IVA en 0 y *total = total retenido*; el detalle (renta/IVA/ISD, código, %, base, documento sustento) va en las líneas. **Notas de crédito**: se guardan en positivo y se muestran restando.
- **Estado inicial**: todo documento nuevo es «Pendiente de clasificación» (también las retenciones); no se marca nada como validado sin revisión.
- **Programación**: la frecuencia toma el día de la semana o del mes en que se crea (el día del mes se limita a 28) y la hora que usted ponga; ver «Cómo funciona por dentro». Una programación activa por contribuyente y tipo.
- **Solo se admiten** facturas, notas de crédito y retenciones; notas de débito, guías de remisión y liquidaciones de compra se rechazan con un mensaje claro.
- **Aviso de intervención**: se muestra en la pantalla de sincronización (no hay correo ni notificaciones del sistema operativo).
- **Base de datos**: SQLite pasa a modo WAL con espera de 30 s para que la web y las tareas en segundo plano no se estorben.

## Estructura

```
sistema_tributario/
├── alembic/ y alembic.ini     # Migraciones (0001 base, 0002 Fase 1, 0003 Fase 2: documentos y sincronización, 0004 Fase 3: IA, 0005 token verificado, 0006 Fase 4: registro manual, 0007 facturas escaneadas)
├── app/
│   ├── main.py (crear_app), config.py (APP_ENV), dependencias.py, marca.py, database.py, migraciones.py, menu.py, templating.py
│   ├── models/                # usuario, contribuyente (+credencial, consentimiento), parametros, auditoria, documento (+ítems, sincronización, programación, importación de Excel), ia, escaneo (+versiones)
│   ├── modules/usuarios/      # lógica: contribuyentes, titular, parametros, openai_token, consentimiento
│   ├── modules/documentos/    # servicio: importar XML (cifrado, duplicados, notas de crédito), listar, buscar, eliminar
│   ├── modules/ia/            # cliente (OpenAI), privacidad, esquemas, consumo, servicio, cola
│   ├── modules/registro/      # validaciones, formularios, servicio, adjuntos, excel, importacion
│   ├── modules/ocr/           # lectura, calidad, texto, tesseract, vision, limites, extraccion, revision, servicio, cola
│   ├── modules/reportes/      # consultas, exportar (Excel/CSV), pdf, panel (datos de los gráficos)
│   ├── modules/sri/           # clave_acceso, parser (XML sin IA), ejemplos, sincronizacion, programacion, trabajos, simulador
│   │   └── portal/            # selectores (ajustables), playwright_portal (adaptador), errores, base (contrato)
│   ├── routers/               # auth, contribuyentes, configuracion, sincronizacion, documentos, ia, registro, escaneadas, reportes, pantallas (panel)
│   ├── security/              # passwords, csrf, sesion, roles, cifrado, archivos, auditoria
│   ├── templates/ y static/   # static/vendor: Bootstrap, iconos, SweetAlert2, Chart.js · static/marca: logos SVG
│   ├── recursos/fuentes_pdf/  # fuentes de la marca incrustadas en el PDF
├── docs/MANUAL_DE_MARCA.md   # logo, paleta, contraste, tipografía, tono
├── config/                    # sri_selectores.ejemplo.json (copie a sri_selectores.json para ajustar)
├── ejemplos_xml/              # XML y PDF de ejemplo para la carga manual
├── scripts/                   # respaldo.py, generar_clave.py, portal_simulado.py, generar_ejemplos_xml.py, generar_ejemplos_ocr.py, probar_ocr_real.py, datos_demo.py, servidor_demo.py, capturas.py
├── tests/                     # 725 pruebas (unit/, integración, ui/ con 31 de interfaz, + 1 lenta y 1 con la API real)
└── requirements.txt
```
