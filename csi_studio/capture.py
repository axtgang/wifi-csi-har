"""Classic-PCAP/UDP ingestion. No Wi-Fi or firmware changes are made here."""
import io
import hashlib
import socket
import struct
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path
import numpy as np
from .decoder import decode_nexmon, DecodeError, Packet, active_csi
from .synthetic import synthetic_packet
from .settings import validate_mac

def _read_exact(stream, size):
    data = bytearray()
    while len(data) < size:
        part = stream.read(size - len(data))
        if not part:
            if not data:
                return None
            raise ValueError("Truncated PCAP record.")
        data.extend(part)
    return bytes(data)

def read_pcap(stream):
    header = _read_exact(stream, 24)
    if header is None:
        raise ValueError("Empty PCAP stream.")
    formats = {b"\xd4\xc3\xb2\xa1": ("<", 1e6), b"\xa1\xb2\xc3\xd4": (">", 1e6),
               b"\x4d\x3c\xb2\xa1": ("<", 1e9), b"\xa1\xb2\x3c\x4d": (">", 1e9)}
    if header[:4] not in formats:
        raise ValueError("Use classic PCAP, not PCAPNG (tcpdump -w produces PCAP).")
    endian, divisor = formats[header[:4]]
    linktype = struct.unpack(endian + "I", header[20:24])[0]
    if linktype not in (1, 101, 113, 276):
        raise ValueError("Unsupported PCAP link type: %s" % linktype)
    while True:
        rec = _read_exact(stream, 16)
        if rec is None:
            break
        secs, fraction, captured, original = struct.unpack(endian + "IIII", rec)
        if captured > 1024 * 1024 or captured > original:
            raise ValueError("Invalid PCAP record size.")
        frame = _read_exact(stream, captured)
        if frame is None:
            raise ValueError("Truncated PCAP packet.")
        payload = udp_payload(frame, linktype)
        if payload is not None:
            yield secs + fraction / divisor, payload

def udp_payload(frame, linktype=1):
    if linktype == 1:
        if len(frame) < 14:
            return None
        ethertype, offset = struct.unpack("!H", frame[12:14])[0], 14
        while ethertype in (0x8100, 0x88a8):
            if len(frame) < offset + 4:
                return None
            ethertype = struct.unpack("!H", frame[offset+2:offset+4])[0]
            offset += 4
        if ethertype != 0x0800:
            return None
    elif linktype == 113:
        if len(frame) < 16 or frame[14:16] != b"\x08\x00":
            return None
        offset = 16
    elif linktype == 276:
        if len(frame) < 20 or frame[:2] != b"\x08\x00":
            return None
        offset = 20
    else:
        offset = 0
    ip = frame[offset:]
    if len(ip) < 20 or ip[0] >> 4 != 4 or ip[9] != 17:
        return None
    ihl = (ip[0] & 15) * 4
    if ihl < 20 or len(ip) < ihl + 8:
        return None
    total = struct.unpack("!H", ip[2:4])[0]
    flags = struct.unpack("!H", ip[6:8])[0]
    if flags & 0x3fff or total > len(ip) or total < ihl + 8:
        return None
    udp = ip[ihl:total]
    _, dest, size, _ = struct.unpack("!HHHH", udp[:8])
    if dest != 5500 or size < 8 or size > len(udp):
        return None
    return udp[8:size]

