"""Offline, per-trial amplitude preprocessing and reproducible image export.

The receiver has one antenna. No CSI ratio or phase sanitization is claimed.
PCA is a deterministic, unsupervised PER-TRIAL feature transform (unwhitened);
its loading matrix is saved. Future model evaluation must group whole trials
by subject/session and must repeat this same transform on inference windows.
"""
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Optional

import numpy as np
from PIL import Image
from scipy import signal

from .decoder import ACTIVE_SUBCARRIERS, active_csi


DEFAULTS = {
    "sample_rate_hz": 100.0,
    "hampel_window": 11,
    "hampel_sigma": 3.0,
    "bandpass_hz": [0.3, 30.0],
    "filter_order": 4,
    "pca_components": 3,
    "max_gap_s": 0.25,
    "min_duration_s": 3.0,
    "max_estimated_shortfall_fraction": 0.20,
    "stft_window_s": 1.28,
    "stft_hop_s": 0.05,
    "db_floor": -60.0,
    "db_ceiling": 0.0,
    # "per_packet" divides every packet by its mean active-tone amplitude. This
    # removes receiver gain (AGC) steps shared by all tones; "none" keeps them.
    "gain_normalization": "none",
    # Colour map for the RGB spectrogram image: "jet" (as in Wi-Sense) or "gray".
    "image_colormap": "jet",
}

GAIN_MODES = ("none", "per_packet")
COLORMAPS = ("jet", "gray")


def jet_colormap(scaled: np.ndarray) -> np.ndarray:
    """Map uint8 intensities to MATLAB-style jet RGB (dark blue -> red)."""
    x = np.asarray(scaled, dtype=np.float64) / 255.0
    channels = [np.clip(1.5 - np.abs(4 * x - centre), 0, 1) for centre in (3, 2, 1)]
    return np.rint(np.stack(channels, axis=-1) * 255).astype(np.uint8)


def _resize(array: np.ndarray, size=(224, 224), method="bilinear") -> np.ndarray:
    resampling = getattr(Image, "Resampling", Image)
    mode = resampling.BICUBIC if method == "bicubic" else resampling.BILINEAR
    return np.asarray(Image.fromarray(array).resize(size, mode))


class ProcessingError(ValueError):
    """A recording cannot safely produce a continuous trial sample."""


@dataclass
class ProcessingResult:
    arrays: dict
    quality: dict
    image: np.ndarray
    paths: dict


def hampel_filter(values: np.ndarray, window: int = 11, sigma: float = 3.0):
    """Replace local outliers using exact window median and 1.4826 * MAD.

    All 52 columns are independent. Edge replication avoids wrapping the trial.
    Returns filtered values and a boolean replacement mask of matching shape.
    """
    x = np.asarray(values, dtype=np.float64)
    if x.ndim != 2 or window < 3 or window % 2 == 0 or sigma <= 0:
        raise ValueError("Hampel requires a 2-D signal, odd window >=3, and positive sigma")
    pad = window // 2
    padded = np.pad(x, ((pad, pad), (0, 0)), mode="edge")
    windows = np.stack([padded[offset:offset + len(x)] for offset in range(window)], axis=2)
    median = np.median(windows, axis=2)
    mad = np.median(np.abs(windows - median[:, :, None]), axis=2)
    threshold = sigma * 1.4826 * mad
    # Tiny numerical tolerance handles constant regions without hiding spikes.
    threshold = np.maximum(threshold, np.maximum(np.abs(median), 1.0) * 1e-10)
    mask = np.abs(x - median) > threshold
    return np.where(mask, median, x), mask


def principal_components(values: np.ndarray, count: int = 3):
    """Per-trial PCA; retain physical relative variation by avoiding whitening."""
    values = np.asarray(values, dtype=np.float64)
    if not 1 <= count <= min(values.shape):
        raise ValueError("Invalid PCA component count")
    mean = values.mean(axis=0)
    centered = values - mean
    _, singular_values, loadings = np.linalg.svd(centered, full_matrices=False)
    loadings = loadings[:count].copy()
    # Resolve SVD sign ambiguity for reproducible saved signals and plots.
    for row in loadings:
        if row[np.argmax(np.abs(row))] < 0:
            row *= -1
    scores = centered @ loadings.T
    variances = singular_values ** 2
    total = float(variances.sum())
    explained = variances[:count] / total if total > 1e-24 else np.zeros(count)
    return scores, loadings, mean, explained


