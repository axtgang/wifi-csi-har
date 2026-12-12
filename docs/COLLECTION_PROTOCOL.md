# Collection protocol

Use this protocol for the initial pilot and the larger collection next semester. It specifies **planned experiments**, not recordings already obtained.

## 1. Prepare a repeatable setup

- Place the ESP32 transmitter and Raspberry Pi receiver at marked positions, initially 3–4 m apart and 0.8–1 m above the floor as proposed in the project plan. These are starting positions to test, not proven optimal geometry.
- Use stable power and fixed device orientation. Mark the walking path, chair, object and mattress positions. Keep their positions consistent within a layout.
- Connect the Pi to the local network by Ethernet; reserve its built-in Wi-Fi for capture. Open the dashboard from outside the activity area if practical.
- Give each layout an ID, such as `roomA_layout01`. Record distances, heights, orientations, furniture and a simple sketch. A changed chair or mattress position is a layout change worth recording.
- Use one target participant at a time. Keep the operator still and in a documented position; for empty-room trials, everybody leaves the room. Record interruptions, doors opening, pets or other moving people.

Before collecting volunteers, verify genuine CSI packets from the configured ESP32 MAC, channel, 20 MHz profile and intended receive stream. Inspect the measured packet rate and gaps over a short stationary pilot. “ESP32 powered on” alone is not proof of valid CSI reception.

## 2. Record labels and provenance

Use anonymous subject IDs (`P01`, `P02`) rather than names. Explain what is being recorded, obtain the participant's agreement and follow the institution's requirements for volunteer studies. Keep any consent/contact records separate from CSI files.

| Field | Example / purpose |
|---|---|
| Subject | `P01`; actual performer, never a predicted identity |
| Session | Automatically derived, e.g. `20261002_roomA_layout01`, from UTC date + environment; not a form field |
| Environment/layout | `roomA_layout01`; physical arrangement |
| Activity | One of the five fixed class labels |
| Trial ID | Unique ID assigned to each attempt |
| Group ID | Later derive from subject + session + layout for split planning; not a form field |
| Origin | Live hardware, real recording replay, or synthetic demonstration |
| Hardware configuration | Board, receiver, channel, bandwidth, MAC, firmware/version |
| Notes | Direction, interruption, protocol deviation or review decision |

Retain a raw recording, actual phase times, configuration and quality report for each trial. Do not use a synthetic test subject ID in volunteer counts. Empty-room trials use a clearly designated empty-room subject field (for example `EMPTY`) and retain the actual session/layout grouping.

The four editable recording fields are **subject**, **environment/layout**, **activity** and **note**. There is no editable session field in this version. Two visits to the same environment on the same UTC date will receive the same generated session ID. Put a run identifier such as `run=PM01` in the note and preserve a collection log; before session-based evaluation next semester, define the intended grouping explicitly rather than assuming generated dates identify every independent visit.

## 3. Follow the guided trial

Default sequence: **3 s countdown -> 2 s stillness -> 5 s activity -> 2 s stillness**. Settings are configurable; keep them fixed within a comparison and record their values. Countdown is preparation time. The activity label refers to the designated activity interval, not automatically every second of surrounding stillness.

The pipeline processes the **full 9 s recorded sequence**, resampled to 100 Hz between its available packet timestamps (approximately 900 samples when reception is complete). It does not automatically crop to the central 5 s. Phase boundaries are stored in `metadata.json`; use these when interpreting a figure or designing future continuous-recognition windows. Late/missing capture must not be accepted just because its remaining samples can be resampled.

| Label | Consistent instruction |
|---|---|
| `walking` | Walk the marked path during the activity interval; record direction. |
| `sitting_down` | Start standing beside the chair; sit once on the cue and remain seated. Do not add standing up inside that activity interval. |
| `picking_up` | Start standing; bend, pick up the designated object and return upright during the interval. |
| `falling` | Only a pre-agreed, controlled staged action on a suitable padded mat/mattress with supervision. Record its direction and that it was staged. |
| `empty` | No person inside the room for the whole recorded interval; use the same duration and configuration. |

Do not ask older adults, vulnerable participants, or anyone uncomfortable with the action to stage falls. Do not induce an accidental fall. Skip the activity if a controlled staging arrangement is unavailable. A safely collected staged fall is not evidence of how the system behaves on an unexpected real fall.

People must reset to their starting positions **between** trials, outside retained intervals. Leave enough repeat-mode preparation time for this; a rapid automatic repeat should never rush the participant.

## 4. Review each trial

Check the decoded shape and receive stream, timestamps, valid packet count, measured rate, gap duration, amplitude traces and processing outcome. Compare raw and filtered plots. If a short motion disappears after filtering, investigate the settings before accepting the pipeline. A colourful spectrogram by itself is not a quality check.

- **Keep:** correct activity and labels, complete action, acceptable recording quality.
- **Relabel:** the recorded action is known and the entered label was wrong. Correct metadata before export; do not infer the “true” label from the spectrogram appearance.
- **Discard:** incomplete action, major interruption, wrong device/channel, unusable gaps, or processing failure. Retain an audit reason where supported; discarded trials do not belong in the accepted training export.

Discarding is a review decision, not raw-file deletion. `raw.npz` preserves complex samples; `packets.csv` lists packet metadata; `nexmon_payloads.jsonl` preserves the original UDP bytes where available. `metadata.json` is the canonical reviewed label/status record. Use its current labels and the regenerated export after a relabel; an original processing snapshot is not an independent ground-truth annotation.

Sequence gaps are a diagnostic, not necessarily an exact packet-loss measurement. Wi-Fi sequence numbering, retries and unrelated frames can affect them. Report the rate and gap definition used rather than treating every missing sequence number as a missed activity sample. Do not interpolate through long outages to make an unusable trial look complete.

## 5. Pilot then full collection

For the pilot, collect several valid repetitions per class from a few consenting volunteers where practical. Review individual examples and the rejection reasons; do not assert that five classes are visually separable until real observations support it. Pilot numbers are a feasibility check, not enough to substantiate an accuracy claim.

The later target is approximately 8–10 volunteers, 10 or more retained repetitions per activity and at least two room layouts, subject to approved scope and safe collection. Empty-room is a room/session condition, not an activity each volunteer must perform. Balance its recordings across sessions/layouts without counting the same empty recording repeatedly as different subjects. Vary and record activity order to reduce time/order bias.

## 6. Prevent leakage during future evaluation

1. Keep all windows, images, reprocessed variants and augmented copies of a trial in the same split. Never split overlapping windows from a continuous recording across training and testing.
2. For leave-one-subject-out evaluation, hold out all trials from the test person. Choose validation participants from the remaining people. Model choices must not use the held-out person's results.
3. Allocate empty-room recordings at the session/group level; never duplicate one empty-room file into both sides of a fold. Document this policy because empty-room has no performer identity.
4. Fit dataset-level scalers, feature selection and any **global PCA** only on the training portion of each fold. Apply the saved transformation to validation/test data.
5. The current **per-trial PCA** is different: it is fitted independently within each input trial and uses no labels. Do not concatenate trials first or reuse a test-derived common PCA basis. Keep its settings fixed using training/validation experiments. Plan how the same transformation will operate on live windows.
6. Reserve separate complete sessions/layouts for tests of those forms of generalisation. Participant independence alone does not guarantee room independence.

Freeze the collection protocol, processed-data version and split manifest before reporting final metrics. Archive original recordings so every exported image can be traced back to its trial.
