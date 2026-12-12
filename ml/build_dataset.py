"""Build data/dataset from a Studio export: one folder per person (split by activity),
dataset_all.npz + dataset_<person>.npz, and a cross-person similarity check.

usage:  python ml/build_dataset.py <studio export dataset.npz> [out_dir] [rules.json]
        defaults: out_dir = data/dataset, rules = ml/dataset_rules.json

The rules file records the team's curation decisions (subject relabels, trials to
drop) so the same dataset can be rebuilt from a fresh Pi export.
"""
import csv
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

here = Path(__file__).parent
raw_src = Path(sys.argv[1])
out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("data/dataset")
rules_path = Path(sys.argv[3]) if len(sys.argv) > 3 else here / "dataset_rules.json"
rules = json.loads(rules_path.read_text(encoding="utf-8"))
out.mkdir(parents=True, exist_ok=True)

# 1. subject relabels (the Studio can only relabel activity, so these live here)
d0 = np.load(raw_src, allow_pickle=False)
arrays0 = {k: d0[k] for k in d0.files}
subjects0 = arrays0["subjects"].copy()
applied = {}
for suffix, fix in rules.get("subject_corrections", {}).items():
    hit = [i for i, t in enumerate(arrays0["trial_ids"]) if t.endswith(suffix)]
    for i in hit:
        if subjects0[i] == fix["from"]:
            subjects0[i] = fix["to"]; applied[str(arrays0["trial_ids"][i])] = fix
arrays0["subjects"] = subjects0
tmp = Path(tempfile.mkdtemp()) / "export_corrected.npz"
np.savez_compressed(tmp, **arrays0)
src = tmp
print("subject corrections applied:", list(applied))
d = np.load(src, allow_pickle=False)
ids, subj, lab = d["trial_ids"], d["subjects"], d["labels"]

# 2. per-person rules: drop trials before a start trial id, and listed trial ids
RULES = {s: (r.get("first_trial", ""), ",".join(r.get("exclude", [])) or "none")
         for s, r in rules.get("per_subject", {}).items()}
keep = np.ones(len(ids), bool)
for s, (first, excl) in RULES.items():
    m = subj == s
    keep &= ~(m & ((ids < first) | np.array([t.split("_")[-1] in excl.split(",") for t in ids])))
print("dropped by rules:", sorted(ids[~keep]))

# per-subject folders (reuses the P01 sorter)
for s in sorted(set(subj)):
    first, excl = RULES.get(s, ("", "none"))
    r = subprocess.run([sys.executable, "-I", str(here / "sort_and_correlate.py"), str(src), str(out / s), first, excl, s],
                       capture_output=True, text=True)
    if r.returncode:
        print(r.stderr); raise SystemExit(f"sorting {s} failed")
    print(s, "->", r.stdout.splitlines()[0][:40])

