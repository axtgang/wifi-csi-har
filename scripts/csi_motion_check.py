"""Bounded Pi pilot: cue still/walking/still while collecting phone CSI.

Uses existing Nexmon firmware and mon0; does not change persistent networking.
Cues record requested behaviour, not verified human activity labels.
Run on the Pi with sudo python3; --dry-run works without hardware.
"""
import argparse
import json
import os
from pathlib import Path
import signal
import struct
import subprocess
import tarfile
import time
from datetime import datetime


PHASES = [
    ("baseline_still", 20, "STAY STILL. Keep your position fixed."),
    ("transition_to_walk", 5, "Get ready to walk across the space between phone and Pi."),
    ("walking", 20, "WALK NOW, gently back and forth. Do not touch the equipment."),
    ("transition_to_still", 5, "Return to your starting position and stop moving."),
    ("recovery_still", 20, "STAY STILL again."),
]


def data_frame_times(path, expected_mac):
    """Inspect complete Ethernet PCAP records, tolerating an unfinished last record.

    This is a live availability guard, not the offline CSI quality assessment.
    Only matching Nexmon data frames count; acknowledgement frames do not.
    """
    data = path.read_bytes()
    if len(data) < 24:
        return []
    formats = {b"\xd4\xc3\xb2\xa1": ("<", 1e6), b"\xa1\xb2\xc3\xd4": (">", 1e6),
               b"\x4d\x3c\xb2\xa1": ("<", 1e9), b"\xa1\xb2\x3c\x4d": (">", 1e9)}
    if data[:4] not in formats:
        raise ValueError("Invalid PCAP header")
    endian, divisor = formats[data[:4]]
    if struct.unpack_from(endian + "I", data, 20)[0] != 1:
        raise ValueError("Live check requires Ethernet-format capture on wlan0")
    wanted = bytes.fromhex(expected_mac.replace(":", ""))
    offset, times = 24, []
    while offset + 16 <= len(data):
        sec, frac, size, original = struct.unpack_from(endian + "4I", data, offset)
        if size > original or size > 1024 * 1024:
            raise ValueError("Invalid PCAP record length")
        offset += 16
        if offset + size > len(data):
            break
        frame = data[offset:offset + size]
        offset += size
        if len(frame) < 42 or frame[12:14] != b"\x08\x00":
            continue
        ip = frame[14:]
        ihl = (ip[0] & 15) * 4
        if ip[0] >> 4 != 4 or ihl < 20 or len(ip) < ihl + 8 or ip[9] != 17:
            continue
        if struct.unpack_from("!H", ip, 6)[0] & 0x3fff:
            continue
        udp = ip[ihl:]
        if struct.unpack_from("!H", udp, 2)[0] != 5500 or struct.unpack_from("!H", udp, 4)[0] != 282:
            continue
        payload = udp[8:282]
        if len(payload) != 274 or payload[:2] != b"\x11\x11" or payload[4:10] != wanted:
            continue
        if payload[:4] == b"\x11\x11\x11\x11" or payload[3] & 12 != 8:
            continue
        times.append(sec + frac / divisor)
    return times


def require_live_data(path, mac, minimum=1):
    times = data_frame_times(path, mac)
    if len(times) < minimum or not times or time.time() - times[-1] > 2:
        raise RuntimeError("CSI data is absent, stale, or too sparse. Check current hotspot channel/BSSID, 802.11g mode, and mon0. Do not perform the walking test yet.")
    return times


