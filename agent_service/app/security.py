"""Fernet encryption and masking for BYOK API keys."""

from __future__ import annotations

import os
from pathlib import Path

from cryptography.fernet import Fernet


class SecretVault:
    """Encrypts API keys at rest using an env-provided or local-only Fernet key."""

    def __init__(self, key_file: Path, env_key: str = ""):
        if env_key:
            key_bytes = env_key.encode("utf-8")
        else:
            if key_file.exists():
                key_bytes = key_file.read_bytes().strip()
            else:
                key_bytes = Fernet.generate_key()
                key_file.parent.mkdir(parents=True, exist_ok=True)
                key_file.write_bytes(key_bytes)
                try:
                    os.chmod(key_file, 0o600)
                except OSError:
                    pass
        self._fernet = Fernet(key_bytes)

    def encrypt(self, plaintext: str) -> str:
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("utf-8")

    def decrypt(self, ciphertext: str) -> str:
        return self._fernet.decrypt(ciphertext.encode("utf-8")).decode("utf-8")


def mask_api_key(key: str) -> str:
    raw = (key or "").strip()
    if not raw:
        return ""
    if len(raw) <= 8:
        return "*" * len(raw)
    return f"{raw[:4]}****{raw[-4:]}"
