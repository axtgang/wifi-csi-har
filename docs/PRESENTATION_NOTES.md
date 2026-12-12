# What to present for the 30% review

## One-minute explanation

Our project aims to recognise human activities using changes in Wi-Fi signals, without requiring a camera or a wearable device. The intended hardware is an ESP32 transmitter and a Raspberry Pi 4 CSI receiver. For this review, our scope is the recording and preprocessing system: label a trial, record CSI, check its quality, process amplitude signals, generate spectrograms and organise the accepted samples into a dataset. The five planned classes are walking, falling, sitting down, picking up an object and an empty room. Model training, recognition accuracy and live fall alerts belong to the next phase.

Before presenting, add an accurate status sentence: “The software is demonstrated using [synthetic input / a saved real recording / live hardware], and [the following hardware and volunteer checks are still pending].” Never remove that distinction to make progress look more complete.

## Suggested demonstration

1. Show the block diagram in `PROJECT_SCOPE.md` and identify where the 30% stops.
2. Show the input source. If live, show the configured transmitter MAC and measured received rate. If simulated/replayed, point to that label explicitly.
3. Enter subject, environment/layout, activity and notes. Explain that a trial ID and a date/environment-based session ID are saved automatically.
4. Start one guided trial and explain the stillness/activity phases.
5. Review the quality report, raw amplitude, filtered signal, PCA results and spectrogram.
6. Demonstrate keep/relabel/discard using an appropriate trial; show that accepted dataset counts follow the review decision.
7. Open a prepared numeric dataset and the image organisation. Explain that the labels were entered during collection, not predicted by a model.
8. Finish with the remaining work: volunteers, collection, held-out evaluation, classifier and measured Pi inference.

If actual hardware is not available, the demonstration proves software workflow and processing only. Report real volunteer counts separately from replayed or generated examples. If a live capture fails, show a clearly labelled saved recording and report the failure rather than calling replay “live”.

## Explain each output simply

| Output | What it means | What it does not establish |
|---|---|---|
| Received packet rate | Valid CSI arriving per unit time | Guaranteed transmission delivery or recognition accuracy |
| Raw amplitude | Channel magnitude changing over time | A recognised activity |
| Filtered signal | Variation remaining after the selected filters | That every remaining change came from a person |
| PCA variance | How much variation the retained components represent | Which activity occurred or whether accuracy improved |
| Spectrogram | Temporal frequency content of the processed signal | Calibrated body speed, successful classification or a fall alert |
| Dataset counts | Accepted examples and their labels | Dataset diversity or quality by themselves |
| Quality report | Whether the recording meets selected checks | Proof of generalisation to another room/person |

## Likely questions

**Why no phase correction?** This baseline uses one received link's amplitude. It preserves complex samples for future study but does not claim calibrated phase or fabricate a second receive channel.

**Why PCA?** It provides a compact representation of correlated subcarrier changes. We will test whether it improves the later classifier; explained variance is not an accuracy result.

**Is this the same as Wi-Sense?** It is a hardware and processing adaptation inspired by the paper. The exact methodological differences and source citation are in `LITERATURE_REVIEW.md`.

**Why stillness around the activity?** It creates a documented boundary and background context. The full 2 s still + 5 s action + 2 s still clip is processed and labelled as one trial. The activity's start/end times are saved in metadata; there is no automatic activity-only crop. The label is not a claim that the same action occurs throughout every second.

**Do different activities already have distinct patterns?** Only say what the real recordings support. Synthetic examples are not evidence. Even visually different examples do not prove reliable classification across volunteers.

**Can this protect an elderly person today?** No validated fall-detection performance is available at this stage. Elderly monitoring is a proposed future use case; current work is a research prototype.

**What are we completing next semester?** Expand the real dataset, train and compare models, evaluate on held-out people/sessions/layouts, and measure the complete live Raspberry Pi system.

## Status to fill in before presenting

| Evidence | Record the actual result |
|---|---|
| ESP32 board and flashed firmware | Pending until physically programmed and checked |
| Pi image/kernel/firmware compatibility | Pending until checked on the actual Pi |
| Live CSI capture | Pending until real packets are observed |
| Real volunteers / retained trials | Enter actual counts only |
| Five classes represented by real trials | Enter class counts; explain any missing class |
| Software verification | Use the delivered test/validation report; do not invent counts |
| Model accuracy | Not applicable: no classifier in this 30% |

This document is a presentation guide. It deliberately does not claim that the software author has performed physical experiments on your behalf.
