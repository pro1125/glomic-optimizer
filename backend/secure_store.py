"""Protect small secrets (the sign-in token) so they are tied to this user on this computer.

Windows: DPAPI-encrypted file. macOS: the login Keychain (through the `keyring` package).
No plain-text fallback anywhere: where neither exists (or GLOMIC_SECURE_STORE=off, used by tests), nothing is
written to disk and the sign-in lasts only for the current session.
"""
import base64
import os
import sys

SERVICE = "GlomicOptimizer"


def _off() -> bool:
    return os.environ.get("GLOMIC_SECURE_STORE", "").lower() == "off"


def uses_dpapi() -> bool:
    return os.name == "nt" and not _off()


def _keyring():
    if sys.platform != "darwin" or _off():
        return None
    try:
        import keyring
        return keyring
    except Exception:
        return None


def available() -> bool:
    return uses_dpapi() or _keyring() is not None


if os.name == "nt":  # Windows-only helpers (ctypes/DPAPI)
    import ctypes
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


    def _to_blob(data: bytes):
        buf = ctypes.create_string_buffer(data, len(data))
        return _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


    def _from_blob(blob) -> bytes:
        out = ctypes.string_at(blob.pbData, blob.cbData)
        ctypes.windll.kernel32.LocalFree(blob.pbData)
        return out




def protect(data: bytes):
    if not uses_dpapi():
        return None
    try:
        src, _keep = _to_blob(data)
        dst = _Blob()
        if not ctypes.windll.crypt32.CryptProtectData(ctypes.byref(src), "Glomic sign-in", None, None, None, 0, ctypes.byref(dst)):
            return None
        return _from_blob(dst)
    except Exception:
        return None


def unprotect(data: bytes):
    if not uses_dpapi():
        return None
    try:
        src, _keep = _to_blob(data)
        dst = _Blob()
        if not ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(src), None, None, None, None, 0, ctypes.byref(dst)):
            return None
        return _from_blob(dst)
    except Exception:
        return None


# ---- one API for the account code: save / load / remove a named secret ------------------------------
def save(path, data: bytes) -> bool:
    """Store `data` for this user. `path` names the secret (Windows also keeps the encrypted bytes there)."""
    kr = _keyring()
    if kr is not None:
        try:
            kr.set_password(SERVICE, os.path.basename(str(path)), base64.b64encode(data).decode("ascii"))
            return True
        except Exception:
            return False
    blob = protect(data)
    if blob is None:
        return False
    try:
        with open(path, "wb") as f:
            f.write(blob)
        return True
    except OSError:
        return False


def load(path):
    kr = _keyring()
    if kr is not None:
        try:
            v = kr.get_password(SERVICE, os.path.basename(str(path)))
            return base64.b64decode(v) if v else None
        except Exception:
            return None
    try:
        with open(path, "rb") as f:
            blob = f.read()
    except OSError:
        return None
    return unprotect(blob)


def remove(path) -> None:
    kr = _keyring()
    if kr is not None:
        try:
            kr.delete_password(SERVICE, os.path.basename(str(path)))
        except Exception:
            pass
        return
    try:
        os.remove(path)
    except OSError:
        pass
