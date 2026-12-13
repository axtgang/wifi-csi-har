# CNN v2 ablation (leave-one-person-out, 172 trials, 4 people)

All runs: ResNet-18 from random weights (ImageNet weights could not be downloaded in the run
environment), lr 1e-3, 40 epochs, 2 seeds, the same augmentation. Accuracy = seed ensemble;
single = mean of single models. The pilot (`reports/cnn-pilot`, pretrained, lr 1e-4, 20 epochs) scored 71%.

| Variant | Accuracy | Single model | Macro-F1 | P01 | P02 | P03 | P04 | Empty | Walk | Sit | Fall |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Image, full 9 s (**default**) | 85% | 83% | 0.85 | 73% | 88% | 86% | 87% | 100% | 96% | 76% | 67% |
| Image + PCA signals, full | 84% | 82% | 0.85 | 67% | 90% | 84% | 90% | 100% | 90% | 79% | 70% |
| Image + PCA signals, 5 s crop | 83% | 80% | 0.84 | 57% | 84% | 92% | 90% | 100% | 79% | 81% | 74% |
| Image, 5 s crop | 83% | 80% | 0.83 | 60% | 77% | 96% | 87% | 92% | 88% | 81% | 70% |
| PCA signals only, full | 62% | 58% | 0.62 | 66% | 37% | 64% | 65% | 85% | 67% | 43% | 54% |
| PCA signals only, 5 s crop | 58% | 57% | 0.58 | 62% | 43% | 60% | 64% | 77% | 75% | 33% | 44% |

Findings:

- The jump from 71% to 85% comes from the training recipe, not from the extras: random weights,
  lr 1e-3 for the whole network, 40 epochs, and no time-shift augmentation (with no crop the
  window is fixed). Most likely the pilot's pretrained network at lr 1e-4 adapted too little;
  `--pretrained` lets you test that once the ImageNet weights can be downloaded. Walking is no longer confused with
  sitting down and falling; the remaining errors are sitting down ↔ falling.
- Adding the PCA signals made no measurable difference (84% vs 85%); on their own they reach 62%.
- The 5 s activity crop slightly helps sitting down/falling recall but hurts P01 and walking, so
  it is off by default.
- With 2 seeds and 4 people, differences of 1–3 points are within noise. Re-run the ablation
  after the next recording round.
