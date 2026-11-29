"""Minimal, per-user (HKEY_CURRENT_USER only) value access used by the fixed tweak allowlist.

This module is NOT exposed to the frontend. Callers pass fixed, reviewed key paths; nothing from the
UI is ever used as a registry path. Tests replace this module's functions with an in-memory fake.
"""
from . import permissions


class RegError(Exception):
    pass


def _winreg():
    if not permissions.is_windows():
        raise RegError("Windows registry settings are only available on Windows.")
    try:
        import winreg
    except ImportError:
        raise RegError("Windows registry settings are only available on Windows.")
    return winreg


def read(path: str, name: str):
    """Return {"kind": "dword"|"sz", "value": ...} or None when the value does not exist."""
    wr = _winreg()
    try:
        with wr.OpenKey(wr.HKEY_CURRENT_USER, path) as k:
            val, typ = wr.QueryValueEx(k, name)
    except FileNotFoundError:
        return None
    except OSError as e:
        raise RegError(f"Could not read the setting: {e.strerror or e}")
    if typ == wr.REG_DWORD:
        return {"kind": "dword", "value": int(val)}
    if typ == wr.REG_SZ:
        return {"kind": "sz", "value": str(val)}
    raise RegError("The setting has an unsupported type; Glomic leaves it alone.")


def write(path: str, name: str, kind: str, value) -> None:
    wr = _winreg()
    try:
        with wr.CreateKeyEx(wr.HKEY_CURRENT_USER, path, 0, wr.KEY_SET_VALUE) as k:
            if kind == "dword":
                wr.SetValueEx(k, name, 0, wr.REG_DWORD, int(value))
            elif kind == "sz":
                wr.SetValueEx(k, name, 0, wr.REG_SZ, str(value))
            else:
                raise RegError("Unsupported value type.")
    except OSError as e:
        raise RegError(f"Windows refused the change: {e.strerror or e}")


def delete(path: str, name: str) -> None:
    wr = _winreg()
    try:
        with wr.OpenKey(wr.HKEY_CURRENT_USER, path, 0, wr.KEY_SET_VALUE) as k:
            wr.DeleteValue(k, name)
    except FileNotFoundError:
        return
    except OSError as e:
        raise RegError(f"Windows refused the change: {e.strerror or e}")


def unity_quality_values(limit_keys: int = 800):
    """Find Unity 'UnityGraphicsQuality_h*' values under HKCU\\Software\\<Company>\\<Product> (read-only).

    Returns [{"path", "name", "company", "product", "value"}].
    """
    wr = _winreg()
    out, seen = [], 0
    try:
        root = wr.OpenKey(wr.HKEY_CURRENT_USER, "Software")
    except OSError:
        return out
    with root:
        i = 0
        while seen < limit_keys:
            try:
                company = wr.EnumKey(root, i)
            except OSError:
                break
            i += 1
            try:
                ck = wr.OpenKey(root, company)
            except OSError:
                continue
            with ck:
                j = 0
                while seen < limit_keys:
                    try:
                        product = wr.EnumKey(ck, j)
                    except OSError:
                        break
                    j += 1
                    seen += 1
                    try:
                        pk = wr.OpenKey(ck, product)
                    except OSError:
                        continue
                    with pk:
                        n = 0
                        while True:
                            try:
                                vname, vval, vtyp = wr.EnumValue(pk, n)
                            except OSError:
                                break
                            n += 1
                            if vname.startswith("UnityGraphicsQuality_h") and vtyp == wr.REG_DWORD:
                                out.append({"path": f"Software\\{company}\\{product}", "name": vname,
                                            "company": company, "product": product, "value": int(vval)})
    return out
