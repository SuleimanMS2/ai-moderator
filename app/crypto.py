"""Шифрование чужих секретов (ключи Zoom школы) перед записью в базу.

Ключ шифрования лежит только в переменной окружения SECRETS_KEY, не в базе:
если кто-то скопирует базу, прочитать ключи Zoom он не сможет.
"""

import base64
import hashlib

from cryptography.fernet import Fernet

from app.config import settings


def is_ready() -> bool:
    return bool(settings.secrets_key)


def _fernet() -> Fernet:
    # Fernet нужен ключ ровно 32 байта, поэтому берём хэш от строки любой длины
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(settings.secrets_key.encode()).digest()))


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    return _fernet().decrypt(value.encode()).decode()
