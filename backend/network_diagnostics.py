"""Real, read-only network diagnostics. Methods are disclosed in every result."""
import re
import socket
import statistics
import threading
import time
from datetime import datetime

import psutil

from . import macos, permissions, powershell, runner
from . import validation as v
from .results import result

METHOD = ("TCP connect time to host:port (handshake round trip). This is not ICMP ping and does not equal "
          "latency to any game server.")
GUID_BRACED = powershell.GUID_BRACED


def _now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def service_for_index(idx):
    """macOS: network service name for the 1-based position in `networksetup -listallnetworkservices`."""
    services = macos.list_services()
    return services[idx - 1][0] if isinstance(idx, int) and 1 <= idx <= len(services) else None


def list_adapters_ps():
    if permissions.is_mac():  # "adapters" are macOS network services; the name doubles as the id
        return [{"InterfaceIndex": i + 1, "Name": n, "Status": "Up" if on else "Disabled", "InterfaceGuid": n}
                for i, (n, on) in enumerate(macos.list_services())]
    if not permissions.is_windows():
        return []
    r, parsed = powershell.run_template("adapters")
    return powershell.as_list(parsed) if r.ok else []


def wifi_details():
    if permissions.is_mac():
        return macos.wifi_info()
    if not permissions.is_windows():
        return {"available": False, "reason": "Wi-Fi details use netsh on Windows."}
    r = runner.run(["netsh.exe", "wlan", "show", "interfaces"], timeout=10)
    if not r.ok:
        return {"available": False, "reason": "netsh could not read Wi-Fi state."}
    wanted = {"State": "state", "SSID": "ssid", "Signal": "signal", "Radio type": "radio",
              "Channel": "channel", "Band": "band", "Receive rate (Mbps)": "rx_mbps", "Transmit rate (Mbps)": "tx_mbps"}
    info = {}
    for line in r.stdout.splitlines():
        m = re.match(r"^\s*([^:]+?)\s*:\s*(.+)$", line)
        if m and m.group(1) in wanted and wanted[m.group(1)] not in info:
            info[wanted[m.group(1)]] = m.group(2).strip()
    if not info:
        return {"available": False, "reason": "No Wi-Fi interface reported (wired connection, or non-English Windows labels)."}
    return {"available": True, "source": "netsh wlan show interfaces (English labels)", **info}


def overview():
    stats, addrs = psutil.net_if_stats(), psutil.net_if_addrs()
    ports = macos.hardware_ports() if permissions.is_mac() else {}
    dev_svc = macos.device_services() if permissions.is_mac() else {}
    ps = {a.get("Name"): a for a in list_adapters_ps()}
    out = []
    for name, st in stats.items():
        ipv4 = next((a.address for a in addrs.get(name, []) if a.family == socket.AF_INET), None)
        if not ipv4 or ipv4.startswith("127.") or ipv4.startswith("169.254."):
            continue
        extra = ps.get(dev_svc.get(name, name), {})  # macOS: en0 -> its network service ("Wi-Fi")
        out.append({"name": dev_svc.get(name, name), "up": st.isup, "ipv4": ipv4,
                    "speed_mbps": st.speed or None, "link_speed_text": extra.get("LinkSpeed"),
                    "interface_index": extra.get("InterfaceIndex"), "media": extra.get("MediaType"),
                    "is_wifi_guess": bool(re.search(r"wi-?fi|wireless|wlan|airport", name + " " + str(extra.get("InterfaceDescription", "")) + " " + ports.get(name, ""), re.I))})
    return {"adapters": out, "wifi": wifi_details(), "read_at": _now(),
            "note": "Link speed is what the adapter negotiates, not your internet speed."}


def get_dns(index: int):
    if permissions.is_mac():
        svc = service_for_index(index)
        return macos.get_dns(svc) if svc else None
    r, parsed = powershell.run_template("dns_get", index=index)
    if not r.ok or not isinstance(parsed, dict):
        return None
    s = parsed.get("ServerAddresses") or []
    return [s] if isinstance(s, str) else list(s)


def is_static_dns(guid: str):
    """True if the adapter has manually configured DNS (registry read-only). None if unknown."""
    if permissions.is_mac():
        dns = macos.get_dns(guid)  # on macOS the "guid" is the service name
        return None if dns is None else bool(dns)
    if not permissions.is_windows() or not GUID_BRACED.match(guid or ""):
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"SYSTEM\CurrentControlSet\Services\Tcpip\Parameters\Interfaces\\" + guid) as k:
            val, _ = winreg.QueryValueEx(k, "NameServer")
            return bool(str(val).strip())
    except (OSError, ImportError):
        return None


class NetworkTester:
    def __init__(self):
        self._cancel = threading.Event()
        self._busy = threading.Lock()

    def cancel(self):
        self._cancel.set()

    def run(self, host, port, count, timeout=2.0, connect=socket.create_connection, resolver=socket.getaddrinfo):
        if not v.valid_host(host):
            return result("failed", "Invalid test host.")
        v.as_int(port, 1, 65535, "port")
        v.as_int(count, 3, 50, "count")
        if not self._busy.acquire(blocking=False):
            return result("failed", "A network test is already running.")
        self._cancel.clear()
        try:
            samples, failures, cancelled = [], 0, False
            for _ in range(count):
                if self._cancel.is_set():
                    cancelled = True
                    break
                t0 = time.perf_counter()
                try:
                    s = connect((host, port), timeout)
                    ms = (time.perf_counter() - t0) * 1000
                    s.close()
                    samples.append(ms)
                except OSError:
                    failures += 1
                time.sleep(0.05)
            sent = len(samples) + failures
            if sent == 0:
                return result("cancelled", "Test cancelled before any probe was sent.")
            lat = None
            if samples:
                jitter = (statistics.mean(abs(a - b) for a, b in zip(samples, samples[1:])) if len(samples) > 1 else 0.0)
                lat = {"min_ms": round(min(samples), 1), "avg_ms": round(statistics.mean(samples), 1),
                       "max_ms": round(max(samples), 1), "jitter_ms": round(jitter, 1)}
            dns = self._dns_timing(host, min(count, 5), resolver) if not cancelled else {"available": False, "reason": "Cancelled."}
            status = "cancelled" if cancelled else ("success" if samples else "failed")
            msg = ("Test cancelled; partial data shown." if cancelled else
                   "Completed." if samples else "All probes failed. The host may be unreachable or blocking connections.")
            return result(status, msg, host=host, port=port, probes_sent=sent, probes_requested=count,
                          failures=failures, loss_percent=round(100 * failures / sent, 1), latency=lat, dns=dns,
                          method=METHOD, timestamp=_now(),
                          caveat="Results vary from run to run. They describe the path to this host only.")
        finally:
            self._busy.release()

    @staticmethod
    def _dns_timing(host, n, resolver):
        if v.is_ip_literal(host):
            return {"available": False, "reason": "Host is an IP address; no DNS lookup was needed."}
        times = []
        for _ in range(n):
            t0 = time.perf_counter()
            try:
                resolver(host, None, type=socket.SOCK_STREAM)
                times.append((time.perf_counter() - t0) * 1000)
            except OSError:
                return {"available": False, "reason": "DNS lookup failed."}
        return {"available": True, "first_ms": round(times[0], 1),
                "later_median_ms": round(statistics.median(times[1:]), 1) if len(times) > 1 else None,
                "lookups": len(times),
                "method": "socket.getaddrinfo via the OS resolver. Later lookups may be answered from the OS cache."}
