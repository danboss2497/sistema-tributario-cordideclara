"""Abre la base de DEMOSTRACIÓN en http://127.0.0.1:8010 (créela antes con `python -m scripts.datos_demo`).

    .\\.venv\\Scripts\\python.exe -m scripts.servidor_demo
"""
import sys

from scripts.datos_demo import preparar_entorno


def main(puerto: int = 8010) -> None:
    preparar_entorno()
    import uvicorn
    uvicorn.run("app.main:app", host="127.0.0.1", port=puerto, log_level="warning")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 8010)