class Capture:
    def __init__(self, cfg, source="demo", replay=None):
        self.cfg, self.source, self.replay = cfg, source, replay
        self.lock = threading.RLock()
        self.buffer = deque(maxlen=300)
        self.arrivals = deque(maxlen=1000)
        self.total = self.rejected = 0
        self.last_error = ""
        self.last_arrival = None
        self.last_rssi = None
        self.synthetic_input = source == "demo"
        self.replay_ready = False
        self.replay_origin = {}
        self.replay_duration_s = None
        self._replay_trigger = threading.Event()
        self._replay_samples = []
        self.sink = None
        self.demo_activity = "empty"
        self.demo_started = time.time()
        self.stop_event = threading.Event()
        self.process = None
        self.socket = None
        self.thread = None
        if source == "live":
            self.mac = validate_mac(cfg["hardware"]["tx_mac"])
        else:
            self.mac = None

    def start(self):
        self.thread = threading.Thread(target=self._run, daemon=True, name="csi-capture")
        self.thread.start()

    def _accept(self, packet, payload=None):
        now = time.monotonic()
        with self.lock:
            self.total += 1
            self.last_arrival = now
            self.last_rssi = None if self.synthetic_input or packet.metadata.get("synthetic") else packet.rssi
            self.arrivals.append(now)
            self.buffer.append((packet.timestamp, float(np.abs(active_csi(packet.csi)).mean())))
            if self.sink is not None:
                self.sink.append((packet, payload))

    def _decode(self, timestamp, payload):
        try:
            packet = decode_nexmon(payload, timestamp, expected_mac=self.mac,
                                   expected_channel=int(self.cfg["hardware"]["channel"]))
            self._accept(packet, payload)
        except (DecodeError, ValueError) as exc:
            with self.lock:
                self.rejected += 1
                self.last_error = str(exc)

    def _run(self):
        try:
            if self.source == "demo":
                self._demo()
            elif self.source == "replay":
                self._replay()
            elif self.cfg["capture"]["backend"] == "udp":
                self._udp()
            else:
                self._tcpdump()
        except Exception as exc:
            with self.lock:
                self.last_error = str(exc)

    def _demo(self):
        tick = 0
        start = time.monotonic()
        epoch = time.time()
        while not self.stop_event.is_set():
            due = int((time.monotonic() - start) * 100)
            # Catch up normal scheduler jitter, but don't fake an unlimited backlog.
            if due - tick > 200:
                tick = due - 200
            while tick <= due:
                stamp = epoch + tick / 100
                packet = synthetic_packet(stamp, self.demo_activity,
                                          max(0, stamp - self.demo_started), seed=17)
                self._accept(packet)
                tick += 1
            self.stop_event.wait(0.01)

    def _load_replay(self):
        """Load one bounded recording; keep packet timestamps and origin intact."""
        if not self.replay:
            raise ValueError("Replay needs --replay path/to/raw.npz or capture.pcap.")
        path = Path(self.replay).resolve()
        limit = 30000
        samples = []
        provenance = "unknown_external_recording"
        synthetic = False
        if path.suffix.lower() == ".pcap":
            with path.open("rb") as f:
                for index, (stamp, payload) in enumerate(read_pcap(f)):
                    if index >= limit:
                        raise ValueError("Replay is limited to 30,000 packets; select one trial recording.")
                    try:
                        packet = decode_nexmon(payload, stamp, expected_channel=int(self.cfg["hardware"]["channel"]))
                        samples.append((packet, payload))
                    except DecodeError:
                        self.rejected += 1
        else:
            with np.load(path, allow_pickle=False) as data:
                ts = data["timestamps"]
                if ts.ndim != 1 or not 2 <= len(ts) <= limit:
                    raise ValueError("Replay requires 2 through 30,000 packet timestamps.")
                csi = data["csi"]
                if csi.shape != (len(ts), 64) or not np.iscomplexobj(csi):
                    raise ValueError("Replay requires timestamps[N] and complex csi[N,64].")
                provenance = str(data["original_provenance"].item()) if "original_provenance" in data else str(data["provenance"].item()) if "provenance" in data else provenance
                synthetic = bool(data["synthetic"].item()) if "synthetic" in data else provenance == "demo"
                # Preserve supplied fields; unknown fields are marked rather than invented.
                fields = {key: data[key] for key in ("source_mac", "sequence", "rssi") if key in data}
                for key, values in fields.items():
                    if values.shape != (len(ts),):
                        raise ValueError("Replay {} must contain one value per packet.".format(key))
                for i, stamp in enumerate(ts):
                    mac = str(fields["source_mac"][i]) if "source_mac" in fields else "unknown"
                    sequence = int(fields["sequence"][i]) if "sequence" in fields else 0
                    rssi = float(fields["rssi"][i]) if "rssi" in fields else np.nan
                    rssi = int(rssi) if np.isfinite(rssi) else None
                    samples.append((Packet(float(stamp), csi[i].copy(), mac, sequence, rssi,
                                           {"provenance": "replay", "original_provenance": provenance,
                                            "synthetic": synthetic,
                                            "sequence_available": "sequence" in fields}), None))
        if len(samples) < 2:
            raise ValueError("Fewer than two supported CSI packets in replay recording.")
        stamps = np.array([packet.timestamp for packet, _ in samples])
        if not np.isfinite(stamps).all() or (np.diff(stamps) < 0).any() or stamps[-1] <= stamps[0]:
            raise ValueError("Replay timestamps must be finite, chronological, and span positive time.")
        if stamps[-1] - stamps[0] > 600:
            raise ValueError("Replay is limited to 600 seconds; select one trial recording.")
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        with self.lock:
            self.synthetic_input = synthetic
            self._replay_samples = samples
            self.replay_duration_s = float(stamps[-1] - stamps[0])
            self.replay_origin = {"source_path": str(path), "source_sha256": digest.hexdigest(),
                                  "provenance": provenance, "original_provenance": provenance, "synthetic": synthetic,
                                  "original_first_timestamp": float(stamps[0]),
                                  "original_last_timestamp": float(stamps[-1]),
                                  "packets": len(samples)}
            self.replay_ready = True

    def trigger_replay(self):
        """Called after the recording countdown and after its sink is attached."""
        with self.lock:
            if self.source != "replay" or not self.replay_ready:
                raise ValueError("Replay is not ready or is already running.")
            self.replay_ready = False
            self.last_error = ""
            self._replay_trigger.set()

    def _replay(self):
        self._load_replay()
        while not self.stop_event.is_set():
            if not self._replay_trigger.wait(.1):
                continue
            self._replay_trigger.clear()
            start = time.monotonic()
            first = self._replay_samples[0][0].timestamp
            for packet, payload in self._replay_samples:
                delay = packet.timestamp - first - (time.monotonic() - start)
                if self.stop_event.wait(max(0, delay)):
                    return
                self._accept(packet, payload)
            with self.lock:
                self.replay_ready = True

    def _udp(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket = sock
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((self.cfg["capture"]["udp_bind"], int(self.cfg["capture"]["udp_port"])))
        sock.settimeout(0.5)
        while not self.stop_event.is_set():
            try:
                payload, _ = sock.recvfrom(65535)
                self._decode(time.time(), payload)
            except socket.timeout:
                pass

    def _tcpdump(self):
        if sys.platform != "linux":
            raise RuntimeError("Live Nexmon capture runs on the Raspberry Pi. Use --source demo on Windows.")
        # --immediate-mode: without it libpcap hands packets over in blocks up to
        # ~1 s late, which shifted every trial's window relative to the cues.
        command = ["tcpdump", "--immediate-mode", "-i", str(self.cfg["capture"]["interface"]), "-s", "0",
                   "-U", "-w", "-", "udp", "dst", "port", "5500"]
        self.process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        errors = []
        def read_errors():
            for line in iter(self.process.stderr.readline, b""):
                errors.append(line.decode(errors="replace").strip())
                del errors[:-8]
        threading.Thread(target=read_errors, daemon=True).start()
        try:
            for stamp, payload in read_pcap(self.process.stdout):
                if self.stop_event.is_set():
                    break
                self._decode(stamp, payload)
        except Exception as exc:
            raise RuntimeError(str(exc) + " " + " | ".join(errors)) from exc
        if not self.stop_event.is_set():
            raise RuntimeError("tcpdump stopped: " + " | ".join(errors))

    def status(self):
        now = time.monotonic()
        with self.lock:
            age = None if self.last_arrival is None else now - self.last_arrival
            rate = sum(t >= now - 2 for t in self.arrivals) / 2
            signal = [v for _, v in list(self.buffer)[::3]]
            return {"receiving": age is not None and age < float(self.cfg["capture"]["stale_after_s"]),
                    "rate_hz": round(rate, 1), "total": self.total, "rejected": self.rejected,
                    "age_s": None if age is None else round(age, 2), "error": self.last_error,
                    "signal": signal, "rssi_dbm": self.last_rssi, "synthetic_input": self.synthetic_input,
                    "replay_ready": self.replay_ready, "replay_duration_s": self.replay_duration_s}

    def close(self):
        self.stop_event.set()
        if self.process is not None:
            self.process.terminate()
        if self.socket is not None:
            self.socket.close()
        if self.thread:
            self.thread.join(timeout=2)
