"""Facturas escaneadas (RF-OCR). Piezas:

- lectura    abrir PDF/imagen con límites, capa de texto, vista previa
- calidad    RF-OCR-06, sin gastar en IA
- datos      la forma de los datos extraídos (común a todos los motores)
- texto      lectura gratuita del texto (PDF o Tesseract)
- motores    Tesseract local y visión de OpenAI
- limites    topes de gasto por lote y por día
- extraccion decide qué motor usar (siempre el más barato que sirva)
- revision   RF-OCR-04 y 05: coherencia y duplicados
- servicio   cargar, corregir, validar, descartar, reprocesar
- cola       procesamiento en segundo plano
"""
