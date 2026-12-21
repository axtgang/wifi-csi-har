"""Show what the trained CNN predicts for different spectrograms.

Run ml\\train_cnn.py first, then either:
    .venv-gpu\\Scripts\\python.exe ml\\predict_cnn.py           one random spectrogram of each activity
    .venv-gpu\\Scripts\\python.exe ml\\predict_cnn.py --pick    choose the spectrogram images yourself
Results are printed in the terminal. Add --show to also see the pictures.
"""
import argparse
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import torch
from PIL import Image
from torchvision.models import resnet18

from train_cnn import to_rgb

parser = argparse.ArgumentParser()
parser.add_argument("images", nargs="*", help="spectrogram.png files to classify")
parser.add_argument("--pick", action="store_true", help="choose the images in a file window")
parser.add_argument("--data", default="data/dataset/dataset_all.npz")
parser.add_argument("--model", default="reports/class-demo/model.pt")
parser.add_argument("--seed", type=int, default=None, help="repeat the same random choice")
parser.add_argument("--show", action="store_true", help="also show the spectrograms in a window")
args = parser.parse_args()
if not Path(args.model).exists():
    raise SystemExit("No trained model yet. Run ml\\train_cnn.py first.")

# 1. Load the trained CNN
saved = torch.load(args.model, map_location="cpu", weights_only=True)
classes, test_person = saved["classes"], saved["test_person"]
model = resnet18(weights=None)
model.fc = torch.nn.Sequential(torch.nn.Dropout(0.3), torch.nn.Linear(512, len(classes)))
model.load_state_dict(saved["weights"])
model.eval()

# 2. Get the spectrograms
data = np.load(args.data, allow_pickle=False)
ids = data["trial_ids"].tolist()
files = args.images
if args.pick:
    from tkinter import Tk, filedialog
    Tk().withdraw()
    files = filedialog.askopenfilenames(title="Choose up to 5 spectrograms", filetypes=[("Spectrogram", "*.png")],
                                        initialdir=Path("data/dataset", test_person).resolve())
    if not files:
        raise SystemExit("No image chosen.")
if len(files) > 5:
    raise SystemExit("Choose at most 5 images.")
samples = []                                            # (picture, CNN input, name, true activity, person)
if files:
    mean, std = np.array([0.485, 0.456, 0.406]), np.array([0.229, 0.224, 0.225])
    for file in map(Path, files):
        picture = Image.open(file)
        if picture.size != (224, 224):
            raise SystemExit(f"{file.name} is not a 224 x 224 spectrogram. Choose a spectrogram.png from data\\dataset.")
        if picture.mode == "L":
            inputs = to_rgb(torch.tensor(np.array(picture), dtype=torch.float32)[None] / 255)[0]
        else:
            rgb = np.array(picture.convert("RGB")) / 255
            inputs = torch.tensor(((rgb - mean) / std).transpose(2, 0, 1), dtype=torch.float32)
        name = file.resolve().parent.name
        known = ids.index(name) if name in ids else None
        samples.append((np.array(picture), inputs, name if known is not None else file.name,
                        str(data["labels"][known]) if known is not None else None,
                        str(data["subjects"][known]) if known is not None else None))
else:
    rng = np.random.default_rng(args.seed)
    picks = [rng.choice(np.where((data["subjects"] == test_person) & (data["labels"] == name))[0]) for name in classes]
    rng.shuffle(picks)
    for i in picks:
        inputs = to_rgb(torch.tensor(data["images"][i], dtype=torch.float32)[None] / 255)[0]
        samples.append((data["images_rgb"][i], inputs, ids[i], str(data["labels"][i]), test_person))

# 3. Predict: the CNN sees only the picture, never the true activity
with torch.no_grad():
    probability = model(torch.stack([s[1] for s in samples])).softmax(1).numpy()

# 4. Print the results
results = []
for (_, _, name, true, person), p in zip(samples, probability):
    guess = classes[p.argmax()]
    results.append("" if true is None else "correct" if guess == true else "WRONG")
    print(f"\nSpectrogram : {name}")
    if person not in (None, test_person):
        print(f"Note        : {person} was in the training data")
    for activity, value in zip(classes, p):
        print(f"   {activity:13s}{value:7.1%}  {'#' * round(value * 30)}")
    print(f"Predicted   : {guess}")
    print(f"Actual      : {true or 'unknown'}   {results[-1]}")
if any(results):
    print(f"\n{results.count('correct')} of {len(results) - results.count('')} correct")

# 5. Only with --show: the same results as pictures
if args.show:
    figure, axes = plt.subplots(2, len(samples), figsize=(max(3.4 * len(samples), 5), 6), constrained_layout=True, squeeze=False)
    for column, ((picture, _, _, true, _), p, result) in enumerate(zip(samples, probability, results)):
        axes[0, column].imshow(picture, cmap="gray"); axes[0, column].axis("off")
        axes[0, column].set_title(f"true: {true or 'unknown'}\npredicted: {classes[p.argmax()]}",
                                  color={"correct": "green", "WRONG": "red"}.get(result, "black"))
        axes[1, column].barh(classes, p); axes[1, column].set_xlim(0, 1); axes[1, column].invert_yaxis()
        axes[1, column].set_xlabel("probability")
    plt.show()
