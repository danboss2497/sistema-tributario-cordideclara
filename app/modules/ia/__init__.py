"""Módulo IA (RF-IA): clasificación de gastos por categoría con OpenAI.

- cliente.py     llamada a la API (reintentos, errores, salida estructurada)
- privacidad.py  qué datos se envían y cómo se sanean (RF-IA-01 / RF-IA-10)
- esquemas.py    esquema JSON y validación Pydantic de la respuesta (RF-IA-03)
- consumo.py     tokens, costo estimado y límites mensuales (RF-IA-08)
- servicio.py    clasificar, corregir, validar, reglas por proveedor, distribución de montos
- cola.py        cola persistida y procesamiento en segundo plano (RF-IA-09)
"""
