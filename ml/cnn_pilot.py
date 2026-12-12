"""CNN pilot: pretrained ResNet-18 on the Wi-Fi CSI spectrogram images.

Main test: leave-one-person-out (train on 3 people, test on the 4th, for each person),
so the score reflects people the model has never seen. A random trial split is also run
for reference only: it mixes each person's trials into both train and test and is optimistic.

usage:  .venv-ml\\Scripts\\python.exe ml\\cnn_pilot.py [--data data/dataset/dataset_all.npz]
        [--out reports/cnn-pilot] [--epochs 30] [--seeds 3]
"""
import argparse
import json
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
import torchvision

ap = argparse.ArgumentParser()
ap.add_argument("--data", default="data/dataset/dataset_all.npz")
ap.add_argument("--out", default="reports/cnn-pilot")
ap.add_argument("--epochs", type=int, default=30)
ap.add_argument("--seeds", type=int, default=3)
ap.add_argument("--batch", type=int, default=16)
args = ap.parse_args()
out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")

d = np.load(args.data, allow_pickle=False)
# Grey dB image (0 = -50 dB floor, 255 = -20 dB); colour is applied on the fly so augmentation
# happens in the measured intensity domain, then the same jet map as the Studio images.
gray = torch.tensor(d["images"], dtype=torch.float32) / 255.0          # N,224,224 (rows: high->low freq)
labels_txt, subjects, ids = d["labels"], d["subjects"], d["trial_ids"]
CLASSES = [c for c in ["empty", "walking", "sitting_down", "falling", "picking_up"] if c in set(labels_txt)]
y = torch.tensor([CLASSES.index(c) for c in labels_txt])
PEOPLE = sorted(set(subjects))
print(f"{len(y)} trials, classes {CLASSES}, people {PEOPLE}, device {dev}")

MEAN = torch.tensor([0.485, 0.456, 0.406]).view(1, 3, 1, 1)
STD = torch.tensor([0.229, 0.224, 0.225]).view(1, 3, 1, 1)

def jet(x):  # x: B,H,W in [0,1] -> B,3,H,W ; matches csi_studio.processing.jet_colormap
    return torch.stack([torch.clamp(1.5 - torch.abs(4 * x - c), 0, 1) for c in (3, 2, 1)], 1)

def to_input(x):
    return (jet(x) - MEAN.to(x.device)) / STD.to(x.device)

def augment(x):
    """Small, physically plausible changes: start-time jitter, gain jitter, masks, noise."""
    b, h, w = x.shape
    outx = torch.zeros_like(x)
    for i in range(b):
        s = int(torch.randint(-25, 26, (1,)))           # ~±1 s of the 9 s window
        if s >= 0: outx[i, :, s:] = x[i, :, :w - s]
        else: outx[i, :, :w + s] = x[i, :, -s:]
        g = float(torch.empty(1).uniform_(-0.08, 0.08))  # ~±2.4 dB on the 30 dB scale
        outx[i] = torch.clamp(outx[i] + g * (outx[i] > 0), 0, 1)
        if torch.rand(1) < 0.5:                          # frequency mask
            f0 = int(torch.randint(0, h - 20, (1,))); outx[i, f0:f0 + int(torch.randint(5, 20, (1,)))] = 0
        if torch.rand(1) < 0.5:                          # time mask
            t0 = int(torch.randint(0, w - 20, (1,))); outx[i, :, t0:t0 + int(torch.randint(5, 20, (1,)))] = 0
    return torch.clamp(outx + 0.01 * torch.randn_like(outx), 0, 1)

def make_model():
    m = torchvision.models.resnet18(weights=torchvision.models.ResNet18_Weights.IMAGENET1K_V1)
    m.fc = nn.Sequential(nn.Dropout(0.3), nn.Linear(m.fc.in_features, len(CLASSES)))
    return m.to(dev)

