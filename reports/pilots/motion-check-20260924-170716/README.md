# Real hardware motion pilot

9329 data frames; no simulated samples. Phase gate results are recorded in inspection.json. Compliance note: Repeat prompted after first completed trial; exact movement timing in this repeat has not been independently confirmed.. Two seconds at each phase edge are excluded from the RMS comparison.

Walking/baseline RMS: 1.375x. Walking/recovery RMS: 1.223x. This is modest separation in one run, not reliable activity detection or classification accuracy. No thresholds were relaxed. This report is outside the reviewed activity dataset.

The archive preserves the original PCAP and cue times; raw_pilot.npz preserves complex CSI. Each phase folder contains processed arrays, quality checks and a fixed-scale spectrogram.
