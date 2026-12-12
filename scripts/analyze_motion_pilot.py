"""Inspect a timed motion-check archive without adding it to the activity dataset."""
import argparse
from collections import Counter
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from csi_studio.capture import read_pcap
from csi_studio.decoder import decode_nexmon
from csi_studio.processing import process_trial


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--compliance-note", default="Not yet confirmed by participant")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    # Read only named files; archive member paths are never extracted to disk.
    with tarfile.open(args.archive) as archive:
        members = archive.getmembers()
        def get_file(name):
            found = [m for m in members if m.isfile() and Path(m.name).name == name]
            if len(found) != 1:
                raise ValueError("Expected one " + name)
            return archive.extractfile(found[0]).read()
        session = json.loads(get_file("session.json"))
        raw = get_file("capture.pcap")
    packets = [decode_nexmon(b, t, session["phone_mac"], session["channel"])
               for t, b in read_pcap(io.BytesIO(raw))]
    frames = Counter(hex(p.metadata["frame_control"]) for p in packets)
    packets = [p for p in packets if p.metadata["frame_control"] & 12 == 8]
    times = np.array([p.timestamp for p in packets])
    values = np.stack([p.csi for p in packets])
    np.savez_compressed(args.output / "raw_pilot.npz", timestamps=times, csi=values,
                        source_mac=np.array(session["phone_mac"]),
                        rssi=np.array([p.rssi for p in packets]),
                        provenance=np.array("hardware_motion_pilot"), synthetic=np.array(False))
    report = {"archive": str(args.archive.resolve()),
              "archive_sha256": hashlib.sha256(args.archive.read_bytes()).hexdigest(),
              "compliance_note": args.compliance_note, "synthetic": False,
              "frame_counts": dict(frames), "data_frames": len(times),
              "max_gap_s": float(np.diff(times).max()),
              "channel": session["channel"], "phone_mac": session["phone_mac"],
              "phases": {}, "edge_exclusion_s": 2,
              "metric": "RMS of existing pipeline's 52 fractional-amplitude signals after 0.3-30 Hz filtering; two seconds excluded at both edges of each phase",
              "limitation": "Single cued session, no verified movement timestamps or classification. Irregular sampling and radio gain/rate changes may contribute to variation. Passing capture gates does not validate effective 30 Hz bandwidth.",
              "accepted_into_activity_dataset": False}
    results = []
    for phase in session["phases"]:
        if phase["name"].startswith("transition"):
            continue
        mask = (times >= phase["start_unix_s"]) & (times < phase["end_unix_s"])
        meta = {"synthetic": False, "activity": phase["name"],
                "expected_duration_s": phase["planned_duration_s"],
                "provenance": "cued_hardware_pilot_not_reviewed_dataset",
                "compliance_note": args.compliance_note}
        result = process_trial(times[mask], values[mask], args.output / phase["name"], metadata=meta)
        a = result.arrays
        # Use cue times rather than first-packet times to exclude reaction margins.
        cue_time = a["time_s"] + times[mask][0] - phase["start_unix_s"]
        keep = (cue_time >= 2) & (cue_time <= phase["end_unix_s"] - phase["start_unix_s"] - 2)
        rms = float(np.sqrt(np.mean(a["filtered_amplitude"][keep] ** 2)))
        report["phases"][phase["name"]] = {"quality": result.quality, "fractional_rms": rms}
        results.append((phase["name"], result, rms))
    metrics = report["phases"]
    report["walking_to_baseline_rms_ratio"] = metrics["walking"]["fractional_rms"] / metrics["baseline_still"]["fractional_rms"]
    report["walking_to_recovery_rms_ratio"] = metrics["walking"]["fractional_rms"] / metrics["recovery_still"]["fractional_rms"]
    (args.output / "inspection.json").write_text(json.dumps(report, indent=2))
    (args.output / "session.json").write_text(json.dumps(session, indent=2))

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(2, 3, figsize=(13, 6.8), layout="constrained", sharex="col", sharey="row")
    max_rms = 0
    for col, (name, result, rms) in enumerate(results):
        a = result.arrays
        energy = np.mean(a["filtered_amplitude"] ** 2, axis=1)
        rolling = np.sqrt(np.convolve(energy, np.ones(100) / 100, mode="valid"))
        time_centers = (a["time_s"][:len(rolling)] + a["time_s"][99:]) / 2
        max_rms = max(max_rms, float(rolling.max()))
        axes[0, col].plot(time_centers, rolling, color="#136f8a", lw=1.3)
        axes[0, col].set_title(name.replace("_", " ").title() + "\nRMS = {:.3f}".format(rms))
        mesh = axes[1, col].pcolormesh(a["spectrogram_time_s"], a["spectrogram_frequency_hz"],
                                      a["spectrogram_db"], shading="auto", cmap="magma", vmin=-60, vmax=0)
        for ax in axes[:, col]:
            ax.set_xlim(0, 20)
            ax.axvspan(0, 2, color="gray", alpha=.17)
            ax.axvspan(18, 20, color="gray", alpha=.17)
        axes[1, col].set_xlabel("Seconds within cued phase")
    for ax in axes[0]:
        ax.set_ylim(0, max_rms * 1.08)
        ax.grid(alpha=.2)
    axes[0, 0].set_ylabel("1-second RMS\nfractional amplitude")
    axes[1, 0].set_ylabel("Modulation frequency (Hz)")
    fig.colorbar(mesh, ax=axes[1, :], label="Power (dB, fixed reference)", shrink=.85)
    passed = sum(result.quality["ok"] for _, result, _ in results)
    fig.suptitle("Real CSI pilot: still / walking / still\n{}/3 phases passed existing quality gates; motion separation remains unverified".format(passed), fontsize=14)
    fig.savefig(args.output / "motion_comparison.png", dpi=150)
    plt.close(fig)
    (args.output / "README.md").write_text(
        "# Real hardware motion pilot\n\n"
        "{count} data frames; no simulated samples. Phase gate results are recorded in inspection.json. "
        "Compliance note: {compliance}. Two seconds at each phase edge are excluded from the RMS comparison.\n\n"
        "Walking/baseline RMS: {:.3f}x. Walking/recovery RMS: {:.3f}x. This is modest separation in one run, not reliable activity detection or classification accuracy. "
        "No thresholds were relaxed. This report is outside the reviewed activity dataset.\n\n"
        "The archive preserves the original PCAP and cue times; raw_pilot.npz preserves complex CSI. "
        "Each phase folder contains processed arrays, quality checks and a fixed-scale spectrogram.\n".format(
            report["walking_to_baseline_rms_ratio"], report["walking_to_recovery_rms_ratio"],
            count=len(times), compliance=args.compliance_note), encoding="utf-8")
    print(json.dumps({"data_frames": len(times), "max_gap_s": report["max_gap_s"],
                      "rms_ratios": [report["walking_to_baseline_rms_ratio"], report["walking_to_recovery_rms_ratio"]],
                      "output": str(args.output.resolve())}, indent=2))


if __name__ == "__main__":
    main()