def train_eval(tr, te, seed, epochs=args.epochs, keep_model=False):
    torch.manual_seed(seed); np.random.seed(seed)
    m = make_model()
    head = list(m.fc.parameters()); body = [p for n, p in m.named_parameters() if not n.startswith("fc.")]
    opt = torch.optim.AdamW([{"params": body, "lr": 1e-4}, {"params": head, "lr": 1e-3}], weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, epochs)
    counts = torch.bincount(y[tr], minlength=len(CLASSES)).float()
    weight = (counts.sum() / (len(CLASSES) * counts.clamp(min=1))).to(dev)   # balance classes
    xtr, ytr = gray[tr], y[tr]
    hist = []
    for ep in range(epochs):
        m.train(); perm = torch.randperm(len(tr)); tot = 0.0
        for k in range(0, len(tr), args.batch):
            idx = perm[k:k + args.batch]
            xb = to_input(augment(xtr[idx]).to(dev)); yb = ytr[idx].to(dev)
            loss = F.cross_entropy(m(xb), yb, weight=weight, label_smoothing=0.05)
            opt.zero_grad(); loss.backward(); opt.step(); tot += loss.item() * len(idx)
        sched.step(); hist.append(tot / len(tr))
    m.eval()
    with torch.no_grad():
        logits = torch.cat([m(to_input(gray[te][k:k + 32].to(dev))).cpu() for k in range(0, len(te), 32)])
    prob = logits.softmax(1).numpy()
    return (prob, hist, m) if keep_model else (prob, hist, None)

def confusion(true, pred):
    c = np.zeros((len(CLASSES), len(CLASSES)), int)
    for t, p in zip(true, pred): c[t, p] += 1
    return c

def macro_f1(c):
    f = []
    for k in range(len(CLASSES)):
        tp = c[k, k]; p = c[:, k].sum(); r = c[k].sum()
        f.append(0.0 if tp == 0 else 2 * tp / (p + r))
    return float(np.mean(f))

t0 = time.time()
results = {"classes": CLASSES, "people": PEOPLE, "n_trials": int(len(y)), "epochs": args.epochs,
           "seeds": args.seeds, "model": "ResNet-18, ImageNet-pretrained, all layers fine-tuned",
           "input": "224x224 spectrogram (fixed -50..-20 dB), jet colour map", "device": str(dev)}

# ---------- 1. leave-one-person-out ----------
ally = y.numpy(); prob_sum = np.zeros((len(y), len(CLASSES))); fold_rows = []; curves = {}
for person in PEOPLE:
    te = np.where(subjects == person)[0]; tr = np.where(subjects != person)[0]
    accs = []
    for seed in range(args.seeds):
        prob, hist, _ = train_eval(torch.tensor(tr), torch.tensor(te), seed)
        prob_sum[te] += prob; accs.append(float((prob.argmax(1) == ally[te]).mean()))
        curves[f"{person}_seed{seed}"] = hist
    fold_rows.append({"test_person": person, "n_test": int(len(te)), "acc_per_seed": [round(a, 3) for a in accs],
                      "acc_mean": round(float(np.mean(accs)), 3), "acc_std": round(float(np.std(accs)), 3)})
    print(f"  test on {person}: acc {np.mean(accs):.3f} ± {np.std(accs):.3f}  ({time.time() - t0:.0f} s)")
pred = prob_sum.argmax(1)   # ensemble of the seeds
C = confusion(ally, pred)
per_seed_overall = [np.mean([r["acc_per_seed"][s] * r["n_test"] for r in fold_rows]) * len(PEOPLE) / len(y)
                    for s in range(args.seeds)]
results["leave_one_person_out"] = {
    "folds": fold_rows,
    "accuracy_single_model_mean": round(float(np.mean(per_seed_overall)), 3),
    "accuracy_single_model_std": round(float(np.std(per_seed_overall)), 3),
    "accuracy_seed_ensemble": round(float((pred == ally).mean()), 3),
    "macro_f1_seed_ensemble": round(macro_f1(C), 3),
    "per_class_recall": {c: round(float(C[k, k] / max(C[k].sum(), 1)), 3) for k, c in enumerate(CLASSES)},
    "confusion_rows_true_cols_pred": C.tolist(),
}
np.save(out / "loso_probabilities.npy", prob_sum / args.seeds)

