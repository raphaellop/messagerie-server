
#!/usr/bin/env python3
# BLACKTRACE — LOCAL CYBER INTELLIGENCE
# Python 3 — aucune dépendance externe

import json
import os
import re
import socket
import platform
import subprocess
import urllib.request
import ipaddress

from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

HOST = "127.0.0.1"
PORT = 8765

APP_NAME = "BLACKTRACE"
VERSION = "1.0"


# ==========================================
# SYSTEM INFORMATION
# ==========================================

def get_system_info():

    hostname = socket.gethostname()

    try:
        local_ip = socket.gethostbyname(hostname)
    except Exception:
        local_ip = "Unavailable"

    return {
        "hostname": hostname,
        "system": platform.system(),
        "platform": platform.platform(),
        "architecture": platform.machine(),
        "python": platform.python_version(),
        "local_ip": local_ip
    }


# ==========================================
# COMMAND EXECUTION
# ==========================================

def run_command(command):

    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=3
        )

        return result.stdout

    except Exception:
        return ""


# ==========================================
# LOCAL NETWORK CACHE
# ==========================================

def get_neighbors():

    system = platform.system().lower()
    devices = []

    if system == "linux":

        output = run_command(["ip", "neigh", "show"])

        for line in output.splitlines():

            match = re.match(
                r"(\S+)\s+dev\s+(\S+)(?:\s+lladdr\s+(\S+))?(?:\s+(\S+))?",
                line
            )

            if not match:
                continue

            ip, interface, mac, state = match.groups()

            try:
                ipaddress.ip_address(ip)
            except ValueError:
                continue

            devices.append({
                "ip": ip,
                "interface": interface,
                "mac": mac or "Unavailable",
                "status": state or "UNKNOWN",
                "source": "Linux neighbor cache"
            })

    elif system == "darwin":

        output = run_command(["arp", "-an"])

        for line in output.splitlines():

            match = re.search(
                r"\(([\d.]+)\)\s+at\s+([0-9a-f:.-]+|\(incomplete\))",
                line,
                re.I
            )

            if not match:
                continue

            ip, mac = match.groups()

            devices.append({
                "ip": ip,
                "mac": mac,
                "status": "INCOMPLETE" if "incomplete" in mac else "CACHE",
                "source": "macOS ARP cache"
            })

    elif system == "windows":

        output = run_command(["arp", "-a"])

        for line in output.splitlines():

            match = re.match(
                r"\s*([\d.]+)\s+([0-9a-f-]{11,})\s+(\w+)",
                line,
                re.I
            )

            if not match:
                continue

            ip, mac, kind = match.groups()

            devices.append({
                "ip": ip,
                "mac": mac,
                "status": "CACHE",
                "source": "Windows ARP cache"
            })

    return devices


# ==========================================
# PUBLIC IP
# ==========================================

def get_public_ip():

    try:

        request = urllib.request.Request(
            "https://api.ipify.org?format=json",
            headers={
                "User-Agent": "BLACKTRACE/1.0"
            }
        )

        with urllib.request.urlopen(request, timeout=4) as response:

            data = json.loads(response.read(2048))

            return data.get("ip")

    except Exception:

        return None


# ==========================================
# NETWORK INTERFACES
# ==========================================

def get_interfaces():

    system = platform.system().lower()

    if system == "linux":

        output = run_command(["ip", "-brief", "addr"])

        return output.splitlines()

    if system == "darwin":

        output = run_command(["ifconfig"])

        return [
            line.strip()
            for line in output.splitlines()
            if line and not line.startswith("\t")
        ]

    if system == "windows":

        output = run_command(["ipconfig"])

        return output.splitlines()

    return []


# ==========================================
# COMPLETE INTELLIGENCE REPORT
# ==========================================

def generate_report():

    info = get_system_info()

    neighbors = get_neighbors()

    report = {

        "application": APP_NAME,
        "version": VERSION,

        "timestamp": datetime.now(
            timezone.utc
        ).isoformat(),

        "mode": "PASSIVE",

        "machine": info,

        "network": {

            "local_ip": info["local_ip"],

            "public_ip": get_public_ip(),

            "interfaces": get_interfaces(),

            "neighbor_cache": neighbors,

            "devices_count": len(neighbors)

        },

        "security": {

            "active_scanning": False,

            "port_scanning": False,

            "packet_interception": False,

            "data_collection": "Local metadata only"

        }

    }

    return report


# ==========================================
# LOCAL API
# ==========================================

class BlacktraceHandler(BaseHTTPRequestHandler):

    def send_json(self, data, status=200):

        response = json.dumps(
            data,
            indent=2,
            ensure_ascii=False
        ).encode("utf-8")

        self.send_response(status)

        self.send_header(
            "Content-Type",
            "application/json; charset=utf-8"
        )

        self.send_header(
            "Access-Control-Allow-Origin",
            "http://127.0.0.1:8765"
        )

        self.send_header(
            "Cache-Control",
            "no-store"
        )

        self.send_header(
            "Content-Length",
            str(len(response))
        )

        self.end_headers()

        self.wfile.write(response)

    def do_GET(self):

        path = urlparse(self.path).path

        if path == "/api/status":

            self.send_json({
                "status": "ONLINE",
                "application": APP_NAME,
                "version": VERSION
            })

        elif path == "/api/report":

            self.send_json(generate_report())

        elif path == "/api/devices":

            self.send_json({
                "devices": get_neighbors()
            })

        elif path == "/api/system":

            self.send_json(get_system_info())

        elif path == "/api/public-ip":

            self.send_json({
                "public_ip": get_public_ip()
            })

        elif path == "/api/interfaces":

            self.send_json({
                "interfaces": get_interfaces()
            })

        else:

            self.send_json({
                "error": "Endpoint not found"
            }, 404)

    def log_message(self, format, *args):

        print(
            "[BLACKTRACE]",
            format % args
        )


# ==========================================
# STARTUP
# ==========================================

def main():

    print()
    print("=" * 55)
    print("             BLACKTRACE")
    print("        CYBER INTELLIGENCE")
    print("=" * 55)

    print("[+] Initializing local engine...")
    print("[+] Reading system information...")
    print("[+] Reading neighbor cache...")
    print("[+] Preparing intelligence API...")

    server = ThreadingHTTPServer(
        (HOST, PORT),
        BlacktraceHandler
    )

    print()
    print("[ONLINE] BLACKTRACE ENGINE")
    print("[LOCAL] http://127.0.0.1:8765")
    print("[API]   http://127.0.0.1:8765/api/report")
    print()
    print("[MODE] Passive network visibility")
    print("[INFO] No active network scanning")
    print("[INFO] No third-party system access")
    print()
    print("Press CTRL+C to stop.")
    print("=" * 55)

    try:

        server.serve_forever()

    except KeyboardInterrupt:

        print("\n[!] Stopping BLACKTRACE...")

        server.shutdown()
        server.server_close()


if __name__ == "__main__":

    main()
