import base64
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import shutil
import uuid
import numpy as np
from .settings import ACTIVITIES, validate_labels

def json_default(value):
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, Path):
        return str(value)
    raise TypeError(str(type(value)))

def atomic_json(path, data):
    path = Path(path)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(data, indent=2, default=json_default, allow_nan=False), encoding="utf-8")
    temp.replace(path)

def quality_failure_message(quality):
    """Explain, in numbers, which quality gate stopped a trial from being kept."""
    reasons = []
    shortfall = quality.get("estimated_shortfall_fraction")
    if shortfall is not None and shortfall > 0.20:
        reasons.append("only {:.0f}% of the expected packets arrived ({} of about {}; at least 80% is needed)".format(
            100 * (1 - shortfall), quality.get("valid_unique_packets", "?"), quality.get("expected_packets_estimate", "?")))
    rate, target = quality.get("observed_rate_hz"), quality.get("target_rate_hz")
    if rate is not None and target and rate > 1.2 * target:
        reasons.append("the packet rate {:.0f}/s is above the transmitter's {:.0f}/s, so another sender may be mixed in".format(rate, target))
    invalid, total = quality.get("invalid_rows", 0), quality.get("packet_count") or 1
    if invalid / total > 0.05:
        reasons.append("{} of {} packets were invalid".format(invalid, total))
    detail = "; ".join(reasons) or "see the quality notes"
    return ("This trial failed quality checks: " + detail + ". Discard it and record again "
            "(raw data is kept). Frequent low packet counts usually mean a busy Wi-Fi channel.")


