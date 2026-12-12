"""Process a saved raw.npz or Nexmon classic PCAP without running the web app."""
import argparse
import hashlib
from pathlib import Path
import numpy as np
from csi_studio.settings import ROOT, load_config, validate_mac
from csi_studio.capture import read_pcap
from csi_studio.decoder import decode_nexmon, DecodeError
from csi_studio.processing import process_trial
from csi_studio.storage import atomic_json

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input", type=Path)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--config", default=str(ROOT / "config.yaml"))
    p.add_argument("--subject", default="unassigned")
    p.add_argument("--activity", default="unlabelled")
    args = p.parse_args()
    cfg = load_config(args.config)
    args.output.mkdir(parents=True, exist_ok=True)
    if (args.output / "processed.npz").exists():
        raise SystemExit("Choose a new output directory; existing processed files are preserved.")
    rejected = 0
    meta = {"source_file": str(args.input.resolve()), "subject": args.subject,
            "activity": args.activity, "provenance": "external_file_not_live", "synthetic": False}
    if args.input.suffix.lower() == ".pcap":
        mac = validate_mac(cfg["hardware"]["tx_mac"])
        packets = []
        with args.input.open("rb") as f:
            for stamp, payload in read_pcap(f):
                try:
                    packets.append(decode_nexmon(payload, stamp, mac, cfg["hardware"]["channel"]))
                except DecodeError:
                    rejected += 1
        if not packets:
            raise SystemExit("No supported packets matched configured MAC/channel.")
        ts = np.array([p.timestamp for p in packets])
        csi = np.stack([p.csi for p in packets])
    else:
        with np.load(args.input, allow_pickle=False) as data:
            ts, csi = data["timestamps"], data["csi"]
            provenance = str(data["provenance"].item()) if "provenance" in data else "unknown"
            meta.update(synthetic=provenance == "demo", original_provenance=provenance)
    meta["rejected_packets"] = rejected
    # Chunked hash keeps large PCAPs from being read into memory just for provenance.
    digest = hashlib.sha256()
    with args.input.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    meta["source_sha256"] = digest.hexdigest()
    result = process_trial(ts, csi, args.output, cfg["processing"], meta)
    atomic_json(args.output / "source.json", meta)
    print("Processed:", args.output.resolve())
    print("Quality passed:", result.quality["ok"], "| Rejected packets:", rejected)
    print("This standalone output does not enter the reviewed Studio dataset automatically.")

if __name__ == "__main__":
    main()
