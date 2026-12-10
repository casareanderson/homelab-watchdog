#!/usr/bin/env python3
"""Checks for homelab-watchdog that run without the board.

  python3 tests/check_config.py               static checks + `esphome config` with dummy secrets
  python3 tests/check_config.py --compile     the same, then `esphome compile` (slow: ESP-IDF toolchain)
  python3 tests/check_config.py --static      static checks only (no esphome needed)

Static checks: the web page and OTA stay locked down, the production board settings (ESP32-P4, IP101 Ethernet)
don't drift, every !secret has a placeholder, no private addresses or wake code get into the repo, and the
warden heartbeat body (built by tests/test_heartbeat_json.cpp) is valid JSON.

`esphome config` / `compile` run in a scratch copy with tests/ci-secrets.yaml, so your own secrets.yaml is never
read, moved or overwritten.
"""
import ipaddress
import os
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "homelab-watchdog.yaml"
SOURCES = ["homelab-watchdog.yaml", "watchdog.h", "heartbeat_json.h"]

# The production board settings (Waveshare ESP32-P4-ETH, silicon v3.x). A change here is a hardware decision.
ESP32 = {"variant": "esp32p4", "engineering_sample": False, "cpu_frequency": "360MHZ", "flash_size": "16MB",
         "framework": {"type": "esp-idf"}}
ETHERNET = {"type": "IP101", "mdc_pin": "GPIO31", "mdio_pin": "GPIO52", "power_pin": "GPIO51",
            "clk": {"mode": "CLK_EXT_IN", "pin": "GPIO50"}, "phy_addr": 1}

# Wake-on-LAN / power-control markers. The README says the firmware has no wake; this keeps that true.
WAKE_MARKERS = re.compile(r"SO_BROADCAST|magic[ _]?packet|send_magic|wake_on_lan|wol\b|WAKE_", re.I)


class Secret(str):
    pass


class Loader(yaml.SafeLoader):
    pass


Loader.add_constructor("!secret", lambda l, n: Secret(l.construct_scalar(n)))
Loader.add_constructor("!lambda", lambda l, n: l.construct_scalar(n))


failures = []


def check(ok, msg):
    print(("ok   " if ok else "FAIL ") + msg)
    if not ok:
        failures.append(msg)


def secret_names(text):
    return set(re.findall(r"!secret\s+(\w+)", text))


