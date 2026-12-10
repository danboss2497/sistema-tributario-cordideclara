"""Imprime una clave de cifrado nueva para ENCRYPTION_KEY.  Uso: python -m scripts.generar_clave"""
from cryptography.fernet import Fernet

if __name__ == "__main__":
    print(Fernet.generate_key().decode())
