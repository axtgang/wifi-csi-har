"""CNN v2: the pilot's spectrogram CNN plus the three planned improvements.

1. PCA signals: a small 1-D CNN reads the 3 PCA traces (and their magnitudes) next to the
   ResNet-18 image branch; the two feature vectors are joined before the classifier.
2. Activity crop: each trial is cut to the --crop seconds with the most motion energy
   (found from the spectrogram, unsupervised, same rule for every class), so a short fall
   is not diluted by seconds of standing still. Training jitters the crop by about ±0.5 s.
3. Longer training: 40 epochs by default (the pilot used 20).

Every part can be switched off, so the same script also reproduces the ablations:
    --no-signals      image branch only
    --no-image        signal branch only (fast)
    --crop 0          full 9 s window, no crop
    --no-pretrained   ResNet-18 from random weights (used when ImageNet weights cannot download)

Evaluation is leave-one-person-out, exactly as in ml/cnn_pilot.py.

usage:  .venv-ml\\Scripts\\python.exe ml\\cnn_v2.py [--data data/dataset/dataset_all.npz]
        [--out reports/cnn-v2] [--epochs 40] [--seeds 2] [--crop 5]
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
ap.add_argument("--out", default="reports/cnn-v2")
ap.add_argument("--epochs", type=int, default=40)
ap.add_argument("--seeds", type=int, default=2)
ap.add_argument("--batch", type=int, default=16)
ap.add_argument("--crop", type=float, default=5.0, help="seconds kept around the activity; 0 = full window")
ap.add_argument("--no-signals", action="store_true")
ap.add_argument("--no-image", action="store_true")
ap.add_argument("--no-pretrained", action="store_true")
ap.add_argument("--save-model", action="store_true", help="also train on everyone and save the model")
args = ap.parse_args()
if args.no_signals and args.no_image:
    ap.error("--no-signals and --no-image together leave nothing to train on")
USE_IMG, USE_SIG = not args.no_image, not args.no_signals
out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")

d = np.load(args.data, allow_pickle=False)
gray = torch.tensor(d["images"], dtype=torch.float32) / 255.0        # N,224,224 (rows: high->low freq)
labels_txt, subjects = d["labels"], d["subjects"]
CLASSES = [c for c in ["empty", "walking", "sitting_down", "falling", "picking_up"] if c in set(labels_txt)]
y = torch.tensor([CLASSES.index(c) for c in labels_txt])
PEOPLE = sorted(set(subjects))
N, H, W = gray.shape
WINDOW_S = 9.0                                                         # spectrogram time span
SIG_LEN = 256                                                          # signal samples fed to the 1-D CNN

# ---- PCA signals: trim to each trial's real length, scale by one global SD per component ----
lengths = d["lengths"].astype(int)
sig_raw = torch.tensor(d["signals"], dtype=torch.float32).permute(0, 2, 1)   # N,3,T
for i, L in enumerate(lengths):
    sig_raw[i, :, L:] = 0
valid = torch.cat([sig_raw[i, :, :L] for i, L in enumerate(lengths)], 1)
sig_raw = sig_raw / valid.std(1).clamp(min=1e-6).view(1, 3, 1)

# ---- activity centre per trial: column of peak motion energy (no labels used) ----
crop_cols = int(round(args.crop / WINDOW_S * W)) if args.crop > 0 else W
crop_cols = min(crop_cols, W)
motion = gray[:, : int(H * 0.85), :].mean(1)                          # drop the lowest (static) rows
motion = motion - motion.median(1, keepdim=True).values
kernel = torch.ones(1, 1, crop_cols) / crop_cols
score = F.conv1d(motion.unsqueeze(1), kernel).squeeze(1)              # N, W-crop_cols+1
start0 = score.argmax(1)                                              # best window start per trial
print(f"{N} trials, classes {CLASSES}, people {PEOPLE}, device {dev}, "
      f"image={USE_IMG} signals={USE_SIG} crop={args.crop}s ({crop_cols} cols) "
      f"pretrained={not args.no_pretrained}")

MEAN = torch.tensor([0.485, 0.456, 0.406]).view(1, 3, 1, 1)
STD = torch.tensor([0.229, 0.224, 0.225]).view(1, 3, 1, 1)


def jet(x):  # x: B,H,W in [0,1] -> B,3,H,W ; matches csi_studio.processing.jet_colormap
    return torch.stack([torch.clamp(1.5 - torch.abs(4 * x - c), 0, 1) for c in (3, 2, 1)], 1)


def batch_views(idx, train):
    """Crop image and signal to the same time window; augment when training."""
    imgs, sigs = [], []
    for i in idx.tolist():
        s = int(start0[i])
        if train:
            s += int(torch.randint(-12, 13, (1,)))                    # ~±0.5 s
        s = max(0, min(W - crop_cols, s))
        img = gray[i, :, s:s + crop_cols]
        if crop_cols != W:
            img = F.interpolate(img[None, None], size=(H, W), mode="bilinear", align_corners=False)[0, 0]
        L = lengths[i]
        a, b = int(s / W * L), max(int((s + crop_cols) / W * L), int(s / W * L) + 8)
        sig = F.interpolate(sig_raw[i:i + 1, :, a:b], size=SIG_LEN, mode="linear", align_corners=False)[0]
        if train:
            g = float(torch.empty(1).uniform_(-0.08, 0.08))           # ~±2.4 dB on the image scale
            img = torch.clamp(img + g * (img > 0), 0, 1)
            if torch.rand(1) < 0.5:
                f0 = int(torch.randint(0, H - 20, (1,))); img[f0:f0 + int(torch.randint(5, 20, (1,)))] = 0
            if torch.rand(1) < 0.5:
                t0 = int(torch.randint(0, W - 20, (1,))); img[:, t0:t0 + int(torch.randint(5, 20, (1,)))] = 0
            img = torch.clamp(img + 0.01 * torch.randn_like(img), 0, 1)
            sig = sig * float(torch.empty(1).uniform_(0.8, 1.25)) + 0.02 * torch.randn_like(sig)
        imgs.append(img); sigs.append(sig)
    img = (jet(torch.stack(imgs)) - MEAN) / STD
    sig = torch.stack(sigs)
    sig = torch.cat([sig, sig.abs()], 1)                              # PCA sign is arbitrary: add magnitude
    return img.to(dev), sig.to(dev)


class SignalNet(nn.Module):
    def __init__(self, cin=6):
        super().__init__()
        layers, c = [], cin
        for co in (32, 64, 128):
            layers += [nn.Conv1d(c, co, 7, padding=3), nn.BatchNorm1d(co), nn.ReLU(), nn.MaxPool1d(2)]
            c = co
        self.body = nn.Sequential(*layers)
        self.dim = 2 * c

    def forward(self, x):
        h = self.body(x)
        return torch.cat([h.mean(2), h.amax(2)], 1)


class Fusion(nn.Module):
    def __init__(self):
        super().__init__()
        dim = 0
        if USE_IMG:
            weights = None if args.no_pretrained else torchvision.models.ResNet18_Weights.IMAGENET1K_V1
            self.img = torchvision.models.resnet18(weights=weights)
            dim += self.img.fc.in_features
            self.img.fc = nn.Identity()
        if USE_SIG:
            self.sig = SignalNet()
            dim += self.sig.dim
        self.fc = nn.Sequential(nn.Dropout(0.3), nn.Linear(dim, len(CLASSES)))

    def forward(self, img, sig):
        feats = []
        if USE_IMG: feats.append(self.img(img))
        if USE_SIG: feats.append(self.sig(sig))
        return self.fc(torch.cat(feats, 1))


def train_eval(tr, te, seed, epochs=args.epochs):
    torch.manual_seed(seed); np.random.seed(seed)
    m = Fusion().to(dev)
    img_lr = 1e-4 if not args.no_pretrained else 1e-3                  # fine-tune gently only if pretrained
    groups = [{"params": m.fc.parameters(), "lr": 1e-3}]
    if USE_IMG: groups.append({"params": m.img.parameters(), "lr": img_lr})
    if USE_SIG: groups.append({"params": m.sig.parameters(), "lr": 1e-3})
    opt = torch.optim.AdamW(groups, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, epochs)
    counts = torch.bincount(y[tr], minlength=len(CLASSES)).float()
    weight = (counts.sum() / (len(CLASSES) * counts.clamp(min=1))).to(dev)
    hist = []
    for ep in range(epochs):
        m.train(); perm = tr[torch.randperm(len(tr))]; tot = 0.0
        for k in range(0, len(perm), args.batch):
            idx = perm[k:k + args.batch]
            if len(idx) < 2: continue                                   # BatchNorm needs 2+ samples
            img, sig = batch_views(idx, True)
            loss = F.cross_entropy(m(img, sig), y[idx].to(dev), weight=weight, label_smoothing=0.05)
            opt.zero_grad(); loss.backward(); opt.step(); tot += loss.item() * len(idx)
        sched.step(); hist.append(tot / len(tr))
    m.eval()
    with torch.no_grad():
        prob = torch.cat([m(*batch_views(te[k:k + 32], False)).softmax(1).cpu() for k in range(0, len(te), 32)])
    return prob.numpy(), hist, m


def confusion(true, pred):
    c = np.zeros((len(CLASSES), len(CLASSES)), int)
    for t, p in zip(true, pred): c[t, p] += 1
    return c


def macro_f1(c):
    return float(np.mean([0.0 if c[k, k] == 0 else 2 * c[k, k] / (c[:, k].sum() + c[k].sum())
                          for k in range(len(CLASSES))]))


t0 = time.time()
config = {"image_branch": USE_IMG, "signal_branch": USE_SIG, "crop_s": args.crop,
          "pretrained": not args.no_pretrained, "epochs": args.epochs, "seeds": args.seeds}
results = {"classes": CLASSES, "people": PEOPLE, "n_trials": N, "config": config, "device": str(dev)}
ally = y.numpy(); prob_sum = np.zeros((N, len(CLASSES))); folds = []; curves = {}
for person in PEOPLE:
    te = torch.tensor(np.where(subjects == person)[0]); tr = torch.tensor(np.where(subjects != person)[0])
    accs = []
    for seed in range(args.seeds):
        prob, hist, _ = train_eval(tr, te, seed)
        prob_sum[te.numpy()] += prob; accs.append(float((prob.argmax(1) == ally[te.numpy()]).mean()))
        curves[f"{person}_seed{seed}"] = hist
    folds.append({"test_person": person, "n_test": len(te), "acc_per_seed": [round(a, 3) for a in accs],
                  "acc_mean": round(float(np.mean(accs)), 3), "acc_std": round(float(np.std(accs)), 3)})
    print(f"  test on {person}: acc {np.mean(accs):.3f} ± {np.std(accs):.3f}  ({time.time() - t0:.0f} s)", flush=True)
pred = prob_sum.argmax(1)
C = confusion(ally, pred)
per_seed = [sum(f["acc_per_seed"][s] * f["n_test"] for f in folds) / N for s in range(args.seeds)]
results["leave_one_person_out"] = {
    "folds": folds,
    "accuracy_single_model_mean": round(float(np.mean(per_seed)), 3),
    "accuracy_single_model_std": round(float(np.std(per_seed)), 3),
    "accuracy_seed_ensemble": round(float((pred == ally).mean()), 3),
    "macro_f1_seed_ensemble": round(macro_f1(C), 3),
    "per_class_recall": {c: round(float(C[k, k] / max(C[k].sum(), 1)), 3) for k, c in enumerate(CLASSES)},
    "confusion_rows_true_cols_pred": C.tolist(),
}
np.save(out / "loso_probabilities.npy", prob_sum / args.seeds)
if args.save_model:
    _, _, final = train_eval(torch.arange(N), torch.arange(1), 0)
    torch.save({"state_dict": final.state_dict(), "classes": CLASSES, "config": config,
                "trained_on": PEOPLE, "n_trials": N}, out / "cnn_v2.pt")
results["minutes"] = round((time.time() - t0) / 60, 1)
(out / "results.json").write_text(json.dumps(results, indent=2))

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
fig, ax = plt.subplots(figsize=(6, 5), constrained_layout=True)
norm = C / C.sum(1, keepdims=True).clip(min=1)
ax.imshow(norm, cmap="Blues", vmin=0, vmax=1)
for i in range(len(CLASSES)):
    for j in range(len(CLASSES)):
        ax.text(j, i, f"{C[i, j]}\n{norm[i, j]:.0%}", ha="center", va="center",
                color="white" if norm[i, j] > .6 else "black", fontsize=9)
ax.set_xticks(range(len(CLASSES))); ax.set_xticklabels(CLASSES, rotation=20)
ax.set_yticks(range(len(CLASSES))); ax.set_yticklabels(CLASSES)
ax.set_xlabel("predicted"); ax.set_ylabel("true")
ax.set_title(f"Leave-one-person-out, accuracy {results['leave_one_person_out']['accuracy_seed_ensemble']:.0%}")
fig.savefig(out / "confusion_matrix.png", dpi=110); plt.close(fig)
print(json.dumps({k: results[k] for k in ("config", "leave_one_person_out", "minutes")}, indent=1))