class Store:
    def __init__(self, root, mode):
        if mode not in ("demo", "real", "replay"):
            raise ValueError("Unknown storage mode.")
        self.mode = mode
        self.root = Path(root) / mode
        (self.root / "trials").mkdir(parents=True, exist_ok=True)

    def path(self, trial_id):
        if not re.fullmatch(r"[0-9TZ_-]+[a-f0-9]{8}", trial_id):
            raise ValueError("Invalid trial ID.")
        return self.root / "trials" / trial_id

    def new(self, labels, cfg):
        now = datetime.now(timezone.utc)
        trial_id = now.strftime("%Y%m%dT%H%M%SZ_") + uuid.uuid4().hex[:8]
        path = self.path(trial_id)
        path.mkdir()
        data = {"id": trial_id, **validate_labels(labels), "mode": self.mode,
                "session": now.strftime("%Y%m%d") + "_" + labels["environment"],
                "created_utc": now.isoformat(), "status": "recording", "history": [],
                "config": cfg, "synthetic": self.mode == "demo"}
        self.save(data)
        return data

    def get(self, trial_id):
        return json.loads((self.path(trial_id) / "metadata.json").read_text(encoding="utf-8"))

    def save(self, data):
        atomic_json(self.path(data["id"]) / "metadata.json", data)

    def all(self):
        # The UI asks for status twice a second; re-reading and parsing every
        # trial's metadata each time made the Pi lag once hundreds of trials
        # existed. Re-read a file only when its modification time changes.
        # Callers must treat the returned dicts as read-only.
        cache = self.__dict__.setdefault("_metadata_cache", {})
        result, seen = [], set()
        for path in sorted((self.root / "trials").glob("*/metadata.json"), reverse=True):
            try:
                stamp = path.stat().st_mtime_ns
                hit = cache.get(path)
                if hit is None or hit[0] != stamp:
                    hit = (stamp, json.loads(path.read_text(encoding="utf-8")))
                    cache[path] = hit
                result.append(hit[1])
                seen.add(path)
            except (ValueError, OSError):
                continue
        for stale in set(cache) - seen:
            del cache[stale]
        return result

    def save_raw(self, trial_id, samples):
        if not samples:
            raise ValueError("No valid CSI packets arrived during this trial. Check transmitter and capture.")
        path = self.path(trial_id)
        packets = [p for p, _ in samples]
        trial_meta = self.get(trial_id)
        np.savez_compressed(path / "raw.npz", timestamps=np.array([p.timestamp for p in packets]),
                            csi=np.stack([p.csi for p in packets]).astype(np.complex64),
                            sequence=np.array([p.sequence for p in packets], dtype=np.uint16),
                            rssi=np.array([np.nan if p.rssi is None else p.rssi for p in packets]),
                            source_mac=np.array([p.source_mac for p in packets]),
                            provenance=np.array(self.mode),
                            synthetic=np.array(bool(trial_meta.get("synthetic", self.mode == "demo"))),
                            original_provenance=np.array(str(trial_meta.get("replay_origin", {}).get("provenance", self.mode))))
        with (path / "packets.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["timestamp_unix_s", "source_mac", "sequence_raw", "rssi_dbm"])
            for p in packets:
                w.writerow([p.timestamp, p.source_mac, p.sequence, p.rssi])
        # Preserve exact firmware UDP bytes for decoder re-analysis. Demo has no hardware bytes.
        if any(payload is not None for _, payload in samples):
            with (path / "nexmon_payloads.jsonl").open("w", encoding="utf-8") as f:
                for packet, payload in samples:
                    if payload is not None:
                        f.write(json.dumps({"timestamp": packet.timestamp,
                                            "payload_base64": base64.b64encode(payload).decode("ascii")}) + "\n")

    def review(self, trial_id, decision, activity=None, note=None):
        data = self.get(trial_id)
        if data["status"] not in ("review", "kept", "discarded", "failed"):
            raise ValueError("Trial is still recording or processing.")
        if decision not in ("keep", "discard", "relabel"):
            raise ValueError("Unknown review action.")
        if activity is not None and activity not in ACTIVITIES:
            raise ValueError("Unknown activity label.")
        if decision == "keep" and not (self.path(trial_id) / "processed.npz").exists():
            raise ValueError("This trial failed processing; its raw data is retained but cannot be exported.")
        if decision == "keep" and data.get("quality", {}).get("ok") is False:
            raise ValueError(quality_failure_message(data["quality"]))
        old_activity = data["activity"]
        if activity:
            data["activity"] = activity
        if note is not None:
            data["note"] = str(note)[:1000]
        if decision != "relabel":
            data["status"] = "kept" if decision == "keep" else "discarded"
        data["history"].append({"action": decision, "activity": data["activity"],
                                "utc": datetime.now(timezone.utc).isoformat()})
        for label in set((old_activity, data["activity"])):
            old = self.root / "images" / label / (trial_id + ".png")
            if old.exists():
                old.unlink()
        if data["status"] == "kept":
            dest = self.root / "images" / data["activity"]
            dest.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self.path(trial_id) / "spectrogram.png", dest / (trial_id + ".png"))
        self.save(data)
        # Numerical arrays are unchanged by relabeling; update their annotation snapshot.
        processed = self.path(trial_id) / "processed.npz"
        if processed.exists():
            with np.load(processed, allow_pickle=False) as saved:
                arrays = {key: saved[key] for key in saved.files}
            if "metadata_json" in arrays:
                snapshot = json.loads(str(arrays["metadata_json"].item()))
                snapshot.update(activity=data["activity"], note=data["note"], status=data["status"])
                arrays["metadata_json"] = np.array(json.dumps(snapshot, default=json_default))
                temp = processed.with_name("processed.review.npz")
                np.savez_compressed(temp, **arrays)
                temp.replace(processed)
        self.manifest()
        # A prior export becomes stale after any review; never silently serve old labels.
        export = self.root / "exports" / "dataset.npz"
        if export.exists():
            export.unlink()
        return data

    def manifest(self):
        rows = self.all()
        columns = ["id", "subject", "environment", "session", "activity", "mode", "status", "created_utc", "note"]
        with (self.root / "manifest.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
        return rows

    def export(self):
        from .processing import jet_colormap
        rows = [r for r in self.manifest() if r["status"] == "kept"]
        if not rows:
            raise ValueError("Keep at least one successfully processed trial first.")
        signals, images, images_rgb, lengths = [], [], [], []
        for row in rows:
            path = self.path(row["id"])
            with np.load(path / "processed.npz", allow_pickle=False) as data:
                # Processing contract is explicit; no pickle/object arrays in exported dataset.
                signal = data["pca_scores"]
                signals.append(signal)
                lengths.append(len(signal))
                # Intensity image comes from the arrays, not the (colour) PNG.
                images.append(np.asarray(data["image"], dtype=np.uint8))
                # Trials processed before colour export only stored the grayscale image.
                images_rgb.append(np.asarray(data["image_rgb"], dtype=np.uint8) if "image_rgb" in data.files
                                  else jet_colormap(data["image"]))
        padded = np.zeros((len(rows), max(lengths), 3), dtype=np.float32)
        for i, signal in enumerate(signals):
            padded[i, :len(signal)] = signal
        dest = self.root / "exports"
        dest.mkdir(exist_ok=True)
        np.savez_compressed(dest / "dataset.npz", signals=padded, lengths=np.array(lengths),
                            images=np.stack(images), images_rgb=np.stack(images_rgb),
                            labels=np.array([r["activity"] for r in rows]),
                            subjects=np.array([r["subject"] for r in rows]),
                            environments=np.array([r["environment"] for r in rows]),
                            sessions=np.array([r["session"] for r in rows]),
                            trial_ids=np.array([r["id"] for r in rows]), provenance=np.array(self.mode),
                            synthetic=np.array([bool(r.get("synthetic", self.mode == "demo")) for r in rows]))
        atomic_json(dest / "export_summary.json", {"trials": len(rows), "mode": self.mode,
                    "signal_shape": list(padded.shape), "image_shape": list(np.stack(images).shape),
                    "image_rgb_shape": list(np.stack(images_rgb).shape),
                    "images_rgb": "Wi-Sense style jet colour map of the same fixed-dB spectrogram; 224x224x3.",
                    "padding": "Zeros beyond lengths[i] must be masked; never treated as observations.",
                    "label_origin": "Operator annotations, not model predictions.",
                    "pca": "Per-trial unsupervised SVD; not a global learned classifier transform."})
        return {"trials": len(rows), "path": str(dest / "dataset.npz"), "mode": self.mode}
