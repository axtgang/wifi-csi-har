"""Build a portable, offline results page from a real Studio export and Pi backup."""
import argparse
import base64
from collections import Counter
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import tarfile

import numpy as np
from PIL import Image


def image_url(array):
    buffer = io.BytesIO()
    Image.fromarray(array.astype(np.uint8)).save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()


def trace(time, values, limit=1200):
    indexes = np.unique(np.linspace(0, len(time) - 1, min(limit, len(time))).astype(int))
    return [[round(float(time[i]), 4), round(float(values[i]), 6)] for i in indexes]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--backup", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    originals = args.output / "originals"
    originals.mkdir(exist_ok=True)
    with np.load(args.export, allow_pickle=False) as source:
        exported = {k: source[k] for k in source.files}
    if str(exported["provenance"].item()) != "real" or exported["synthetic"].any():
        raise ValueError("This report requires real, non-synthetic input")
    index = {str(t): i for i, t in enumerate(exported["trial_ids"])}
    if len(index) != len(exported["trial_ids"]):
        raise ValueError("Duplicate trial IDs in export")
    shutil.copy2(args.export, args.output / "dataset_export.npz")
    inventory, files = {}, {}
    if args.backup:
        shutil.copy2(args.backup, originals / args.backup.name)
        with tarfile.open(args.backup) as archive:
            for member in archive.getmembers():
                path = PurePosixPath(member.name)
                if not member.isfile() or path.is_absolute() or ".." in path.parts:
                    continue
                if len(path.parts) < 3 or path.parts[-3] != "trials":
                    continue
                tid, filename = path.parts[-2:]
                if not re.fullmatch(r"[0-9TZ_-]+[a-f0-9]{8}", tid):
                    continue
                if filename not in {"metadata.json", "quality.json", "raw.npz", "processed.npz", "spectrogram.png", "signals.png", "spectrogram_plot.png", "packets.csv"}:
                    continue
                if member.size > 50 * 1024 * 1024:
                    raise ValueError("Unexpected large individual trial file")
                key = (tid, filename)
                if key in files:
                    raise ValueError("Duplicate archive trial member")
                files[key] = archive.extractfile(member).read()
        for (tid, filename), payload in files.items():
            if filename == "metadata.json":
                inventory[tid] = json.loads(payload)
        ids = sorted(tid for tid, meta in inventory.items() if meta["status"] == "kept")
    else:
        ids = sorted(index)
    trials = []
    for tid in ids:
        row = inventory.get(tid)
        n = index.get(tid)
        processed = None
        if row:
            if row.get("synthetic") or row.get("mode") != "real":
                raise ValueError("Kept trial is not marked real")
            with np.load(io.BytesIO(files[(tid, "processed.npz")]), allow_pickle=False) as data:
                processed = {k: data[k] for k in data.files}
            quality = json.loads(files[(tid, "quality.json")])
            image = processed["image"]
            signal = processed["pca_scores"]
            time = processed["time_s"]
            metadata = row
        else:
            length = int(exported["lengths"][n])
            signal = exported["signals"][n, :length]
            time = np.arange(length) / 100
            image = exported["images"][n]
            quality = None
            metadata = {"activity": str(exported["labels"][n]), "subject": str(exported["subjects"][n]),
                        "environment": str(exported["environments"][n]), "session": str(exported["sessions"][n])}
        if not np.isfinite(signal).all():
            raise ValueError("Nonfinite processed signal")
        trial = {"id": tid, "activity": metadata["activity"], "subject": metadata["subject"],
                 "environment": metadata["environment"], "session": metadata["session"],
                 "image": image_url(image), "quality": quality, "length": len(signal),
                 "duration": float(time[-1]), "pca": [trace(time, signal[:, k]) for k in range(3)],
                 "pca_rms": float(np.sqrt(np.mean(signal.astype(float) ** 2))),
                 "raw": None, "cleaned": None, "filtered": None, "tone": None,
                 "downloads": {}, "warnings": quality.get("warnings", []) if quality else [],
                 "in_export": tid in index, "config": metadata.get("config", {})}
        if processed:
            raw_bytes = files[(tid, "raw.npz")]
            with np.load(io.BytesIO(raw_bytes), allow_pickle=False) as raw:
                raw_shape = list(raw["csi"].shape)
                if raw_shape != [quality["packet_count"], 64] or not np.iscomplexobj(raw["csi"]):
                    raise ValueError("Raw CSI shape/provenance mismatch: " + tid)
                trial["raw_shape"] = raw_shape
                first_time = float(raw["timestamps"][0])
                trial["activity_start"] = metadata.get("activity_started_unix_s", first_time) - first_time
                trial["activity_end"] = metadata.get("activity_ended_unix_s", first_time + time[-1]) - first_time
            tones = processed["subcarrier_indices"]
            column = int(np.flatnonzero(tones == -1)[0])
            trial["tone"] = -1
            trial["raw"] = trace(processed["raw_time_s"], processed["raw_amplitude"][:, column])
            trial["cleaned"] = trace(time, processed["cleaned_amplitude"][:, column])
            trial["filtered"] = trace(time, processed["filtered_amplitude"][:, column])
            folder = originals / tid
            folder.mkdir(exist_ok=True)
            for filename in ("raw.npz", "processed.npz", "quality.json", "metadata.json", "packets.csv", "signals.png", "spectrogram_plot.png"):
                if (tid, filename) in files:
                    (folder / filename).write_bytes(files[(tid, filename)])
                    trial["downloads"][filename] = "originals/" + tid + "/" + filename
        trials.append(trial)
    counts = dict(Counter(t["activity"] for t in trials))
    notices = []
    if not args.backup:
        notices.append("Export preview only: transfer the Pi backup to unlock raw signals, intermediate processing and quality measurements.")
    if counts.get("empty", 0) < 5:
        notices.append("There are only " + str(counts.get("empty", 0)) + " kept empty-room recordings in this report; the intended target is five.")
    for tid, meta in inventory.items():
        quality = meta.get("quality", {})
        if meta.get("status") == "review" and quality.get("ok") is False:
            notices.append("The " + meta["activity"].replace("_", " ") + " recording " + tid +
                           " is awaiting review and is excluded because its quality check failed. " +
                           "Estimated packet-rate shortfall: " + format(quality.get("estimated_shortfall_fraction", 0) * 100, ".1f") +
                           "%. This estimate is not measured RF packet loss.")
    if set(ids) != set(index):
        notices.append("The Pi's kept trials and downloaded export differ. Re-export from the dashboard after reviewing the final trial.")
    if any(t["quality"] and not t["quality"]["ok"] for t in trials):
        notices.append("A kept trial is marked as failing quality checks. Inspect it before using this collection.")
    data = {"trials": trials, "counts": counts, "notices": notices, "export_count": len(index),
            "pdf_available": (args.output / "results.pdf").is_file(),
            "ppt_images_available": (args.output / "ppt-images.zip").is_file(),
            "backup_verified": bool(args.backup), "backup_name": args.backup.name if args.backup else None,
            "backup_sha256": hashlib.sha256(args.backup.read_bytes()).hexdigest() if args.backup else None,
            "export_sha256": hashlib.sha256(args.export.read_bytes()).hexdigest(),
            "inventory_status": dict(Counter(row["status"] for row in inventory.values())),
            "subjects": sorted({t["subject"] for t in trials}), "environments": sorted({t["environment"] for t in trials}),
            "sessions": sorted({t["session"] for t in trials})}
    template = Path(__file__).resolve().parents[1] / "web" / "results_template.html"
    payload = json.dumps(data, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    (args.output / "index.html").write_text(template.read_text(encoding="utf-8").replace("__RESULTS_DATA__", payload), encoding="utf-8")
    summary = {k: v for k, v in data.items() if k != "trials"}
    summary["trial_ids"] = ids
    summary["quality_passed"] = sum(bool(t["quality"] and t["quality"]["ok"]) for t in trials)
    (args.output / "verification.json").write_text(json.dumps(summary, indent=2))
    (args.output / "README.txt").write_text(
        "CSI collection and preprocessing results\n\nOpen index.html in a desktop browser. No Pi, internet connection or server is needed.\n"
        "Use the recording selector for original/cleaned/filtered signals, PCA and quality. Compare activities displays every kept trial, without selecting only favourable examples.\n"
        "The Print / Save PDF button uses the browser print dialog. Share this entire folder to retain original-file download links.\n"
        "Activity names are operator labels. Similar or different spectrograms do not establish recognition accuracy.\n"
        "verification.json records source hashes and inventory. The original archive, if supplied, is retained in originals/.\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
