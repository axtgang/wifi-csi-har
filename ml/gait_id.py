"""Can the walking recordings tell us WHO is walking (gait identification)?

Two models (ResNet-18 on spectrograms; ridge classifier on movement spectra) and three splits:
  mixed      5 folds, each person's trials shuffled (optimistic: same session in train and test)
  blocks     5 folds of consecutive trials per person and room (less leakage between neighbours)
  new room   train in one room, test in the other (P01-P03; the fair test of gait)
Controls repeat the ridge test where there is no gait: empty-room trials, and the still start of walking trials.

    .venv-gpu\\Scripts\\python.exe ml\\gait_id.py
"""
import json
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from torchvision.models import resnet18

from train_cnn import augment, to_rgb

OUT = Path("reports/gait-id"); OUT.mkdir(parents=True, exist_ok=True)
DEV = "cuda" if torch.cuda.is_available() else "cpu"
d = np.load("data/dataset/dataset_all.npz", allow_pickle=False)
ids, subj, lab, room = (d[k] for k in ("trial_ids", "subjects", "labels", "environments"))
PEOPLE = sorted(set(subj.tolist())); who = np.array([PEOPLE.index(s) for s in subj])
images = torch.tensor(d["images"], dtype=torch.float32, device=DEV) / 255


def spectra(idx, t0, t1):
    """Log power in 20 frequency bands (0.4-30 Hz) for the 3 PCA signals between t0 and t1 seconds."""
    edges = np.geomspace(0.4, 30, 21); rows = []
    for i in idx:
        x = d["signals"][i][int(t0 * 100):min(int(t1 * 100), int(d["lengths"][i]))]
        p = np.abs(np.fft.rfft((x - x.mean(0)) * np.hanning(len(x))[:, None], 1024, axis=0)) ** 2
        f = np.fft.rfftfreq(1024, 0.01)
        rows.append(np.concatenate([[np.log10(p[(f >= a) & (f < b) if ((f >= a) & (f < b)).any() else [np.abs(f - a).argmin()], c].mean() + 1e-12)
                                     for a, b in zip(edges, edges[1:])] for c in range(3)]))
    return np.array(rows)


def ridge(xtr, ytr, xte, classes):
    m, s = xtr.mean(0), xtr.std(0) + 1e-9; xtr, xte = (xtr - m) / s, (xte - m) / s
    w = np.sqrt(1 / np.bincount(ytr, minlength=classes).clip(1)[ytr]); T = np.eye(classes)[ytr] * 2 - 1; b = (T * w[:, None] ** 2).sum(0) / (w ** 2).sum()
    A = xtr * w[:, None]; K = A @ A.T + 10 * np.median(w ** 2) * np.eye(len(A))
    return (xte @ (A.T @ np.linalg.solve(K, (T - b) * w[:, None])) + b).argmax(1)


def cnn(tr, te, classes, seed, epochs=40):
    torch.manual_seed(seed)
    net = resnet18(weights=None); net.fc = torch.nn.Sequential(torch.nn.Dropout(0.3), torch.nn.Linear(512, classes)); net.to(DEV)
    y = torch.tensor(who, device=DEV); count = torch.bincount(y[tr], minlength=classes).float()
    weight = count.sum() / (classes * count.clamp(min=1))
    opt = torch.optim.AdamW(net.parameters(), lr=1e-3, weight_decay=1e-4); sch = torch.optim.lr_scheduler.CosineAnnealingLR(opt, epochs)
    tr = torch.tensor(tr, device=DEV)
    for _ in range(epochs):
        net.train()
        for b in tr[torch.randperm(len(tr), device=DEV)].split(16):
            if len(b) < 2: continue
            loss = F.cross_entropy(net(to_rgb(augment(images[b]))), y[b], weight=weight, label_smoothing=0.05)
            opt.zero_grad(); loss.backward(); opt.step()
        sch.step()
    net.eval()
    with torch.no_grad(): return net(to_rgb(images[torch.tensor(te, device=DEV)])).softmax(1).cpu().numpy()


