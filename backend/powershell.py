"""Narrow, reviewed PowerShell templates. There is no generic PowerShell endpoint.

Each template has fixed text; arguments are validated and typed before being
formatted in. No raw user text is ever concatenated into a script.
"""
import base64
import json
import re

from . import runner
from . import validation as v

GUID_BRACED = re.compile(r"^\{[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}\}$")

TEMPLATES = {
    "cpu_name": "Get-CimInstance Win32_Processor | Select-Object -First 1 -Property Name | ConvertTo-Json -Compress",
    "gpus": "Get-CimInstance Win32_VideoController | Select-Object Name,DriverVersion,DriverDate,PNPDeviceID | ConvertTo-Json -Compress",
    "adapters": "Get-NetAdapter | Select-Object Name,InterfaceDescription,InterfaceIndex,InterfaceGuid,Status,LinkSpeed,MediaType | ConvertTo-Json -Compress",
    "dns_get": "Get-DnsClientServerAddress -InterfaceIndex {index} -AddressFamily IPv4 | Select-Object InterfaceIndex,ServerAddresses | ConvertTo-Json -Compress",
    "dns_set": "Set-DnsClientServerAddress -InterfaceIndex {index} -ServerAddresses {servers}",
    "dns_reset": "Set-DnsClientServerAddress -InterfaceIndex {index} -ResetServerAddresses",
}
JSON_TEMPLATES = {"cpu_name", "gpus", "adapters", "dns_get"}
# Only these fixed templates may ever be run through the UAC prompt. Nothing else can be elevated.
ELEVATABLE = {"dns_set", "dns_reset"}
UAC_CANCELLED = 1223  # Win32 ERROR_CANCELLED: the user declined the UAC prompt


def _fmt_args(key: str, args: dict) -> dict:
    if key in ("dns_get", "dns_set", "dns_reset"):
        index = v.as_int(args.get("index"), 1, 1_000_000, "adapter index")
        out = {"index": str(index)}
        if key == "dns_set":
            servers = args.get("servers")
            if not isinstance(servers, (list, tuple)) or not 1 <= len(servers) <= 2:
                raise ValueError("Provide one or two DNS servers.")
            out["servers"] = ",".join("'" + v.valid_dns_ipv4(s) + "'" for s in servers)
        return out
    if args:
        raise ValueError("This template takes no arguments.")
    return {}


def build_script(key: str, **args) -> str:
    if key not in TEMPLATES:
        raise ValueError("Unknown PowerShell template.")
    return "$ErrorActionPreference='Stop'; " + TEMPLATES[key].format(**_fmt_args(key, args))


def run_template(key: str, timeout: float = 20, **args):
    """Return (RunResult, parsed_json_or_None)."""
    script = build_script(key, **args)
    r = runner.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], timeout=timeout)
    parsed = None
    if r.ok and key in JSON_TEMPLATES and r.stdout.strip():
        try:
            parsed = json.loads(r.stdout)
        except ValueError:
            parsed = None
    return r, parsed


def as_list(parsed):
    if parsed is None:
        return []
    return parsed if isinstance(parsed, list) else [parsed]


def build_elevated_wrapper(key: str, **args) -> str:
    """Outer (non-elevated) script that asks Windows for a UAC prompt and runs ONE fixed template.

    The inner script is built only from TEMPLATES with validated arguments and passed as
    -EncodedCommand (base64), so no text can break out of quoting. Exit codes: 0 ok, 1 the
    template failed, 1223 the user declined the UAC prompt.
    """
    if key not in ELEVATABLE:
        raise ValueError("This action cannot be run with administrator rights.")
    inner = "try { " + build_script(key, **args) + " } catch { exit 1 }; exit 0"
    b64 = base64.b64encode(inner.encode("utf-16-le")).decode("ascii")
    return ("$ErrorActionPreference='Stop'; "
            "try { $p = Start-Process -FilePath 'powershell.exe' -Verb RunAs -Wait -PassThru -WindowStyle Hidden "
            f"-ArgumentList '-NoProfile','-NonInteractive','-EncodedCommand','{b64}'; exit $p.ExitCode }} "
            f"catch {{ exit {UAC_CANCELLED} }}")


def run_template_elevated(key: str, timeout: float = 120, **args):
    """Run one allowlisted template with a UAC prompt, without restarting this app.

    Returns a runner.RunResult. returncode 1223 means the user cancelled the prompt. The caller must
    verify the outcome by reading the setting back (an elevated process cannot return data to us).
    """
    script = build_elevated_wrapper(key, **args)
    return runner.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], timeout=timeout)
