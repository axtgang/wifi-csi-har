# Real hardware motion pilot

8522 data frames; no simulated samples. Phase gate results are recorded in inspection.json. Compliance note: Participant followed the prompts and reported a possible small delay between reading a prompt and acting.. Two seconds at each phase edge are excluded from the RMS comparison.

Walking/baseline RMS: 1.073x. Walking/recovery RMS: 1.117x. This is modest separation in one run, not reliable activity detection or classification accuracy. No thresholds were relaxed. This report is outside the reviewed activity dataset.

The archive preserves the original PCAP and cue times; raw_pilot.npz preserves complex CSI. Each phase folder contains processed arrays, quality checks and a fixed-scale spectrogram.