def _configuration(config):
    cfg = dict(DEFAULTS)
    if config:
        cfg.update(config)
    fs = float(cfg["sample_rate_hz"])
    low, high = [float(v) for v in cfg["bandpass_hz"]]
    if not np.isfinite(fs) or not 0 < low < high < fs / 2:
        raise ProcessingError("Band-pass cutoffs must satisfy 0 < low < high < sample_rate/2")
    if not 2 <= int(cfg["filter_order"]) <= 10:
        raise ProcessingError("Filter order must be between 2 and 10")
    if int(cfg["hampel_window"]) < 3 or int(cfg["hampel_window"]) % 2 == 0:
        raise ProcessingError("Hampel window must be an odd integer >=3")
    if not 1 <= int(cfg["pca_components"]) <= 52:
        raise ProcessingError("PCA components must be between 1 and 52")
    if float(cfg["max_gap_s"]) < 1 / fs or float(cfg["min_duration_s"]) <= 0:
        raise ProcessingError("Invalid maximum gap or minimum duration")
    if not float(cfg["db_floor"]) < float(cfg["db_ceiling"]):
        raise ProcessingError("Spectrogram dB floor must be below ceiling")
    if cfg["gain_normalization"] not in GAIN_MODES:
        raise ProcessingError("gain_normalization must be one of: " + ", ".join(GAIN_MODES))
    if cfg["image_colormap"] not in COLORMAPS:
        raise ProcessingError("image_colormap must be one of: " + ", ".join(COLORMAPS))
    window = int(round(float(cfg["stft_window_s"]) * fs))
    hop = int(round(float(cfg["stft_hop_s"]) * fs))
    if not 8 <= window or not 1 <= hop <= window:
        raise ProcessingError("STFT needs a window >=8 samples and a hop between 1 and window")
    return cfg


