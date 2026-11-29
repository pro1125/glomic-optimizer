"""The single choke point for launching external programs.

Only fixed executables on an allowlist are permitted, always with an argument
list (never a shell string), a timeout, and captured output.
"""
import os
import subprocess
from dataclasses import dataclass

ALLOWED = {"powercfg.exe", "powershell.exe", "taskkill.exe", "dxdiag.exe", "netsh.exe",
           "nvidia-smi.exe", "nvidia-smi",
           # macOS: used only through the fixed builders in backend/macos.py and backend/macprefs.py
           "pmset", "networksetup", "system_profiler", "sw_vers", "sysctl", "osascript", "defaults", "open"}


@dataclass
class RunResult:
    returncode: "int | None"
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False
    error: str = ""

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out and not self.error


def run(args, timeout: float = 15) -> RunResult:
    if not isinstance(args, list) or not args or not all(isinstance(a, str) for a in args):
        raise ValueError("args must be a non-empty list of strings")
    if os.path.basename(args[0]).lower() not in ALLOWED:
        raise ValueError(f"Executable not allowed: {os.path.basename(args[0])}")
    try:
        p = subprocess.run(args, capture_output=True, timeout=timeout, shell=False,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        return RunResult(None, timed_out=True, error="timeout")
    except FileNotFoundError:
        return RunResult(None, error="not_found")
    except PermissionError:
        return RunResult(None, error="permission_denied")
    except OSError as e:
        return RunResult(None, error=f"os_error: {e}")
    return RunResult(p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace"))
