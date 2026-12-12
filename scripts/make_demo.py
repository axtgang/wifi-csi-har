"""Generate one clearly synthetic pipeline example per activity, never real data."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np
from csi_studio.settings import load_config, ACTIVITIES, ROOT
from csi_studio.synthetic import generate_trial
from csi_studio.decoder import Packet
from csi_studio.processing import process_trial
from csi_studio.storage import Store
from inspect_dataset import build_report

def main():
    cfg = load_config()
    store = Store(cfg["storage"]["data_dir"], "demo")
    for index, activity in enumerate(ACTIVITIES):
        meta = store.new({"subject":"DEMO01","environment":"synthetic","activity":activity,
                          "note":"Generated mathematical test signal. Not a volunteer recording."}, cfg)
        ts, csi = generate_trial(activity, duration_s=9, seed=17)
        meta.update(expected_duration_s=9, synthetic=True, generated_fixture=True,
                    packet_timestamps="relative seconds; generated fixture, not hardware time")
        samples = [(Packet(float(t), row, "02:00:00:00:00:01", i, None, {"synthetic":True}),None)
                   for i,(t,row) in enumerate(zip(ts,csi))]
        store.save_raw(meta["id"],samples)
        result = process_trial(ts,csi,store.path(meta["id"]),cfg["processing"],meta)
        meta.update(status="review",quality=result.quality,packets=len(ts))
        store.save(meta)
        store.review(meta["id"],"keep")
        print(activity, "->", meta["id"])
    print(store.export())
    build_report(store, ROOT / "reports" / "demo")
    print("Created synthetic demo examples and reports/demo/index.html. Not research results.")

if __name__ == "__main__":
    main()
