import threading
import time
from .capture import Capture
from .processing import process_trial
from .settings import validate_labels
from .storage import Store

def select_window(samples, start, end):
    """Keep (packet, payload) pairs stamped within [start, end]; count those outside."""
    before = sum(1 for p, _ in samples if p.timestamp < start)
    after = sum(1 for p, _ in samples if p.timestamp > end)
    return [(p, payload) for p, payload in samples if start <= p.timestamp <= end], before, after


class Studio:
    def __init__(self, cfg, source="demo", replay=None):
        self.cfg, self.source = cfg, source
        self.store = Store(cfg["storage"]["data_dir"], "real" if source == "live" else source)
        self.capture = Capture(cfg, source, replay)
        self.lock = threading.RLock()
        self.state = "idle"
        self.phase = "Ready"
        self.remaining = 0
        self.current = None
        self.error = ""
        self.cancel_event = threading.Event()
        self.worker = None

    def start(self):
        self.capture.start()

    def record(self, labels):
        labels = validate_labels(labels)
        with self.lock:
            if self.state in ("countdown", "recording", "processing"):
                raise ValueError("A trial is already in progress.")
            if self.current and self.current["status"] == "review":
                raise ValueError("Keep or discard the current trial before starting another.")
            capture_status = self.capture.status()
            if not capture_status["receiving"] and not capture_status.get("replay_ready"):
                raise ValueError("No recent valid CSI packets. Start the transmitter or choose demo mode.")
            self.current = self.store.new(labels, self.cfg)
            self.current["synthetic"] = self.capture.synthetic_input
            if self.source == "replay":
                self.current["replay_origin"] = self.capture.replay_origin
                self.current["timing_note"] = "Source packet timestamps retained; guided phase wall times describe playback, not the original experiment."
            self.current["expected_duration_s"] = sum(float(self.cfg["trial"][k]) for k in ("pre_still_s", "activity_s", "post_still_s"))
            self.store.save(self.current)
            self.state, self.error = "countdown", ""
            self.cancel_event.clear()
            self.worker = threading.Thread(target=self._trial, daemon=True, name="trial")
            self.worker.start()
            return self.current["id"]

    def _wait_phase(self, title, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            with self.lock:
                self.phase, self.remaining = title, round(max(0, end - time.monotonic()), 1)
            if self.cancel_event.wait(0.05):
                raise ValueError("Recording cancelled. Any received raw packets are retained.")

    def _trial(self):
        data = self.current
        samples = []
        raw_saved = False
        try:
            timing = self.cfg["trial"]
            self._wait_phase("Get ready", float(timing["countdown_s"]))
            with self.capture.lock:
                self.capture.sink = samples
                self.capture.demo_started = time.time()
                self.capture.demo_activity = "empty"
            if self.source == "replay":
                self.capture.trigger_replay()
            with self.lock:
                self.state = "recording"
            data["recording_started_unix_s"] = time.time()
            self._wait_phase("Stand still / keep room empty", float(timing["pre_still_s"]))
            data["activity_started_unix_s"] = time.time()
            self.capture.demo_activity = data["activity"]
            self._wait_phase("Perform: " + data["activity"].replace("_", " "), float(timing["activity_s"]))
            data["activity_ended_unix_s"] = time.time()
            self.capture.demo_activity = "empty"
            self._wait_phase("Stand still / keep room empty", float(timing["post_still_s"]))
            data["recording_ended_unix_s"] = time.time()
            if self.source == "live":
                # Packets reach the app some time after their radio timestamp. Keep
                # listening briefly, then keep exactly the packets stamped inside
                # the cued recording window so the activity lines up with the cues.
                self._wait_phase("Saving final packets", float(self.cfg["capture"].get("drain_s", 1.5)))
            with self.capture.lock:
                self.capture.sink = None
            if self.source == "live":
                samples, before, after = select_window(samples, data["recording_started_unix_s"],
                                                       data["recording_ended_unix_s"])
                data["capture_window"] = {"dropped_before_start": before, "dropped_after_end": after,
                                          "note": "Packets are selected by capture timestamp within the cued window."}
            self.store.save_raw(data["id"], samples)
            raw_saved = True
            with self.lock:
                self.state, self.phase, self.remaining = "processing", "Processing your trial", 0
            import numpy as np
            result = process_trial(np.array([p.timestamp for p, _ in samples]),
                                   np.stack([p.csi for p, _ in samples]),
                                   output_dir=self.store.path(data["id"]),
                                   config=self.cfg["processing"], metadata=data)
            data["quality"] = result.quality
            data["packets"] = len(samples)
            data["status"] = "review"
            self.store.save(data)
            self.store.manifest()
            with self.lock:
                self.state, self.phase = "review", "Review the trial"
        except Exception as exc:
            with self.capture.lock:
                self.capture.sink = None
            if samples and not raw_saved:
                try:
                    self.store.save_raw(data["id"], samples)
                except Exception:
                    pass
            data["status"], data["error"] = "failed", str(exc)
            self.store.save(data)
            self.store.manifest()
            with self.lock:
                self.state, self.phase, self.error = "failed", "Trial needs attention", str(exc)
        finally:
            self.capture.demo_activity = "empty"

    def review(self, decision, activity=None, note=None, trial_id=None):
        with self.lock:
            if self.state in ("countdown", "recording", "processing"):
                raise ValueError("Wait until the active trial finishes.")
            tid = trial_id or (self.current or {}).get("id")
            if not tid:
                raise ValueError("No trial to review.")
            updated = self.store.review(tid, decision, activity, note)
            if self.current and self.current["id"] == tid:
                self.current = updated
                self.state = "review" if updated["status"] == "review" else "idle"
                self.phase = "Ready for another trial"
            return updated

    def status(self):
        with self.lock:
            rows = self.store.all()
            counts = {}
            for row in rows:
                if row["status"] == "kept":
                    counts[row["activity"]] = counts.get(row["activity"], 0) + 1
            current = None if not self.current else {k: v for k, v in self.current.items() if k != "config"}
            recent = [{k: row.get(k) for k in ("id", "subject", "environment", "activity", "status", "mode")}
                      for row in rows[:30]]
            return {"source": self.source, "state": self.state, "phase": self.phase,
                    "remaining_s": self.remaining, "capture": self.capture.status(),
                    "current": current, "counts": counts, "recent": recent,
                    "error": self.error, "data_dir": str(self.store.root),
                    "trial": self.cfg["trial"]}

    def close(self):
        self.cancel_event.set()
        if self.worker:
            self.worker.join(timeout=5)
        self.capture.close()
