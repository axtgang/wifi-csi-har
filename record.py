"""Guided terminal recorder; the same capture, processing and review rules as the web app."""
import argparse
import time
from csi_studio.settings import ROOT, ACTIVITIES, load_config
from csi_studio.service import Studio

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", choices=["demo", "live", "replay"], default="demo")
    p.add_argument("--config", default=str(ROOT / "config.yaml"))
    p.add_argument("--replay")
    p.add_argument("--subject", required=True)
    p.add_argument("--environment", required=True)
    p.add_argument("--activity", choices=ACTIVITIES, required=True)
    p.add_argument("--note", default="")
    args = p.parse_args()
    studio = Studio(load_config(args.config), args.source, args.replay)
    studio.start()
    try:
        print("Source:", args.source.upper(), "| No recognition model is running.")
        deadline = time.monotonic() + 15
        while not (studio.capture.status()["receiving"] or studio.capture.status().get("replay_ready")):
            if time.monotonic() > deadline:
                raise RuntimeError("No valid CSI: " + studio.capture.status()["error"])
            time.sleep(.1)
        trial_id = studio.record(vars(args))
        while studio.state in ("countdown", "recording", "processing"):
            print("\r%-70s" % (studio.phase + "  " + str(studio.remaining) + " s"), end="", flush=True)
            time.sleep(.25)
        print()
        print("Saved:", studio.store.path(trial_id))
        if studio.state == "failed":
            raise RuntimeError(studio.error)
        print("Quality:", studio.current.get("quality"))
        answer = input("Keep [k], discard [d], or Enter to leave awaiting review: ").strip().lower()
        if answer == "k":
            studio.review("keep")
            print("Kept. Run inspect_dataset.py to review counts and export.")
        elif answer == "d":
            studio.review("discard")
            print("Discarded from dataset; raw recording retained.")
    finally:
        studio.close()

if __name__ == "__main__":
    main()
