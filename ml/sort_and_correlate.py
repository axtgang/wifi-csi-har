"""Sort kept trials from an export into activity folders and measure same-activity similarity.

usage: python sort_and_correlate.py dataset.npz out_dir
"""
import csv
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

src, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
d = np.load(src, allow_pickle=False)
FIRST = sys.argv[3] if len(sys.argv) > 3 else ""  # keep trials with id >= this
EXCLUDE = set(sys.argv[4].split(",")) if len(sys.argv) > 4 else set()  # id suffixes to drop
keep = (d["trial_ids"] >= FIRST) & np.array([t.split("_")[-1] not in EXCLUDE for t in d["trial_ids"]])
SUBJECT = sys.argv[5] if len(sys.argv) > 5 else ""
if SUBJECT:
    keep &= d["subjects"] == SUBJECT
print(f"keeping {keep.sum()} of {len(keep)}; dropped: {list(d['trial_ids'][~keep])}")
ids, labels, lengths = d["trial_ids"][keep], d["labels"][keep], d["lengths"][keep]
signals, images, rgb = d["signals"][keep], d["images"][keep], d["images_rgb"][keep]
d = {k: d[k][keep] for k in ("subjects", "environments", "sessions")}
# Channel 11 session started at 21:38 UTC; earlier trials were on channel 6 / older builds.
CH11_START = "20260924T213800Z"
def channel_of(t):
    # Channel history (UTC, from trial IDs): 6 until 21:38, 11 until ~22:45, then 3.
    return "ch6" if t < CH11_START else ("ch11" if t < "20260924T224500Z" else "ch3")
era = np.array([channel_of(t) for t in ids])
LATEST = max(set(era), key=list(era).count) if len(ids) else ""  # main channel of this set
ORDER = [a for a in ["empty", "walking", "sitting_down", "falling", "picking_up"] if a in set(labels)]
order = np.array(sorted(range(len(ids)), key=lambda i: (ORDER.index(labels[i]), era[i] != LATEST, ids[i])))

