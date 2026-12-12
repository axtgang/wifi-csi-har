"""Deterministic SOFTWARE-DEMO signals. These are not human CSI measurements.

Activity names select deliberately different mathematical waveforms solely to
exercise the UI/pipeline. They provide NO recognition or physical validation.
"""
import numpy as np
from .decoder import ACTIVE_SUBCARRIERS, Packet

ACTIVITIES = ("walking", "falling", "sitting_down", "picking_up", "empty_room")
_ALIASES = {"walk": "walking", "fall": "falling", "sit": "sitting_down",
            "sit_down": "sitting_down", "pickup": "picking_up",
            "pick_up": "picking_up", "empty": "empty_room"}


def _signal(elapsed: np.ndarray, activity: str, seed: int) -> np.ndarray:
    activity = _ALIASES.get(activity, activity)
    if activity not in ACTIVITIES:
        raise ValueError("Unknown demo activity: {}".format(activity))
    t = np.asarray(elapsed, dtype=float).reshape(-1)
    k = np.arange(52, dtype=float)
    # Simple deterministic high-frequency background variation, not RF noise.
    noise = 0.003 * np.sin(2 * np.pi * t[:, None] * (17.1 + k[None, :] * .081) + seed)
    a = .75 + .25 * np.cos(k * .21)
    b = np.sin(k * .13)
    c = np.cos(k * .37)
    if activity == "walking":
        main = .16 * np.sin(2 * np.pi * 1.8 * t)
        other = .055 * np.sin(2 * np.pi * 3.6 * t)
    elif activity == "falling":
        pulse = np.exp(-.5 * ((t - 4.0) / .22) ** 2)
        main = .55 * pulse * np.sin(2 * np.pi * 9 * t)
        other = .13 * np.exp(-.5 * ((t - 4.2) / .55) ** 2)
    elif activity == "sitting_down":
        main = .22 * np.exp(-.5 * ((t - 4.0) / .65) ** 2)
        other = .055 * np.exp(-.5 * ((t - 4.0) / .7) ** 2) * np.sin(2 * np.pi * 2.4 * t)
    elif activity == "picking_up":
        main = .18 * (np.exp(-.5 * ((t - 3.5) / .48) ** 2) - np.exp(-.5 * ((t - 5) / .5) ** 2))
        other = .08 * np.sin(2 * np.pi * 1.1 * t) * np.exp(-.5 * ((t - 4.2) / 1.1) ** 2)
    else:
        main = .001 * np.sin(2 * np.pi * .8 * t)
        other = np.zeros_like(t)
    # Stable nonzero channel baseline, plus amplitude modulation.
    baseline = 850 + 100 * np.sin(k * .11 + seed * .1)
    amplitude = baseline[None, :] * (1 + main[:, None] * a + other[:, None] * b + noise + .001 * c)
    phase = .15 * k[None, :] + .03 * np.sin(t[:, None] * .3 + k[None, :])
    shifted = np.zeros((len(t), 64), dtype=np.complex64)
    shifted[:, ACTIVE_SUBCARRIERS + 32] = amplitude * np.exp(1j * phase)
    return np.fft.ifftshift(shifted, axes=1).astype(np.complex64)


def generate_trial(activity: str = "walking", duration_s: float = 12,
                   rate_hz: float = 100, seed: int = 0):
    """Return relative seconds and synthetic complex CSI in firmware FFT order."""
    if duration_s <= 0 or rate_hz <= 0:
        raise ValueError("Demo duration and sample rate must be positive")
    times = np.arange(int(round(duration_s * rate_hz)), dtype=np.float64) / rate_hz
    return times, _signal(times, activity, seed)


def synthetic_packet(timestamp: float, activity: str = "walking",
                     elapsed_s: float = 0, seed: int = 0) -> Packet:
    return Packet(float(timestamp), _signal(np.array([elapsed_s]), activity, seed)[0],
                  "02:00:00:00:00:01", int(round(elapsed_s * 100)) % 65536, -48,
                  {"synthetic": True, "origin": "software_demo_not_human_recording",
                   "channel": 6, "bandwidth_mhz": 20, "chip_id": 101,
                   "csi_order": "unshifted_fft"})
