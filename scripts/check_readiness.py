"""Read-only laptop checks. Does not certify firmware or physical CSI reception."""
from pathlib import Path
import importlib
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import csi_studio  # Select the project's writable Matplotlib cache before importing it.


def main():
    failures = []
    for name in ("numpy", "scipy", "matplotlib", "PIL", "yaml"):
        try:
            module = importlib.import_module(name)
            print("OK dependency:", name, getattr(module, "__version__", "installed"))
        except ImportError as exc:
            failures.append(str(exc))
    if not failures:
        from csi_studio.settings import load_config, validate_mac
        try:
            cfg = load_config(ROOT / "config.yaml")
            print("OK configuration; channel:", cfg["hardware"]["channel"])
            try:
                validate_mac(cfg["hardware"]["tx_mac"])
                print("CHECK: MAC configured; confirm it matches the ESP32 serial log.")
            except ValueError:
                print("PENDING HARDWARE: copy TRANSMITTER_STA_MAC into config.yaml on the Pi.")
        except (ValueError, KeyError, OSError) as exc:
            failures.append(str(exc))
    for rel in ("firmware/csi_tx/csi_tx.ino", "scripts/nexmon_setup.sh",
                "scripts/pi_preflight.sh", "docs/AFTERNOON_CHECKLIST.md",
                "reports/demo/index.html", "data/demo/exports/dataset.npz"):
        if (ROOT / rel).is_file():
            print("OK file:", rel)
        else:
            failures.append("Missing " + rel)
    for rel in (".vscode/tasks.json", ".vscode/launch.json"):
        try:
            json.loads((ROOT / rel).read_text(encoding="utf-8"))
            print("OK VS Code configuration:", rel)
        except (ValueError, OSError) as exc:
            failures.append(str(exc))
    for failure in failures:
        print("FAIL:", failure)
    print("\nLaptop software check:", "PASS" if not failures else "FAIL")
    print("Separate checks still required: firmware compile/upload, Pi OS and Nexmon installation,")
    print("actual CSI packets, and empty/walking pilot recordings. Demo results are synthetic.")
    return bool(failures)


if __name__ == "__main__":
    raise SystemExit(main())