# ---------- 2. random split (reference only; people mixed into train and test) ----------
rng = np.random.default_rng(0); folds = np.zeros(len(y), int)
for k in range(len(CLASSES)):   # stratified 4-fold
    idx = rng.permutation(np.where(ally == k)[0]); folds[idx] = np.arange(len(idx)) % 4
rand_pred = np.zeros(len(y), int)
for f in range(4):
    te = np.where(folds == f)[0]; tr = np.where(folds != f)[0]
    prob, _, _ = train_eval(torch.tensor(tr), torch.tensor(te), 0)
    rand_pred[te] = prob.argmax(1)
Cr = confusion(ally, rand_pred)
results["random_split_reference"] = {"accuracy": round(float((rand_pred == ally).mean()), 3),
                                     "macro_f1": round(macro_f1(Cr), 3),
                                     "note": "Optimistic: the same people (and session) appear in train and test."}
print(f"  random split (reference): acc {(rand_pred == ally).mean():.3f}")

# ---------- 3. final model on everyone (for later tests on new people) ----------
_, _, final = train_eval(torch.arange(len(y)), torch.arange(1), 0, keep_model=True)
torch.save({"state_dict": final.state_dict(), "classes": CLASSES, "arch": "resnet18",
            "input": results["input"], "trained_on": PEOPLE, "n_trials": int(len(y))}, out / "cnn_pilot_resnet18.pt")
results["minutes"] = round((time.time() - t0) / 60, 1)

# ---------- simple baselines ----------
results["baselines"] = {"majority_class": round(float(np.bincount(ally).max() / len(ally)), 3),
                        "chance": round(1 / len(CLASSES), 3)}
(out / "results.json").write_text(json.dumps(results, indent=2))

# ---------- figures ----------
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
fig, axes = plt.subplots(1, 2, figsize=(12, 5), constrained_layout=True)
for ax, M, title in ((axes[0], C, f"Leave-one-person-out (unseen people)\naccuracy {results['leave_one_person_out']['accuracy_seed_ensemble']:.0%}"),
                     (axes[1], Cr, f"Random split (reference, optimistic)\naccuracy {results['random_split_reference']['accuracy']:.0%}")):
    norm = M / M.sum(1, keepdims=True).clip(min=1)
    ax.imshow(norm, cmap="Blues", vmin=0, vmax=1)
    for i in range(len(CLASSES)):
        for j in range(len(CLASSES)):
            ax.text(j, i, f"{M[i, j]}\n{norm[i, j]:.0%}", ha="center", va="center",
                    color="white" if norm[i, j] > .6 else "black", fontsize=9)
    ax.set_xticks(range(len(CLASSES))); ax.set_xticklabels(CLASSES, rotation=20)
    ax.set_yticks(range(len(CLASSES))); ax.set_yticklabels(CLASSES)
    ax.set_xlabel("predicted"); ax.set_ylabel("true"); ax.set_title(title)
fig.savefig(out / "confusion_matrices.png", dpi=110); plt.close(fig)

fig, ax = plt.subplots(figsize=(7, 4), constrained_layout=True)
names = [r["test_person"] for r in fold_rows]
ax.bar(names, [r["acc_mean"] for r in fold_rows], yerr=[r["acc_std"] for r in fold_rows], capsize=4, color="tab:blue")
ax.axhline(results["baselines"]["majority_class"], ls="--", color="gray", label="majority class")
ax.axhline(0.70, ls=":", color="tab:red", label="nearest-match baseline (70%)")
ax.set_ylim(0, 1); ax.set_ylabel("accuracy on the held-out person"); ax.legend(loc="lower right")
ax.set_title("CNN pilot: accuracy per held-out person (mean ± SD over seeds)")
fig.savefig(out / "accuracy_per_person.png", dpi=110); plt.close(fig)

fig, ax = plt.subplots(figsize=(7, 4), constrained_layout=True)
for k, h in curves.items(): ax.plot(h, lw=.8, alpha=.7)
ax.set_xlabel("epoch"); ax.set_ylabel("training loss"); ax.set_title("Training loss, all folds and seeds")
fig.savefig(out / "training_loss.png", dpi=100); plt.close(fig)
print(json.dumps({k: results[k] for k in ("leave_one_person_out", "random_split_reference", "baselines", "minutes")}, indent=1))
