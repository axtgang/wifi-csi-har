"""Create a self-contained dataset summary page and optionally export kept trials."""
import argparse
from collections import Counter
import html
from pathlib import Path
from csi_studio.settings import ROOT, ACTIVITIES, load_config
from csi_studio.storage import Store, atomic_json

def build_report(store, output):
    rows = store.manifest()
    kept = [r for r in rows if r["status"] == "kept"]
    counts = Counter(r["activity"] for r in kept)
    summary = {"mode": store.mode, "trials_total": len(rows), "trials_kept": len(kept),
               "counts": dict(counts), "subjects": sorted({r["subject"] for r in kept}),
               "environments": sorted({r["environment"] for r in kept}),
               "status_counts": dict(Counter(r["status"] for r in rows)),
               "classification_accuracy": None, "live_hardware_validated": False}
    output.mkdir(parents=True, exist_ok=True)
    atomic_json(output / "summary.json", summary)
    cards = "".join('<div class="count">%s<strong>%s</strong></div>' % (html.escape(a.replace('_', ' ').title()), counts[a]) for a in ACTIVITIES)
    entries = []
    import base64
    for row in kept:
        path = store.path(row["id"])
        image = base64.b64encode((path / "spectrogram.png").read_bytes()).decode()
        q = row.get("quality", {})
        entries.append('<article><img src="data:image/png;base64,%s" alt="Trial spectrogram"><div><h3>%s</h3><p>%s · %s</p><p>Trial: %s</p><p>Packets: %s · Quality: %s</p><p>Labels are operator annotations. Image intensity shows relative amplitude-modulation power.</p></div></article>' % (image, html.escape(row['activity'].replace('_',' ').title()), html.escape(row['subject']), html.escape(row['environment']), row['id'], row.get('packets','—'), 'passed' if q.get('ok') else 'needs review'))
    notice = "SOFTWARE DEMONSTRATION ONLY: generated test signals. These are not volunteer recordings or evidence of recognition accuracy." if store.mode == "demo" else "Recorded/replayed CSI preparation report. Labels describe the operator's annotation; no classifier was trained or evaluated."
    page = '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>CSI Dataset Preparation Report</title><style>body{font:15px Segoe UI,Arial;color:#18363a;background:#f3f6f6;max-width:1000px;margin:40px auto;padding:24px}h1{font-size:34px}.notice{background:#fff1d3;padding:18px;border-left:4px solid #b58329;line-height:1.6}.counts{display:flex;gap:12px;flex-wrap:wrap}.count{background:white;padding:20px;flex:1;min-width:130px}.count strong{display:block;font-size:28px;margin-top:10px}article{display:flex;gap:25px;background:#fff;padding:24px;margin:22px 0;border-radius:10px}img{width:224px;height:224px}p{line-height:1.6}small{color:#5c7171}@media(max-width:600px){article{display:block}}@media print{article{break-inside:avoid}body{margin:0;background:white}}</style><p>PHASE 01 / DATASET PREPARATION</p><h1>CSI Recording Studio</h1><p class="notice">'+notice+'</p><h2>Kept trials by activity</h2><div class="counts">'+cards+'</div><p>%s kept trials · %s subject IDs · %s environments</p>' % (len(kept),len(summary['subjects']),len(summary['environments'])) + ''.join(entries) + '<h2>What these results establish</h2><p>The software parses and prepares CSI recordings, performs quality checks, creates amplitude features and exports labeled samples. A spectrogram shows signal variation; a plotted difference between activities does not establish recognition accuracy.</p><p>Processing: 52 occupied OFDM tones → 100 Hz resampling → Hampel → fractional amplitude → 0.3–30 Hz band-pass → three per-trial PCA components → Gaussian-window spectrogram → 224 × 224 image.</p><p>Future work: volunteer collection, model training, subject-independent evaluation and Raspberry Pi live inference.</p><small>Raw data remains unchanged. Discarded/unreviewed trials are excluded. Demo, replay and real recordings are stored separately.</small></html>'
    (output / "index.html").write_text(page, encoding="utf-8")
    return summary

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", choices=["demo", "real", "replay"], default="demo")
    p.add_argument("--config", default=str(ROOT / "config.yaml"))
    p.add_argument("--export", action="store_true")
    args = p.parse_args()
    cfg = load_config(args.config)
    store = Store(cfg["storage"]["data_dir"], args.source)
    dest = ROOT / "reports" / args.source
    print(build_report(store, dest))
    if args.export:
        print(store.export())
    print("Report:", dest / "index.html")

if __name__ == "__main__":
    main()
