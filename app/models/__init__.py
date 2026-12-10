# Importar todos los modelos aquí los registra en Base.metadata (lo usa Alembic).
from app.models.usuario import Usuario  # noqa: F401
from app.models.contribuyente import Consentimiento, Contribuyente, CredencialSRI  # noqa: F401
from app.models.parametros import Categoria, PorcentajeIVA, ValorReferencia  # noqa: F401
from app.models.auditoria import Auditoria  # noqa: F401
from app.models.documento import (Documento, DocumentoItem, ImportacionExcel, ProgramacionSync,  # noqa: F401
                                  Sincronizacion)
from app.models.ia import (Clasificacion, ClasificacionItem, ColaIA, ConsumoIA, HistorialClasificacion,  # noqa: F401
                           ReglaProveedor)
from app.models.escaneo import Escaneo, EscaneoVersion  # noqa: F401