def stop(process):
    if process is not None and process.poll() is None:
        process.send_signal(signal.SIGINT)
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", type=int, default=13, choices=range(1, 14))
    parser.add_argument("--phone-mac", default="66:77:2b:d4:56:a1")
    parser.add_argument("--gateway", default="10.201.240.154")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    commands = {
        "configure": ["makecsiparams", "-c", str(args.channel) + "/20", "-C", "1", "-N", "1", "-m", args.phone_mac],
        "traffic": ["ping", "-I", "eth0", "-i", "0.01", "-s", "1000", "-c", "8500", "-w", "85", "-q", args.gateway],
        "capture": ["tcpdump", "-i", "wlan0", "-s", "0", "-U", "-w", "-", "udp dst port 5500"],
    }
    if args.dry_run:
        print(json.dumps({"commands": commands, "phases": PHASES, "cue_duration_s": sum(p[1] for p in PHASES)}, indent=2))
        return
    if not hasattr(os, "geteuid") or os.geteuid() != 0:
        parser.error("Run this on the Pi with sudo python3 csi_motion_check.py")
    import pwd
    owner_uid = int(os.environ.get("SUDO_UID", os.getuid()))
    owner_gid = int(os.environ.get("SUDO_GID", os.getgid()))
    home = Path(pwd.getpwuid(owner_uid).pw_dir)
    route = subprocess.check_output(["ip", "route", "get", args.gateway], text=True)
    if "dev eth0" not in route:
        raise SystemExit("Expected the phone route over eth0. Stop and check Ethernet/Internet Sharing.\n" + route)
    subprocess.run(["ping", "-I", "eth0", "-c", "3", "-W", "2", args.gateway], check=True, timeout=10)
    subprocess.run(["ip", "link", "set", "wlan0", "up"], check=True)
    monitor = subprocess.run(["iw", "dev", "mon0", "info"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if monitor.returncode != 0:
        subprocess.run(["iw", "dev", "wlan0", "interface", "add", "mon0", "type", "monitor"], check=True)
    elif "type monitor" not in monitor.stdout:
        raise SystemExit("Existing mon0 is not a monitor interface. Stop and inspect iw dev.")
    subprocess.run(["ip", "link", "set", "mon0", "up"], check=True)
    params = subprocess.check_output(commands["configure"], text=True).strip()
    subprocess.run(["nexutil", "-Iwlan0", "-s500", "-b", "-l34", "-v" + params], check=True)
    chanspec = subprocess.check_output(["nexutil", "-Iwlan0", "-k"], text=True).strip()
    print(chanspec, flush=True)
    parent = home / "csi-pilot"
    parent.mkdir(exist_ok=True)
    folder = parent / ("motion-check-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    folder.mkdir()
    manifest = {"synthetic": False, "purpose": "unreviewed_motion_sensitivity_pilot", "phone_mac": args.phone_mac,
                "channel": args.channel, "chanspec_reported": chanspec, "route": route.strip(),
                "traffic": commands["traffic"], "phases": [], "status": "starting",
                "label_note": "Times are terminal cues; human compliance and reaction delay are unverified.",
                "radio_note": "Keep Windows Wi-Fi in confirmed 802.11g mode; individual CSI PHY rates are not recorded."}
    capture = traffic = None
    try:
        print("Get into your starting position. Test begins in 10 seconds.", flush=True)
        time.sleep(10)
        with (folder / "capture.pcap").open("wb") as raw, (folder / "capture.log").open("w") as caplog, (folder / "ping.txt").open("w") as pinglog:
            try:
                capture = subprocess.Popen(commands["capture"], stdout=raw, stderr=caplog)
                time.sleep(1)
                if capture.poll() is not None:
                    raise RuntimeError("tcpdump failed to start; see capture.log")
                traffic = subprocess.Popen(commands["traffic"], stdout=pinglog, stderr=subprocess.STDOUT)
                print("Checking CSI for 8 seconds before starting any movement cues...", flush=True)
                time.sleep(8)
                preflight = require_live_data(folder / "capture.pcap", args.phone_mac, minimum=600)
                max_gap = max(b - a for a, b in zip(preflight, preflight[1:]))
                manifest["preflight"] = {"data_frames": len(preflight), "max_gap_s": max_gap}
                if max_gap > 0.25:
                    raise RuntimeError("CSI preflight contains a gap over 0.25 seconds. Stop and inspect reception before walking.")
                print("CSI preflight passed. Beginning still/walk/still cues.", flush=True)
                for name, seconds, instruction in PHASES:
                    if capture.poll() is not None or traffic.poll() is not None:
                        raise RuntimeError("Capture or traffic stopped early; inspect the saved logs")
                    phase = {"name": name, "start_unix_s": time.time(), "planned_duration_s": seconds}
                    manifest["phases"].append(phase)
                    print("\a" + instruction + " (" + str(seconds) + " seconds)", flush=True)
                    deadline = time.monotonic() + seconds
                    next_check = time.monotonic()
                    while time.monotonic() < deadline:
                        if time.monotonic() >= next_check:
                            if capture.poll() is not None or traffic.poll() is not None:
                                raise RuntimeError("Capture or traffic stopped during the test")
                            require_live_data(folder / "capture.pcap", args.phone_mac)
                            next_check = time.monotonic() + 1
                        time.sleep(min(0.2, max(0, deadline - time.monotonic())))
                    phase["end_unix_s"] = time.time()
                require_live_data(folder / "capture.pcap", args.phone_mac)
                manifest["status"] = "recorded_pending_quality_review"
            finally:
                stop(capture)
                stop(traffic)
    except KeyboardInterrupt:
        manifest["status"] = "interrupted"
    except Exception as exc:
        manifest["status"] = "failed"
        manifest["error"] = str(exc)
    finally:
        manifest["capture_returncode"] = capture.returncode if capture else None
        manifest["traffic_returncode"] = traffic.returncode if traffic else None
        (folder / "session.json").write_text(json.dumps(manifest, indent=2))
        archive = parent / (folder.name + ".tar.gz")
        with tarfile.open(archive, "w:gz") as package:
            package.add(folder, arcname=folder.name)
        for item in [parent, folder, *folder.iterdir(), archive]:
            os.chown(item, owner_uid, owner_gid)
        print("\nTest status: " + manifest["status"], flush=True)
        if "error" in manifest:
            print(manifest["error"], flush=True)
        for log in [folder / "capture.log", folder / "ping.txt"]:
            if log.exists():
                print(log.read_text(), flush=True)
        print("Transfer this file: " + str(archive), flush=True)
    if manifest["status"] != "recorded_pending_quality_review":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