def process_trial(timestamps, csi, output_dir: Optional[Path] = None,
                  config: Optional[dict] = None, metadata: Optional[dict] = None) -> ProcessingResult:
    """Prepare one trial; do not fabricate samples across long capture outages.

    Timestamps may be Unix seconds or relative seconds. Input is N x 64 raw
    complex CSI in firmware FFT order. Returned time starts at zero. Duplicate
    timestamps retain their first packet; nonfinite rows are counted/removed.
    Gaps longer than ``max_gap_s`` reject the trial (caller preserves raw data).
    The app may display a low-quality processed trial but should not keep it.
    """
    cfg = _configuration(config)
    metadata = dict(metadata or {})
    times = np.asarray(timestamps, dtype=np.float64)
    values = np.asarray(csi)
    if times.ndim != 1 or values.ndim != 2 or values.shape != (len(times), 64):
        raise ProcessingError("Expected N timestamps and an N x 64 complex CSI matrix")
    if not np.iscomplexobj(values):
        raise ProcessingError("Input must preserve complex CSI; amplitude-only arrays are not raw capture")
    packet_count = len(times)
    if packet_count < 2:
        raise ProcessingError("Too few CSI packets; check the transmitter and Nexmon capture")
    finite = np.isfinite(times) & np.isfinite(values).all(axis=1)
    invalid_rows = int((~finite).sum())
    times, values = times[finite], values[finite]
    order = np.argsort(times, kind="stable")
    reordered = int(np.count_nonzero(order != np.arange(len(order))))
    times, values = times[order], values[order]
    times, first = np.unique(times, return_index=True)
    duplicate_timestamps = len(values) - len(first)
    values = values[first]
    if len(times) < 2:
        raise ProcessingError("Fewer than two unique valid packet timestamps")
    relative = times - times[0]
    duration = float(relative[-1])
    if duration < float(cfg["min_duration_s"]):
        raise ProcessingError("Recording is only {:.2f}s; at least {:.2f}s is needed".format(duration, cfg["min_duration_s"]))
    differences = np.diff(relative)
    max_gap = float(differences.max())
    if max_gap > float(cfg["max_gap_s"]) + 1e-7:
        raise ProcessingError("Capture gap of {:.3f}s exceeds {:.3f}s. Raw data is retained; repeat this trial rather than interpolate an outage.".format(max_gap, cfg["max_gap_s"]))
    fs = float(cfg["sample_rate_hz"])
    uniform_time = np.arange(int(np.floor(duration * fs + 1e-4)) + 1, dtype=np.float64) / fs
    raw_active = active_csi(values)
    raw_amplitude = np.abs(raw_active).astype(np.float64)
    working_amplitude = raw_amplitude
    if cfg["gain_normalization"] == "per_packet":
        # Receiver gain changes scale all tones of a packet together; dividing by
        # the packet mean removes them. All-zero packets stay zero (caught below).
        packet_mean = raw_amplitude.mean(axis=1, keepdims=True)
        working_amplitude = np.divide(raw_amplitude, packet_mean,
                                      out=np.zeros_like(raw_amplitude), where=packet_mean > 1e-12)
    uniform_amplitude = np.column_stack([np.interp(uniform_time, relative, col) for col in working_amplitude.T])
    cleaned, outliers = hampel_filter(uniform_amplitude, int(cfg["hampel_window"]), float(cfg["hampel_sigma"]))
    baseline = np.median(cleaned, axis=0)
    weak = baseline <= max(float(np.max(baseline)) * 1e-6, 1e-9)
    if np.count_nonzero(weak) > 13:
        raise ProcessingError("Too many active subcarriers are zero/invalid; verify OFDM 6 Mbps transmission and CSI format")
    # Fractional amplitude changes, not unit-variance scaling: quiet trials stay quiet.
    normalized = cleaned / np.maximum(baseline, 1e-9)[None, :] - 1.0
    normalized[:, weak] = 0.0
    low, high = [float(v) for v in cfg["bandpass_hz"]]
    sos = signal.butter(int(cfg["filter_order"]), [low, high], btype="bandpass", fs=fs, output="sos")
    try:
        filtered = signal.sosfiltfilt(sos, normalized, axis=0)
    except ValueError as exc:
        raise ProcessingError("Trial is too short for the selected filter: {}".format(exc)) from exc
    scores, loadings, pca_mean, explained = principal_components(filtered, int(cfg["pca_components"]))
    window = int(round(float(cfg["stft_window_s"]) * fs))
    hop = int(round(float(cfg["stft_hop_s"]) * fs))
    if len(scores) < window:
        raise ProcessingError("Trial is shorter than the configured Gaussian STFT window")
    frequencies, centers, coefficients = signal.stft(
        scores.T, fs=fs, window=("gaussian", window / 6.0), nperseg=window,
        noverlap=window - hop, nfft=max(256, window), boundary=None, padded=False,
    )
    # Unwhitened PC power already carries variance weighting; multiplying again
    # by explained variance would double-weight dominant components.
    power = (np.abs(coefficients) ** 2).sum(axis=0) / filtered.shape[1]
    frequency_mask = frequencies <= high + 1e-9
    frequencies, power = frequencies[frequency_mask], power[frequency_mask]
    floor, ceiling = float(cfg["db_floor"]), float(cfg["db_ceiling"])
    db = np.clip(10 * np.log10(np.maximum(power, 10 ** (floor / 10))), floor, ceiling)
    scaled = np.rint(255 * (db - floor) / (ceiling - floor)).astype(np.uint8)
    # Frequency increases upward, time left-to-right; no labels embedded in ML image.
    image = _resize(np.flipud(scaled))
    # Wi-Sense style 224x224x3 colour image: colour-map first, then bicubic resize.
    native = np.flipud(scaled)
    coloured = jet_colormap(native) if cfg["image_colormap"] == "jet" else np.repeat(native[:, :, None], 3, axis=2)
    image_rgb = _resize(coloured, method="bicubic")
    expected_from_span = int(round(duration * fs)) + 1
    expected_duration = metadata.get("expected_duration_s")
    expected_packets = expected_from_span
    if expected_duration is not None:
        expected_packets = max(expected_packets, int(round(float(expected_duration) * fs)))
    shortfall = max(0, expected_packets - len(times)) / max(expected_packets, 1)
    observed_rate = (len(times) - 1) / duration
    warnings = []
    if invalid_rows:
        warnings.append("{} nonfinite packet rows were removed".format(invalid_rows))
    if duplicate_timestamps:
        warnings.append("{} duplicate timestamps were removed".format(duplicate_timestamps))
    if reordered:
        warnings.append("Packet timestamps were reordered before processing")
    if duration < 10:
        warnings.append("Short window: estimates near 0.3 Hz and filter boundaries are less reliable; compare longer pilot trials before choosing final timings")
    if np.any(weak):
        warnings.append("{} weak subcarriers were zeroed after normalization".format(int(weak.sum())))
    if outliers.mean() > .1:
        warnings.append("More than 10% of amplitude values were replaced; inspect the raw signal")
    if observed_rate > fs * 1.2:
        warnings.append("Observed rate exceeds the configured transmitter rate; verify sender/filter settings before keeping")
    if shortfall > float(cfg["max_estimated_shortfall_fraction"]):
        warnings.append("Estimated packet shortfall exceeds the quality threshold; repeat the trial")
    quality_ok = (shortfall <= float(cfg["max_estimated_shortfall_fraction"])
                  and invalid_rows / max(packet_count, 1) <= .05
                  and observed_rate <= fs * 1.2)
    quality = {
        "ok": bool(quality_ok), "packet_count": int(packet_count),
        "valid_unique_packets": int(len(times)), "invalid_rows": invalid_rows,
        "duplicate_timestamps": int(duplicate_timestamps),
        "duration_s": duration, "observed_rate_hz": float(observed_rate),
        "target_rate_hz": fs, "max_gap_s": max_gap,
        "expected_packets_estimate": expected_packets,
        "estimated_shortfall_fraction": float(shortfall),
        "packet_loss_note": "Rate-based shortfall estimate, not measured RF packet loss; no TX application counter is present in Nexmon CSI packets.",
        "resampled_count": int(len(uniform_time)), "active_subcarriers": 52,
        "active_tone_note": "Legacy 20 MHz OFDM -26..-1 and +1..26, including four pilots",
        "hampel_replaced_values": int(outliers.sum()),
        "hampel_replaced_fraction": float(outliers.mean()),
        "pca_explained_variance_ratio": explained.tolist(),
        "pca_retained_variance": float(explained.sum()),
        "pca_mode": "per_trial_unsupervised_unwhitened",
        "spectrogram_db_reference": "Sum of top-PC STFT powers divided by 52; 0 dB = 1 squared fractional-amplitude unit",
        "spectrogram_db_limits": [floor, ceiling],
        "spectrogram_note": "One-sided amplitude-modulation power; not signed Doppler velocity or a prediction",
        "filter_mode": "offline_zero_phase_sosfiltfilt_not_streaming",
        "gain_normalization": cfg["gain_normalization"],
        "image_colormap": cfg["image_colormap"],
        "synthetic": bool(metadata.get("synthetic", False)), "warnings": warnings,
    }
    arrays = {
        "time_s": uniform_time, "raw_time_s": relative,
        "raw_amplitude": raw_amplitude.astype(np.float32),
        "raw_phase_rad": np.angle(raw_active).astype(np.float32),
        "resampled_amplitude": uniform_amplitude.astype(np.float32),
        "cleaned_amplitude": cleaned.astype(np.float32),
        "normalized_amplitude": normalized.astype(np.float32),
        "amplitude_baseline": baseline.astype(np.float32),
        "filtered_amplitude": filtered.astype(np.float32),
        "pca_scores": scores.astype(np.float32),
        "pca_loadings": loadings.astype(np.float32),
        "pca_mean": pca_mean.astype(np.float32),
        "pca_explained_variance_ratio": explained.astype(np.float32),
        "spectrogram_power": power.astype(np.float32),
        "spectrogram_db": db.astype(np.float32),
        "spectrogram_frequency_hz": frequencies.astype(np.float32),
        "spectrogram_time_s": centers.astype(np.float32),
        "subcarrier_indices": ACTIVE_SUBCARRIERS.copy(),
        "image": image,
        "image_rgb": image_rgb,
    }
    result = ProcessingResult(arrays, quality, image, {})
    if output_dir is not None:
        _save_result(result, Path(output_dir), cfg, metadata)
    return result


