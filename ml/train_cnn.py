"""Train a CNN (ResNet-18) to recognise activities from Wi-Fi CSI spectrograms.

The model trains on three people and is tested once on a fourth person it has never seen.

    .venv-gpu\\Scripts\\python.exe ml\\train_cnn.py --test-person P02
"""
import argparse
import time
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import torch
import torch.nn.functional as F
from torchvision.models import resnet18

CLASSES = ["empty", "walking", "sitting_down", "falling"]


def to_rgb(gray):
    """Turn grey spectrograms (batch, 224, 224) into normalised jet-colour images (batch, 3, 224, 224)."""
    rgb = torch.stack([(1.5 - (4 * gray - c).abs()).clamp(0, 1) for c in (3, 2, 1)], 1)
    mean = torch.tensor([0.485, 0.456, 0.406], device=gray.device).view(1, 3, 1, 1)
    std = torch.tensor([0.229, 0.224, 0.225], device=gray.device).view(1, 3, 1, 1)
    return (rgb - mean) / std


def augment(batch):
    """Small random changes, so the CNN does not just memorise the training images."""
    batch = batch.clone()
    for img in batch:
        img += (torch.rand(1).item() - 0.5) * 0.16 * (img > 0)              # signal a little stronger or weaker
        if torch.rand(1) < 0.5:                                             # hide a band of frequencies
            row = int(torch.randint(0, 204, (1,))); img[row:row + int(torch.randint(5, 20, (1,)))] = 0
        if torch.rand(1) < 0.5:                                             # hide a short moment in time
            col = int(torch.randint(0, 204, (1,))); img[:, col:col + int(torch.randint(5, 20, (1,)))] = 0
    return (batch + 0.01 * torch.randn_like(batch)).clamp(0, 1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", default="data/dataset/dataset_all.npz")
    parser.add_argument("--test-person", default="P02")
    parser.add_argument("--epochs", type=int, default=40)
    parser.add_argument("--batch", type=int, default=16)
    parser.add_argument("--lr", type=float, default=1e-3)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--out", default="reports/class-demo")
    parser.add_argument("--no-show", action="store_true", help="save the figure without opening a window")
    args = parser.parse_args()
    torch.manual_seed(args.seed)
    device = "cuda" if torch.cuda.is_available() else "cpu"

    # 1. Load the spectrograms and split them by person
    data = np.load(args.data, allow_pickle=False)
    x = torch.tensor(data["images"], dtype=torch.float32, device=device) / 255
    y = torch.tensor([CLASSES.index(name) for name in data["labels"]], device=device)
    is_test = torch.tensor(data["subjects"] == args.test_person, device=device)
    if not is_test.any():
        raise SystemExit(f"No trials for {args.test_person}. People: {sorted(set(data['subjects'].tolist()))}")
    x_train, y_train, x_test, y_test = x[~is_test], y[~is_test], x[is_test], y[is_test]
    print(f"Device        : {torch.cuda.get_device_name(0) if device == 'cuda' else 'CPU'}")
    print(f"Training      : {len(x_train)} trials from {sorted(set(data['subjects'].tolist()) - {args.test_person})}")
    print(f"Testing       : {len(x_test)} trials from {args.test_person} (never seen in training)")

    # 2. Build the CNN: ResNet-18 from random weights, with 4 outputs
    model = resnet18(weights=None)
    model.fc = torch.nn.Sequential(torch.nn.Dropout(0.3), torch.nn.Linear(512, len(CLASSES)))
    model.to(device)
    print(f"Model         : ResNet-18, {sum(p.numel() for p in model.parameters()):,} parameters\n")

    # 3. Loss, optimiser and learning-rate schedule
    counts = torch.bincount(y_train, minlength=len(CLASSES)).float()
    class_weight = counts.sum() / (len(CLASSES) * counts)                   # rarer activities count more
    optimiser = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=1e-4)
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(optimiser, args.epochs)

    # 4. Train
    losses, accuracies, start = [], [], time.time()
    for epoch in range(1, args.epochs + 1):
        model.train()
        total_loss = correct = seen = 0
        for batch in torch.randperm(len(x_train), device=device).split(args.batch):
            if len(batch) < 2:
                continue                                                    # batch norm needs at least 2 images
            output = model(to_rgb(augment(x_train[batch])))
            loss = F.cross_entropy(output, y_train[batch], weight=class_weight, label_smoothing=0.05)
            optimiser.zero_grad()
            loss.backward()
            optimiser.step()
            total_loss += loss.item() * len(batch)
            correct += (output.argmax(1) == y_train[batch]).sum().item()
            seen += len(batch)
        schedule.step()
        losses.append(total_loss / seen); accuracies.append(correct / seen)
        print(f"Epoch {epoch:2d}/{args.epochs}   loss {losses[-1]:.3f}   training accuracy {accuracies[-1]:6.1%}"
              f"   {time.time() - start:4.0f} s", flush=True)

    # 5. Test once on the unseen person
    model.eval()
    with torch.no_grad():
        predicted = torch.cat([model(to_rgb(part)).argmax(1) for part in x_test.split(32)])
    matrix = np.zeros((len(CLASSES), len(CLASSES)), int)
    for true, guess in zip(y_test.tolist(), predicted.tolist()):
        matrix[true, guess] += 1
    accuracy = np.trace(matrix) / matrix.sum()
    print(f"\nTEST ACCURACY on unseen person {args.test_person}: {accuracy:.1%} ({np.trace(matrix)} of {matrix.sum()})\n")
    print(f"{'activity':14s}{'precision':>10s}{'recall':>10s}{'trials':>8s}")
    for k, name in enumerate(CLASSES):
        print(f"{name:14s}{matrix[k, k] / max(matrix[:, k].sum(), 1):10.0%}{matrix[k, k] / max(matrix[k].sum(), 1):10.0%}"
              f"{matrix[k].sum():8d}")

    # 6. Save the model and the figure
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    torch.save({"weights": model.state_dict(), "classes": CLASSES, "test_person": args.test_person}, out / "model.pt")
    figure, (left, right) = plt.subplots(1, 2, figsize=(12, 4.8), constrained_layout=True)
    left.plot(range(1, args.epochs + 1), losses, label="training loss")
    left.plot(range(1, args.epochs + 1), accuracies, label="training accuracy")
    left.set_xlabel("epoch"); left.set_title("Learning curve"); left.legend()
    share = matrix / matrix.sum(1, keepdims=True).clip(min=1)
    right.imshow(share, cmap="Blues", vmin=0, vmax=1)
    for i in range(len(CLASSES)):
        for j in range(len(CLASSES)):
            right.text(j, i, matrix[i, j], ha="center", va="center", color="white" if share[i, j] > 0.6 else "black")
    right.set_xticks(range(len(CLASSES)), CLASSES); right.set_yticks(range(len(CLASSES)), CLASSES)
    right.set_xlabel("predicted"); right.set_ylabel("true")
    right.set_title(f"Unseen person {args.test_person}: {accuracy:.0%} correct")
    figure.savefig(out / "result.png", dpi=120)
    print(f"\nSaved {out / 'model.pt'} and {out / 'result.png'}")
    if not args.no_show:
        plt.show()


if __name__ == "__main__":
    main()