# combined dataset file in the Studio export format
arrays = {k: (d[k][keep] if d[k].ndim and d[k].shape[0] == len(ids) else d[k]) for k in d.files}
np.savez_compressed(out / "dataset_all.npz", **arrays)
ids, subj, lab = arrays["trial_ids"], arrays["subjects"], arrays["labels"]
images, signals, lengths = arrays["images"], arrays["signals"], arrays["lengths"]
SUBJ = sorted(set(subj)); ACT = [a for a in ["empty", "walking", "sitting_down", "falling", "picking_up"] if a in set(lab)]
with open(out / "index.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(["subject", "activity", "trial_id", "samples", "folder"])
    for i in np.lexsort((ids, lab, subj)):
        w.writerow([subj[i], lab[i], ids[i], int(lengths[i]), f"{subj[i]}/{lab[i]}/{ids[i]}"])
table = {s: {a: int(((subj == s) & (lab == a)).sum()) for a in ACT} for s in SUBJ}

# ---------- cross-subject similarity ----------
def zrow(x):
    x = x - x.mean(axis=-1, keepdims=True)
    return x / (np.linalg.norm(x, axis=-1, keepdims=True) + 1e-12)
Z = zrow(images.reshape(len(ids), -1).astype(float)); C = Z @ Z.T
T = int(lengths.min()); env = np.sqrt((signals[:, :T] ** 2).sum(2))
env = np.array([np.convolve(e, np.ones(25) / 25, mode="same") for e in env])

def best_lag(a, b, max_lag=100):
    best = -1.0
    for lag in range(-max_lag, max_lag + 1, 5):
        x, y = (a[lag:], b[:len(b) - lag]) if lag >= 0 else (a[:lag], b[-lag:])
        x = x - x.mean(); y = y - y.mean()
        best = max(best, float(x @ y / (np.linalg.norm(x) * np.linalg.norm(y) + 1e-12)))
    return best
n = len(ids); E = np.eye(n)
for i in range(n):
    for j in range(i + 1, n):
        E[i, j] = E[j, i] = best_lag(env[i], env[j])

def mean_block(M, mi, mj, same):
    blk = M[np.ix_(mi, mj)]
    if same:
        blk = blk[~np.eye(len(blk), dtype=bool)] if blk.shape[0] == blk.shape[1] else blk
    return float(np.mean(blk)) if blk.size else float("nan")

summary = {"counts": table, "dropped_by_rules": [str(t) for t in sorted(d["trial_ids"][~keep])],
           "subject_corrections": applied, "rules_file": str(rules_path)}
# one dataset file per person, same format
for s in SUBJ:
    k = subj == s
    np.savez_compressed(out / s / f"dataset_{s}.npz", **{f: (v[k] if v.ndim and v.shape[0] == len(ids) else v) for f, v in arrays.items()})
(out / "corrections.json").write_text(json.dumps({"rules_file": str(rules_path), "subject_corrections": applied,
    "dropped_by_rules": summary["dropped_by_rules"]}, indent=2))
for name, M in (("spectrogram_image", C), ("motion_envelope_best_shift_1s", E)):
    res = {}
    # same activity: within one person vs across different people
    for a in ACT:
        within, across = [], []
        for s in SUBJ:
            ms = (subj == s) & (lab == a)
            if ms.sum() > 1: within.append(mean_block(M, ms, ms, True))
            for s2 in SUBJ:
                if s2 > s:
                    m2 = (subj == s2) & (lab == a)
                    if ms.any() and m2.any(): across.append(mean_block(M, ms, m2, False))
        other = [mean_block(M, lab == a, lab == b, False) for b in ACT if b != a]
        res[a] = {"same_person": round(np.mean(within), 3), "different_people": round(np.mean(across), 3),
                  "other_activities": round(np.mean(other), 3)}
    # leave-one-subject-out nearest neighbour: label of the most similar trial from OTHER people
    Mx = M.copy()
    for s in SUBJ:
        ms = subj == s; Mx[np.ix_(ms, ms)] = -np.inf
    nn = lab[Mx.argmax(1)]
    res["cross_person_nn_accuracy"] = round(float((nn == lab).mean()), 3)
    res["cross_person_nn_per_subject"] = {s: round(float((nn[subj == s] == lab[subj == s]).mean()), 3) for s in SUBJ}
    res["cross_person_nn_per_activity"] = {a: round(float((nn[lab == a] == a).mean()), 3) for a in ACT}
    conf = {a: {b: int(((lab == a) & (nn == b)).sum()) for b in ACT} for a in ACT}
    res["cross_person_confusion"] = conf
    Mw = M.copy(); np.fill_diagonal(Mw, -np.inf)
    nn_any = lab[Mw.argmax(1)]
    res["any_trial_nn_accuracy"] = round(float((nn_any == lab).mean()), 3)
    summary[name] = res
(out / "cross_subject_summary.json").write_text(json.dumps(summary, indent=2))

# ---------- figures ----------
order = np.lexsort((ids, subj, [ACT.index(a) for a in lab]))
fig, ax = plt.subplots(figsize=(11, 10), constrained_layout=True)
im = ax.imshow(C[np.ix_(order, order)], cmap="RdBu_r", vmin=-1, vmax=1)
pos = 0
for a in ACT:
    k = int((lab == a).sum()); ax.axhline(pos - .5, color="k", lw=1.2); ax.axvline(pos - .5, color="k", lw=1.2)
    ax.text(pos + k / 2, -3, a, ha="center", fontsize=10)
    sub_pos = pos
    for s in SUBJ:
        ks = int(((lab == a) & (subj == s)).sum())
        if ks:
            ax.text(-3, sub_pos + ks / 2, s, ha="right", va="center", fontsize=7)
            if sub_pos != pos:
                ax.axhline(sub_pos - .5, color="gray", lw=.4); ax.axvline(sub_pos - .5, color="gray", lw=.4)
        sub_pos += ks
    pos += k
ax.set_xticks([]); ax.set_yticks([])
ax.set_title("Spectrogram correlation, all people (grouped by activity, then person)\n", fontsize=11)
fig.colorbar(im, ax=ax, shrink=.7, label="Pearson r")
fig.savefig(out / "correlation_all_people.png", dpi=90); plt.close(fig)

fig, axes = plt.subplots(len(SUBJ), len(ACT), figsize=(3.2 * len(ACT), 3 * len(SUBJ)), constrained_layout=True)
for r, s in enumerate(SUBJ):
    for c, a in enumerate(ACT):
        ax = axes[r, c]; m = (subj == s) & (lab == a)
        if m.any(): ax.imshow(images[m].mean(0), cmap="jet", vmin=0, vmax=255, aspect="auto")
        ax.set_xticks([]); ax.set_yticks([])
        if r == 0: ax.set_title(a)
        if c == 0: ax.set_ylabel(s, fontsize=12)
        ax.text(5, 15, f"n={int(m.sum())}", color="white", fontsize=8)
fig.suptitle("Average spectrogram per person and activity")
fig.savefig(out / "mean_spectrogram_per_person.png", dpi=85); plt.close(fig)

t = np.arange(T) / 100; aw = (t >= 2) & (t < 7)
fig, axes = plt.subplots(1, len(ACT), figsize=(4.2 * len(ACT), 3.6), sharey=True, constrained_layout=True)
for ax, a in zip(axes, ACT):
    for s in SUBJ:
        m = (subj == s) & (lab == a)
        if m.any():
            e = env[m] / np.median(env[m][:, ~aw], axis=1, keepdims=True); ax.plot(t, e.mean(0), label=s)
    ax.axvspan(2, 7, color="orange", alpha=.08); ax.set_title(a); ax.set_xlabel("time (s)")
axes[0].set_ylabel("motion energy / still median"); axes[0].legend()
fig.suptitle("Average motion curve per person")
fig.savefig(out / "mean_envelope_per_person.png", dpi=90); plt.close(fig)

print(json.dumps(summary["counts"], indent=1))
for name in ("spectrogram_image", "motion_envelope_best_shift_1s"):
    r = summary[name]; print("\n==", name, "| cross-person NN", r["cross_person_nn_accuracy"], "| any-trial NN", r["any_trial_nn_accuracy"])
    print("   per subject", r["cross_person_nn_per_subject"]); print("   per activity", r["cross_person_nn_per_activity"])
    for a in ACT: print("  ", a, r[a])
    print("   confusion (rows=true, cols=nearest other-person label):")
    for a in ACT: print("    ", f"{a:12s}", [r["cross_person_confusion"][a][b] for b in ACT])