def folds(idx, blocks, seed=0, k=5):
    rng = np.random.default_rng(seed); f = np.zeros(len(idx), int)
    for p in set(who[idx]):
        for r in (set(room[idx]) if blocks else [None]):
            m = np.where((who[idx] == p) & ((room[idx] == r) if blocks else True))[0]
            if not len(m): continue
            m = m[np.argsort(ids[idx][m])] if blocks else rng.permutation(m)
            f[m] = np.arange(len(m)) * k // len(m) if blocks else np.arange(len(m)) % k
    return [(idx[f != j], idx[f == j]) for j in range(k) if (f == j).any()]


def score(name, splits, predict, classes=4):
    te = np.concatenate([b for _, b in splits]); pred = np.concatenate([predict(a, b) for a, b in splits]); C = np.zeros((classes, classes), int)
    for t, p in zip(who[te], pred): C[t, p] += 1
    n, k = int(C.sum()), int(np.trace(C)); recall = np.diag(C) / C.sum(1).clip(1)
    r = dict(correct=k, n=n, accuracy=round(k / n, 3), balanced=round(float(recall[C.sum(1) > 0].mean()), 3),
             always_most_common=round(float(C.sum(1).max() / n), 3), confusion=C.tolist())
    results[name] = r; print(f"{name:42s} {k:3d}/{n:<3d} {k/n:6.1%}  balanced {r['balanced']:.1%}  most-common {r['always_most_common']:.1%}  {C.tolist()}", flush=True)


results = {}
walk = np.where(lab == "walking")[0]; empty = np.where(lab == "empty")[0]
def rid(t0, t1, c=4): return lambda a, b: ridge(spectra(a, t0, t1), who[a], spectra(b, t0, t1), c)
def net(c=4): return lambda a, b: sum(cnn(a, b, c, s) for s in range(3)).argmax(1)
a3 = walk[(room[walk] == "room_a") & (who[walk] < 3)]; b3 = walk[room[walk] == "room_b"]
for tag, idx in (("walking", walk),):
    score("walking, mixed, ridge", folds(idx, False), rid(2, 7)); score("walking, blocks, ridge", folds(idx, True), rid(2, 7))
    score("walking, blocks, CNN", folds(idx, True), net()); score("walking, mixed, CNN", folds(idx, False), net())
for tag, tr, te in (("room_a -> room_b", a3, b3), ("room_b -> room_a", b3, a3)):
    score(f"walking, {tag}, ridge", [(tr, te)], rid(2, 7, 3), 3); score(f"walking, {tag}, CNN", [(tr, te)], net(3), 3)
ra = walk[room[walk] == "room_a"]; score("walking, room_a only, blocks, ridge", folds(ra, True), rid(2, 7))
ea = empty[room[empty] == "room_a"]; score("CONTROL empty, room_a only, blocks, ridge", folds(ea, True), rid(2, 7))
score("CONTROL still start, room_a, blocks, ridge", folds(ra, True), rid(0.2, 1.7))
score("CONTROL empty, all, blocks, ridge", folds(empty, True), rid(2, 7))
# CNN control: hide everything after the first ~1.3 s of movement-free time, so no walking is visible
full = images.clone(); images[:, :, 38:] = 0
score("CONTROL still start, blocks, CNN", folds(walk, True), net())
for tag, tr, te in (("room_a -> room_b", a3, b3), ("room_b -> room_a", b3, a3)):
    score(f"CONTROL still start, {tag}, CNN", [(tr, te)], net(3), 3)
    score(f"CONTROL still start, {tag}, ridge", [(tr, te)], rid(0.2, 1.7, 3), 3)
images.copy_(full)
(OUT / "results.json").write_text(json.dumps(dict(people=PEOPLE, walking_per_person_room={f"{p}/{r}": int(((who[walk] == i) & (room[walk] == r)).sum()) for i, p in enumerate(PEOPLE) for r in ("room_a", "room_b")}, results=results), indent=2))
