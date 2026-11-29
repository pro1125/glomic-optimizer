"""Input validation helpers. All frontend input is untrusted."""
import ipaddress
import os
import re
from pathlib import Path

HOST_RE = re.compile(
    r"^(?=.{1,253}$)[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$"
)
CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")


def valid_host(v) -> bool:
    if not isinstance(v, str) or not v or len(v) > 253:
        return False
    try:
        ipaddress.ip_address(v)
        return True
    except ValueError:
        return bool(HOST_RE.match(v))


def is_ip_literal(v: str) -> bool:
    try:
        ipaddress.ip_address(v)
        return True
    except ValueError:
        return False


def as_int(v, lo: int, hi: int, name: str = "value") -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise ValueError(f"{name} must be an integer between {lo} and {hi}.")
    return v


def clean_text(v, maxlen: int, name: str = "text") -> str:
    if not isinstance(v, str):
        raise ValueError(f"{name} must be text.")
    v = CTRL_RE.sub("", v).strip()
    if len(v) > maxlen:
        raise ValueError(f"{name} must be at most {maxlen} characters.")
    return v


def valid_dns_ipv4(s) -> str:
    try:
        ip = ipaddress.IPv4Address(s)
    except (ValueError, TypeError):
        raise ValueError("DNS servers must be valid IPv4 addresses.")
    if ip.is_unspecified or ip.is_loopback or ip.is_multicast or ip.is_reserved or ip.is_link_local:
        raise ValueError(f"{s} is not allowed as a DNS server.")
    return str(ip)


def _protected_dirs():
    out = []
    for var in ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)"):
        v = os.environ.get(var)
        if v:
            out.append(os.path.normcase(os.path.realpath(v)))
    return out


def inside(path: str, root: str) -> bool:
    """True if path resolves strictly inside root (symlinks resolved)."""
    try:
        p = os.path.normcase(os.path.realpath(path))
        r = os.path.normcase(os.path.realpath(root))
        return p != r and os.path.commonpath([p, r]) == r
    except ValueError:
        return False


def valid_export_path(p, suffixes) -> Path:
    if not isinstance(p, str) or not p or len(p) > 520 or CTRL_RE.search(p):
        raise ValueError("Invalid file path.")
    path = Path(p)
    if not path.is_absolute():
        raise ValueError("Path must be absolute.")
    if path.suffix.lower() not in suffixes:
        raise ValueError(f"File type must be one of: {', '.join(suffixes)}")
    if not path.parent.is_dir():
        raise ValueError("The destination folder does not exist.")
    if path.is_dir():
        raise ValueError("Destination is a folder.")
    for d in _protected_dirs():
        if inside(str(path), d):
            raise ValueError("Saving into system folders is not allowed.")
    return path