def static_checks():
    text = CONFIG.read_text()
    cfg = yaml.load(text, Loader=Loader)

    # OTA: esphome platform only, with a password from secrets; no web upload path
    ota = cfg.get("ota") or []
    check(isinstance(ota, list) and len(ota) == 1 and ota[0].get("platform") == "esphome",
          "ota: exactly one platform, esphome")
    check(all(isinstance(o.get("password"), Secret) and o["password"] for o in ota),
          "ota: password comes from secrets.yaml")
    check(not any(o.get("platform") == "web_server" for o in ota), "ota: no web_server upload platform")

    # web page: digest auth from secrets, no browser OTA, assets from flash, no admin buttons
    ws = cfg.get("web_server") or {}
    auth = ws.get("auth") or {}
    check(auth.get("type") == "digest", "web_server: digest auth (password never sent on the wire)")
    check(isinstance(auth.get("password"), Secret), "web_server: password comes from secrets.yaml")
    check(ws.get("ota") is False, "web_server: ota: false (no firmware upload from the browser)")
    check(ws.get("local") is True, "web_server: local: true (no CDN script)")
    check(not ws.get("include_internal"), "web_server: internal entities stay hidden")
    buttons = cfg.get("button") or []
    check(all(b.get("internal") is True for b in buttons), "button: every button is internal (no web admin action)")
    for comp in ("api", "captive_portal", "wifi", "mqtt"):
        check(comp not in cfg, f"no `{comp}:` component (nothing else accepts commands)")

    # production board settings unchanged
    check(cfg.get("esp32") == ESP32, "esp32: production ESP32-P4 settings unchanged")
    eth = {k: v for k, v in (cfg.get("ethernet") or {}).items() if k not in ("on_connect", "on_disconnect")}
    check(eth == ETHERNET, "ethernet: production IP101 settings unchanged")

    # every !secret has a placeholder in both example files
    used = secret_names(text)
    for f in ("secrets.yaml.example", "tests/ci-secrets.yaml"):
        have = set((yaml.safe_load((ROOT / f).read_text()) or {}).keys())
        check(used <= have, f"{f}: has every !secret ({', '.join(sorted(used - have)) or 'none missing'})")
    check({"warden_heartbeat_url", "warden_heartbeat_token"} <= used, "warden heartbeat secrets are wired in")

    # no wake code
    for f in SOURCES:
        hits = [l.strip() for l in (ROOT / f).read_text().splitlines() if WAKE_MARKERS.search(l)]
        check(not hits, f"{f}: no wake / magic-packet code" + (f" ({hits[0][:60]})" if hits else ""))

    # no private addresses in tracked files (public repo: documentation ranges only)
    tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True).stdout.split()
    leaks = []
    for f in tracked:
        p = ROOT / f
        if p.suffix in (".png", ".jpg") or f == "LICENSE" or not p.is_file():
            continue
        for ip in re.findall(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", p.read_text(errors="ignore")):
            try:
                a = ipaddress.ip_address(ip)
            except ValueError:
                continue
            if a.is_private and not (a in ipaddress.ip_network("192.0.2.0/24") or a.is_loopback):
                leaks.append(f"{f}: {ip}")
    check(not leaks, "no private IP addresses in tracked files" + (f" ({leaks[0]})" if leaks else ""))

    # the warden heartbeat body is valid JSON with the agreed fields
    gxx = shutil.which("g++")
    if gxx:
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / "hb_test"
            subprocess.run([gxx, "-std=c++17", "-Wall", "-Wextra", "-Werror", f"-I{ROOT}",
                            str(ROOT / "tests/test_heartbeat_json.cpp"), "-o", str(exe)], check=True)
            r = subprocess.run([str(exe)], capture_output=True, text=True)
            check(r.returncode == 0, "heartbeat_json unit tests pass" + (f": {r.stdout.strip()}" if r.returncode else ""))
            body = json.loads(subprocess.run([str(exe), "--print"], capture_output=True, text=True, check=True).stdout)
            want = {"schema", "source", "kind", "state", "uptime_s", "cycle", "queued_alerts", "targets_total",
                    "targets_down", "note", "targets"}
            check(want <= set(body), "heartbeat body is valid JSON with every field")
            check(body["targets"][1]["name"] == 'Q"uote\\', "heartbeat body escapes quotes and backslashes")
    else:
        check(False, "g++ not found: can't build tests/test_heartbeat_json.cpp")


def esphome(cmd):
    """Run `esphome <cmd>` on a scratch copy of the project with the dummy CI secrets."""
    exe = shutil.which("esphome")
    if not exe:
        check(False, "esphome not installed (pip install -r requirements-ci.txt)")
        return
    with tempfile.TemporaryDirectory() as d:
        for f in SOURCES:
            shutil.copy(ROOT / f, Path(d) / f)
        shutil.copy(ROOT / "tests/ci-secrets.yaml", Path(d) / "secrets.yaml")
        build = ROOT / ".esphome-ci"     # kept between runs so CI can cache the toolchain build
        r = subprocess.run([exe, cmd, str(Path(d) / CONFIG.name)], cwd=d, capture_output=True, text=True,
                           env={**os.environ, "ESPHOME_DATA_DIR": str(build)})
        out = (r.stdout + r.stderr).strip().splitlines()
        if r.returncode:
            print("\n".join(out[-60:]))
        else:
            for line in out:
                if "WARNING" in line:
                    print("     " + line)
        check(r.returncode == 0, f"esphome {cmd} succeeds")


def main():
    a = sys.argv[1:]
    static_checks()
    if "--static" not in a:
        esphome("config")
    if "--compile" in a:
        esphome("compile")
    print(f"\n{len(failures)} failure(s)" if failures else "\nall checks passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