# ---------- 1. sort into folders ----------
index_rows = []
for i in order:
    folder = out / labels[i] / ids[i]
    folder.mkdir(parents=True, exist_ok=True)
    Image.fromarray(rgb[i]).save(folder / "spectrogram.png")
    Image.fromarray(images[i]).save(folder / "spectrogram_gray.png")
    n = int(lengths[i])
    with open(folder / "signals.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["time_s", "pc1", "pc2", "pc3"])
        for k in range(n):
            w.writerow([f"{k / 100:.2f}", *(f"{v:.6g}" for v in signals[i, k])])
    (folder / "info.json").write_text(json.dumps({
        "trial_id": str(ids[i]), "activity": str(labels[i]), "subject": str(d["subjects"][i]),
        "environment": str(d["environments"][i]), "session": str(d["sessions"][i]),
        "samples": n, "era": str(era[i])}, indent=2))
    index_rows.append([labels[i], ids[i], n, era[i]])

# per-activity montage
for act in ORDER:
    idx = [i for i in order if labels[i] == act]
    cols = 5; rows = (len(idx) + cols - 1) // cols
    fig, axes = plt.subplots(rows, cols, figsize=(2.4 * cols, 2.6 * rows), constrained_layout=True)
    for ax in np.atleast_1d(axes).flat:
        ax.axis("off")
    for ax, i in zip(np.atleast_1d(axes).flat, idx):
        ax.imshow(rgb[i]); ax.set_title(ids[i][-8:] + ("" if era[i] == LATEST else f" ({era[i]})"), fontsize=8,
                                        color="black" if era[i] == LATEST else "gray")
    fig.suptitle(f"{act}: {len(idx)} kept trials")
    fig.savefig(out / act / "_overview.png", dpi=90); plt.close(fig)

if len(ORDER) < 2:
    with open(out / "index.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["activity", "trial_id", "samples", "channel"]); w.writerows(index_rows)
    print("only", ORDER, "present; sorted", len(index_rows), "trials; skipping cross-activity correlation")
    sys.exit(0)

# ---------- 2. features ----------
def zrow(x):
    x = x - x.mean(axis=-1, keepdims=True)
    return x / (np.linalg.norm(x, axis=-1, keepdims=True) + 1e-12)

# (a) spectrogram image (grey dB image, flattened)
img = zrow(images[order].reshape(len(order), -1).astype(float))
C_img = img @ img.T

# (b) motion envelope over time: PCA sign/order does not matter here
T = int(lengths.min())
env = np.sqrt((signals[order, :T, :] ** 2).sum(axis=2))
kernel = np.ones(25) / 25  # 0.25 s smoothing
env = np.array([np.convolve(e, kernel, mode="same") for e in env])
env_z = zrow(env)
C_env = env_z @ env_z.T
# best correlation allowing a +-1 s shift (people start moving at slightly different times)
def best_lag_corr(a, b, max_lag=100):
    best = -1
    for lag in range(-max_lag, max_lag + 1, 5):
        if lag >= 0: x, y = a[lag:], b[:len(b) - lag]
        else: x, y = a[:lag], b[-lag:]
        x = x - x.mean(); y = y - y.mean()
        best = max(best, float(x @ y / (np.linalg.norm(x) * np.linalg.norm(y) + 1e-12)))
    return best
n = len(order)
C_lag = np.eye(n)
for a in range(n):
    for b in range(a + 1, n):
        C_lag[a, b] = C_lag[b, a] = best_lag_corr(env[a], env[b])

# (c) frequency profile: mean of each image row (frequency bin) over time -> Doppler content
prof = images[order].astype(float).mean(axis=2)
prof_z = zrow(prof)
C_freq = prof_z @ prof_z.T

lab = labels[order]; er = era[order]
summary = {}
def block_stats(C, name):
    res = {}
    for a in ORDER:
        ia = lab == a
        within = C[np.ix_(ia, ia)][~np.eye(ia.sum(), dtype=bool)]
        others = C[np.ix_(ia, ~ia)]
        # leave-one-out nearest neighbour: does the most similar other trial share the label?
        res[a] = {"within_mean": round(float(within.mean()), 3), "within_min": round(float(within.min()), 3),
                  "vs_other_mean": round(float(others.mean()), 3)}
    M = C.copy(); np.fill_diagonal(M, -np.inf)
    nn = lab[M.argmax(axis=1)]
    res["nearest_neighbour_accuracy"] = round(float((nn == lab).mean()), 3)
    res["per_class_nn_accuracy"] = {a: round(float((nn[lab == a] == a).mean()), 3) for a in ORDER}
    pairs = {}
    for a in ORDER:
        for b in ORDER:
            ia, ib = lab == a, lab == b
            blk = C[np.ix_(ia, ib)]
            if a == b: blk = blk[~np.eye(ia.sum(), dtype=bool)]
            pairs[f"{a}|{b}"] = round(float(blk.mean()), 3)
    res["class_pair_mean"] = pairs
    summary[name] = res
    return nn

nn_img = block_stats(C_img, "spectrogram_image")
nn_env = block_stats(C_env, "motion_envelope_aligned")
nn_lag = block_stats(C_lag, "motion_envelope_best_shift_1s")
nn_freq = block_stats(C_freq, "frequency_profile")

# per-trial outliers: within-class mean similarity (image), flag lowest
outliers = []
for a in ORDER:
    ia = np.where(lab == a)[0]
    for k in ia:
        others = [j for j in ia if j != k]
        outliers.append({"activity": a, "trial": str(ids[order][k]), "era": str(er[k]),
                         "img_within": round(float(C_img[k, others].mean()), 3),
                         "env_within": round(float(C_lag[k, others].mean()), 3),
                         "img_nn": str(nn_img[k]), "env_nn": str(nn_lag[k]),
                         "motion_ratio": None})
# activity-to-still energy ratio per trial (2-7 s activity window vs the rest)
t = np.arange(T) / 100
act_win = (t >= 2) & (t < 7)
for row, k in zip(outliers, [x for a in ORDER for x in np.where(lab == a)[0]]):
    e = env[k]
    row["motion_ratio"] = round(float(e[act_win].mean() / (e[~act_win].mean() + 1e-12)), 2)
summary["per_trial"] = outliers
(out / "correlation_summary.json").write_text(json.dumps(summary, indent=2))
with open(out / "index.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(["activity", "trial_id", "samples", "channel"]); w.writerows(index_rows)

# ---------- 3. figures ----------
fig, axes = plt.subplots(1, 3, figsize=(19, 6.4), constrained_layout=True)
bounds = np.cumsum([int((lab == a).sum()) for a in ORDER])
for ax, C, title in zip(axes, [C_img, C_lag, C_freq],
                        ["Spectrogram image correlation", "Motion envelope correlation (best shift within ±1 s)",
                         "Frequency-profile correlation"]):
    im = ax.imshow(C, cmap="RdBu_r", vmin=-1, vmax=1)
    for b in bounds[:-1]:
        ax.axhline(b - .5, color="k", lw=1); ax.axvline(b - .5, color="k", lw=1)
    centers = np.r_[0, bounds[:-1]] + np.diff(np.r_[0, bounds]) / 2 - .5
    ax.set_xticks(centers); ax.set_xticklabels(ORDER, rotation=20); ax.set_yticks(centers); ax.set_yticklabels(ORDER)
    for k in np.where(er != LATEST)[0]:
        ax.plot(-1.5, k, "<", color="gray", ms=4, clip_on=False)
    ax.set_title(title, fontsize=10)
fig.colorbar(im, ax=axes, shrink=.8, label="Pearson r")
fig.suptitle("P01 kept trials, grouped by activity (grey arrows = trials from an earlier channel)")
fig.savefig(out / "correlation_matrices.png", dpi=95); plt.close(fig)

# average envelope per activity (+- spread)
fig, ax = plt.subplots(figsize=(10, 4.2), constrained_layout=True)
colors = {"empty": "tab:gray", "walking": "tab:blue", "sitting_down": "tab:green", "falling": "tab:red"}
for a in ORDER:
    m = (lab == a) & (er == LATEST)
    e = env[m] / np.median(env[m][:, ~act_win], axis=1, keepdims=True)
    mu, sd = e.mean(0), e.std(0)
    ax.plot(t, mu, color=colors[a], label=f"{a} (n={m.sum()})"); ax.fill_between(t, mu - sd, mu + sd, color=colors[a], alpha=.15)
ax.axvspan(2, 7, color="orange", alpha=.08); ax.set_xlabel("time in trial (s); shaded = activity cue window")
ax.set_ylabel("motion energy / still-period median"); ax.legend(); ax.set_title("Average motion envelope per activity (main-channel trials), ±1 SD")
fig.savefig(out / "mean_envelope_per_activity.png", dpi=95); plt.close(fig)

# mean spectrogram per activity
fig, axes = plt.subplots(1, len(ORDER), figsize=(4 * len(ORDER), 4.4), constrained_layout=True)
for ax, a in zip(axes, ORDER):
    m = (lab == a) & (er == LATEST)
    ax.imshow(images[order][m].mean(0), cmap="jet", vmin=0, vmax=255, aspect="auto")
    ax.set_title(f"{a}: mean of {m.sum()}"); ax.axis("off")
fig.savefig(out / "mean_spectrogram_per_activity.png", dpi=95); plt.close(fig)

print(json.dumps({k: v for k, v in summary.items() if k != "per_trial"}, indent=1))
print("per-trial (lowest within-class image similarity first per activity):")
for a in ORDER:
    rows = sorted([r for r in outliers if r["activity"] == a], key=lambda r: r["img_within"])
    for r in rows:
        print(f"  {a:12s} {r['trial'][-8:]} {r['era']:7s} img_within={r['img_within']:.2f} env_within={r['env_within']:.2f} "
              f"ratio={r['motion_ratio']:.2f} nn_img={r['img_nn']} nn_env={r['env_nn']}")
