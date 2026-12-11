"""Versioned local encryption envelopes. The database never contains a vault key."""
import ctypes
import os
from pathlib import Path
import stat

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

CREDENTIALS = frozenset({"ads_client_secret", "ads_refresh_token", "sp_client_secret", "sp_refresh_token"})


class VaultUnavailable(ValueError):
    pass


def _dpapi(payload: bytes, purpose: bytes, decrypt: bool) -> bytes:
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]

    def blob(raw):
        buffer = ctypes.create_string_buffer(raw)
        return Blob(len(raw), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))), buffer

    src, src_buffer = blob(payload)
    entropy, entropy_buffer = blob(purpose)
    output = Blob()
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    free = ctypes.WinDLL("kernel32", use_last_error=True).LocalFree
    free.argtypes = [ctypes.c_void_p]
    free.restype = ctypes.c_void_p
    func = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    func.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.POINTER(Blob), ctypes.c_void_p,
                     ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    func.restype = wintypes.BOOL
    if not func(ctypes.byref(src), None, ctypes.byref(entropy), None, None, 1, ctypes.byref(output)):
        raise VaultUnavailable("The Windows operator profile cannot open this credential envelope.")
    try:
        return ctypes.string_at(output.data, output.size)
    finally:
        ctypes.memset(output.data, 0, output.size)
        free(output.data)


class Vault:
    def __init__(self, key_file: Path | None = None):
        self.key_file = key_file

    def _key(self):
        if self.key_file is None or os.name == "nt":
            raise VaultUnavailable("Set a separately protected vault key on this platform.")
        path = self.key_file
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        try:
            with os.fdopen(os.open(path, flags), "rb") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                    raise VaultUnavailable("The vault key must be an owner-only regular file.")
                key = stream.read(33)
        except OSError as exc:
            raise VaultUnavailable("The local vault key is unavailable.") from exc
        if len(key) != 32:
            raise VaultUnavailable("The local vault key must contain 32 random bytes.")
        return key

    def seal(self, raw: bytes, purpose: str) -> bytes:
        context = ("SellerPilot/v1/" + purpose).encode()
        if os.name == "nt":
            return b"D1" + _dpapi(raw, context, False)
        nonce = os.urandom(12)
        return b"A1" + nonce + AESGCM(self._key()).encrypt(nonce, raw, context)

    def open(self, envelope: bytes, purpose: str) -> bytes:
        context = ("SellerPilot/v1/" + purpose).encode()
        if envelope.startswith(b"D1") and os.name == "nt":
            return _dpapi(envelope[2:], context, True)
        if envelope.startswith(b"A1") and os.name != "nt":
            from cryptography.exceptions import InvalidTag
            try:
                return AESGCM(self._key()).decrypt(envelope[2:14], envelope[14:], context)
            except (InvalidTag, ValueError) as exc:
                raise VaultUnavailable("The vault envelope is invalid for this scope.") from exc
        raise VaultUnavailable("The credential envelope belongs to another vault.")