def _save_result(result, folder, config, metadata):
    folder.mkdir(parents=True, exist_ok=True)
    arrays = result.arrays
    processed = folder / "processed.npz"
    np.savez_compressed(processed, **arrays,
                        config_json=np.array(json.dumps(config, sort_keys=True)),
                        quality_json=np.array(json.dumps(result.quality, sort_keys=True)),
                        metadata_json=np.array(json.dumps(metadata, sort_keys=True)))
    image_path = folder / "spectrogram.png"
    # The viewable PNG is the 224x224x3 colour image; processed.npz keeps both
    # the grayscale intensity image and this RGB image for model training.
    Image.fromarray(arrays["image_rgb"]).save(image_path)
    quality_path = folder / "quality.json"
    quality_path.write_text(json.dumps(result.quality, indent=2), encoding="utf-8")
    result.paths.update(processed=str(processed), spectrogram=str(image_path), quality=str(quality_path))
    # Matplotlib is imported only for exports, so numeric unit tests stay light.
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    figure = Figure(figsize=(11, 7), constrained_layout=True)
    FigureCanvasAgg(figure)
    axes = figure.subplots(3, 1)
    indexes = [8, 25, 42]
    for idx in indexes:
        axes[0].plot(arrays["raw_time_s"], arrays["raw_amplitude"][:, idx], lw=.7,
                     label="Tone {}".format(ACTIVE_SUBCARRIERS[idx]))
        axes[1].plot(arrays["time_s"], arrays["filtered_amplitude"][:, idx], lw=.7)
    axes[0].set(ylabel="Raw amplitude", title="Raw CSI amplitude (three example active tones)")
    axes[0].legend(ncol=3, fontsize=8)
    axes[1].set(ylabel="Fractional amplitude", title="Hampel-cleaned, normalized and band-pass filtered")
    for idx in range(arrays["pca_scores"].shape[1]):
        axes[2].plot(arrays["time_s"], arrays["pca_scores"][:, idx], lw=.8, label="PC{}".format(idx + 1))
    axes[2].set(xlabel="Time from first received packet (s)", ylabel="PCA score", title="Unwhitened per-trial principal components")
    axes[2].legend(ncol=3, fontsize=8)
    for axis in axes:
        axis.grid(alpha=.2)
    prefix = "SOFTWARE DEMO - SYNTHETIC, NOT MEASURED HUMAN DATA" if result.quality["synthetic"] else "Recorded CSI - activity labels are operator supplied"
    figure.suptitle(prefix, fontsize=11, fontweight="bold")
    signal_path = folder / "signals.png"
    figure.savefig(str(signal_path), dpi=130)
    figure.clear()
    plot = Figure(figsize=(10, 4.8), constrained_layout=True)
    FigureCanvasAgg(plot)
    ax = plot.subplots()
    mesh = ax.pcolormesh(arrays["spectrogram_time_s"], arrays["spectrogram_frequency_hz"],
                         arrays["spectrogram_db"], shading="gouraud",
                         cmap="jet" if config.get("image_colormap", "jet") == "jet" else "gray",
                         vmin=float(config["db_floor"]), vmax=float(config["db_ceiling"]))
    activity = str(metadata.get("activity", "")).replace("_", " ").title()
    ax.set(xlabel="Time (s)", ylabel="Frequency (Hz)",
           title=(activity + " - " if activity else "") + prefix)
    plot.colorbar(mesh, ax=ax, label="Power (dB, fixed reference)")
    plot_path = folder / "spectrogram_plot.png"
    plot.savefig(str(plot_path), dpi=130)
    plot.clear()
    result.paths.update(signals=str(signal_path), spectrogram_plot=str(plot_path))
