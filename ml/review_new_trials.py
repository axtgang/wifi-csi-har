"""Review the trials of one environment: movement level, timing, and similarity to the rest of the dataset.

usage: python ml/review_new_trials.py [environment=room_b] [out=reports/room-b-review]
Writes review.csv, summary.json and one spectrogram sheet per activity. It changes no dataset files.
"""
import csv, json, sys
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

envname = sys.argv[1] if len(sys.argv) > 1 else "room_b"
out = Path(sys.argv[2] if len(sys.argv) > 2 else "reports/room-b-review"); out.mkdir(parents=True, exist_ok=True)
d = np.load("data/dataset/dataset_all.npz", allow_pickle=False)
ids, subj, lab, room = (d[k] for k in ("trial_ids", "subjects", "labels", "environments"))
img, rgb, sig, length = d["images"], d["images_rgb"], d["signals"], d["lengths"]
ACT = ["empty", "walking", "sitting_down", "falling"]
n = len(ids); rows = []
Z = img.reshape(n, -1).astype(np.float32); Z -= Z.mean(1, keepdims=True); Z /= np.linalg.norm(Z, axis=1, keepdims=True) + 1e-9
C = Z @ Z.T; np.fill_diagonal(C, -np.inf)
for i in range(n):
    e = np.sqrt((sig[i, :length[i]] ** 2).sum(1)); e = np.convolve(e, np.ones(25) / 25, "same"); t = np.arange(len(e)) / 100
    inner = (t > .5) & (t < t[-1] - .5)          # ignore filter edges
    act, still = (t >= 2) & (t < 7), inner & ((t < 2) | (t >= 7))
    ratio = e[act].mean() / (e[still].mean() + 1e-12); peak = float(t[inner][e[inner].argmax()])
    flags = []
    if lab[i] != "empty" and ratio < 1.3: flags.append("little movement in activity window")
    if lab[i] != "empty" and not 2 <= peak <= 7.2: flags.append("peak movement outside activity window")
    rows.append(dict(trial_id=str(ids[i]), subject=str(subj[i]), room=str(room[i]), activity=str(lab[i]),
        motion_ratio=round(float(ratio), 2), peak_s=round(peak, 2), brightness=round(float(img[i].mean()), 2),
        most_similar_activity=str(lab[C[i].argmax()]), flags=flags))
lim = {r: np.percentile([x["brightness"] for x in rows if x["room"] == r and x["activity"] != "empty"], 25) for r in set(room.tolist())}
for x in rows:
    if x["activity"] == "empty" and x["brightness"] > lim[x["room"]]: x["flags"].append("movement visible in empty room")
new = [x for x in rows if x["room"] == envname]
with open(out / "review.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=list(new[0])); w.writeheader()
    for x in sorted(new, key=lambda x: (x["subject"], x["activity"], x["trial_id"])): w.writerow({**x, "flags": "; ".join(x["flags"])})
S = {}
for r in sorted(set(room.tolist())):
    for a in ACT:
        q = [x for x in rows if x["room"] == r and x["activity"] == a]
        S[f"{r}/{a}"] = dict(n=len(q), motion_ratio=round(float(np.median([x["motion_ratio"] for x in q])), 2),
            brightness=round(float(np.median([x["brightness"] for x in q])), 2), flagged=sum(bool(x["flags"]) for x in q),
            most_similar_same_activity=round(np.mean([x["most_similar_activity"] == a for x in q]), 2))
(out / "summary.json").write_text(json.dumps(S, indent=2))
for a in ACT:
    idx = [i for i in range(n) if room[i] == envname and lab[i] == a]; idx.sort(key=lambda i: (subj[i], ids[i]))
    c = 8; r = -(-len(idx) // c); fig, ax = plt.subplots(r, c, figsize=(c * 1.8, r * 2.05), constrained_layout=True, squeeze=False)
    for z in ax.flat: z.axis("off")
    for z, i in zip(ax.flat, idx):
        z.imshow(rgb[i]); z.set_title(f"{subj[i]} {ids[i][-8:]}", fontsize=8, color="crimson" if rows[i]["flags"] else "black")
    fig.suptitle(f"{envname} {a}: {len(idx)} trials (red = flagged)"); fig.savefig(out / f"{a}.png", dpi=85); plt.close(fig)
for k, v in S.items(): print(k, v)
for x in new:
    if x["flags"]: print(x["subject"], x["activity"], x["trial_id"][-8:], x["motion_ratio"], x["peak_s"], x["brightness"], x["flags"])
