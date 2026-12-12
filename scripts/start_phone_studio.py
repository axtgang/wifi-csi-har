"""Start a bounded phone-CSI dashboard session on the Pi.

Run with sudo using the project's venv Python. The launcher configures Nexmon,
grants tcpdump capabilities only to csi-capture group, checks real reception,
then runs the web application as the original non-root user. Ctrl+C cleans up
the traffic generator and web application. No system service is installed.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import time

import yaml

from csi_motion_check import require_live_data, stop


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", type=int, choices=range(1, 12), default=11)
    parser.add_argument("--gateway", default="10.201.240.154")
    parser.add_argument("--phone-mac", help="Current AP BSSID from Windows netsh wlan show interfaces")
    parser.add_argument("--minutes", type=int, default=15, choices=range(1, 31))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    config = yaml.safe_load((root / "config_phone.yaml").read_text())
    config["hardware"]["channel"] = args.channel
    config["hardware"]["gateway"] = args.gateway
    mac = args.phone_mac or config["hardware"]["tx_mac"]
    if not re.fullmatch(r"[0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5}", mac):
        parser.error("--phone-mac must be a BSSID such as 0e:e4:ff:11:3e:8a")
    mac = mac.lower()
    config["hardware"]["tx_mac"] = mac
    if args.dry_run:
        print(json.dumps({"channel": args.channel, "phone_mac": mac, "gateway": args.gateway,
                          "session_minutes": args.minutes, "storage": "data_phone/real",
                          "web_runs_as": "original sudo user", "quality_limits_changed": False}, indent=2))
        return
    if not hasattr(os, "geteuid") or os.geteuid() != 0 or not os.environ.get("SUDO_USER") or os.environ.get("SUDO_UID") == "0":
        parser.error("Run on the Pi as pi: sudo .venv/bin/python scripts/start_phone_studio.py --channel 11")
    user = os.environ["SUDO_USER"]
    uid, gid = int(os.environ["SUDO_UID"]), int(os.environ["SUDO_GID"])
    os.chdir(root)
    for executable in ("ip", "ping", "iw", "nexutil", "makecsiparams", "tcpdump", "setcap", "groupadd", "usermod", "runuser"):
        if shutil.which(executable) is None:
            raise SystemExit("Missing tool: " + executable)
    route = subprocess.check_output(["ip", "route", "get", args.gateway], text=True)
    if "dev eth0" not in route:
        raise SystemExit("Expected gateway route through eth0. Check Ethernet/Internet Sharing.")
    addresses = json.loads(subprocess.check_output(["ip", "-j", "-4", "addr", "show", "eth0"], text=True))
    host = next(a["local"] for interface in addresses for a in interface["addr_info"] if a["family"] == "inet")
    # Check binding before starting capture/traffic. No web server runs as root.
    import socket
    with socket.socket() as check:
        check.bind((host, 8765))
    subprocess.run(["ping", "-I", "eth0", "-c", "3", "-W", "2", args.gateway], check=True, timeout=10)
    subprocess.run(["ip", "link", "set", "wlan0", "up"], check=True)
    monitor = subprocess.run(["iw", "dev", "mon0", "info"], capture_output=True, text=True)
    if monitor.returncode:
        subprocess.run(["iw", "dev", "wlan0", "interface", "add", "mon0", "type", "monitor"], check=True)
    elif "type monitor" not in monitor.stdout:
        raise SystemExit("mon0 exists but is not a monitor interface")
    subprocess.run(["ip", "link", "set", "mon0", "up"], check=True)
    params = subprocess.check_output(["makecsiparams", "-c", str(args.channel) + "/20", "-C", "1", "-N", "1", "-m", mac, "-b", "0x88"], text=True).strip()
    subprocess.run(["nexutil", "-Iwlan0", "-s500", "-b", "-l34", "-v" + params], check=True)
    subprocess.run(["nexutil", "-Iwlan0", "-k"], check=True)
    tcpdump = str(Path(shutil.which("tcpdump")).resolve())
    subprocess.run(["groupadd", "-f", "csi-capture"], check=True)
    subprocess.run(["usermod", "-aG", "csi-capture", user], check=True)
    shutil.chown(tcpdump, group="csi-capture")
    os.chmod(tcpdump, 0o750)
    subprocess.run(["setcap", "cap_net_raw,cap_net_admin=eip", tcpdump], check=True)
    runtime = root / "config_phone_session.yaml"
    runtime.write_text(yaml.safe_dump(config, sort_keys=False))
    os.chown(runtime, uid, gid)
    logs = root / "reports" / ("phone-dashboard-" + time.strftime("%Y%m%d-%H%M%S"))
    logs.mkdir(parents=True, exist_ok=True)
    app = traffic = capture = None
    try:
        with (logs / "ping.txt").open("w") as pinglog, (logs / "preflight.pcap").open("wb") as raw, (logs / "preflight.log").open("w") as caplog:
            traffic = subprocess.Popen(["ping", "-I", "eth0", "-i", "0.01", "-s", "1000", "-w", str(args.minutes * 60), "-q", args.gateway], stdout=pinglog, stderr=subprocess.STDOUT)
            capture = subprocess.Popen(["runuser", "-u", user, "--", tcpdump, "-i", "wlan0", "-s", "0", "-U", "-w", "-", "udp dst port 5500"], stdout=raw, stderr=caplog)
            print("Checking non-root capture and CSI reception for 8 seconds...", flush=True)
            time.sleep(8)
            if capture.poll() is not None or traffic.poll() is not None:
                raise RuntimeError("Traffic or capture stopped; inspect logs at " + str(logs))
            times = require_live_data(logs / "preflight.pcap", mac, minimum=600)
            if max(b - a for a, b in zip(times, times[1:])) > .25:
                raise RuntimeError("Preflight gap exceeds 0.25 seconds. No dashboard session started.")
            stop(capture)
            print("\nOpen http://" + host + ":8765 in your laptop browser.", flush=True)
            print("Keep this terminal open. Ctrl+C stops the dashboard and traffic. Session limit: " + str(args.minutes) + " minutes.", flush=True)
            app = subprocess.Popen(["runuser", "-u", user, "--", sys.executable, str(root / "app.py"), "--source", "live", "--config", str(runtime), "--host", host, "--port", "8765"], start_new_session=True)
            while app.poll() is None and traffic.poll() is None:
                time.sleep(.5)
            if app.poll() is not None and app.returncode:
                raise RuntimeError("Dashboard exited with code " + str(app.returncode))
            print("Session ended. Saved recordings remain in data_phone/real.", flush=True)
    except KeyboardInterrupt:
        print("\nStopping dashboard and traffic...", flush=True)
    finally:
        if app is not None and app.poll() is None:
            os.killpg(app.pid, signal.SIGINT)
            try:
                app.wait(timeout=8)
            except subprocess.TimeoutExpired:
                os.killpg(app.pid, signal.SIGTERM)
                try:
                    app.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(app.pid, signal.SIGKILL)
                    app.wait()
        stop(capture)
        stop(traffic)
        for path in [logs, *logs.iterdir()]:
            os.chown(path, uid, gid)


if __name__ == "__main__":
    main()
