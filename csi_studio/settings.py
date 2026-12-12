from pathlib import Path
import re
import yaml

ROOT = Path(__file__).resolve().parent.parent
ACTIVITIES = ("walking", "falling", "sitting_down", "picking_up", "empty")

def load_config(path=None):
    path = Path(path or ROOT / "config.yaml").resolve()
    with path.open(encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    for section in ("hardware", "capture", "trial", "processing", "storage"):
        if not isinstance(cfg.get(section), dict):
            raise ValueError("Missing configuration section: " + section)
    if not 1 <= int(cfg["hardware"]["channel"]) <= 11:
        raise ValueError("This profile supports fixed 2.4 GHz channels 1-11.")
    if float(cfg["hardware"]["packet_rate_hz"]) != 100:
        raise ValueError("Firmware and this validated profile target 100 packets/s.")
    if int(cfg["processing"]["pca_components"]) != 3:
        raise ValueError("This dataset export profile requires exactly three PCA components.")
    for key in ("countdown_s", "pre_still_s", "activity_s", "post_still_s"):
        value = float(cfg["trial"][key])
        if value < 0 or value > 60:
            raise ValueError("Trial durations must be between 0 and 60 seconds.")
    if float(cfg["trial"]["activity_s"]) < 2:
        raise ValueError("Activity duration must be at least two seconds.")
    data_dir = Path(cfg["storage"]["data_dir"])
    cfg["storage"]["data_dir"] = str((path.parent / data_dir).resolve())
    return cfg

def validate_mac(value):
    if not re.fullmatch(r"[0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5}", str(value)):
        raise ValueError("Set hardware.tx_mac in config.yaml to the MAC printed by the ESP32.")
    return value.lower()

def validate_labels(data):
    result = {}
    for key in ("subject", "environment"):
        value = str(data.get(key, "")).strip()
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,47}", value):
            raise ValueError(key + " must use 1-48 letters, numbers, underscores or hyphens.")
        result[key] = value
    activity = str(data.get("activity", ""))
    if activity not in ACTIVITIES:
        raise ValueError("Choose a supported activity.")
    result["activity"] = activity
    result["note"] = str(data.get("note", ""))[:1000]
    return result
