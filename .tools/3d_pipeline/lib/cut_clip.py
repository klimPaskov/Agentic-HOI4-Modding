"""Cut a made clip to the window where it moves (`tripo/cut_clip.py`). No Blender.

A text-to-motion clip runs for the length of the request, and a strike is only a second of it: the donor's demon strike stood in its ready
pose for 1.0 s, struck in 1.0 s and stood again for 2.9 s (run n, 2026-11-29), so the clip read as a pose with a twitch. The route's tail trim
(`lib/tripo_trim.py`) did nothing for it, because the wings and the tail keep a small motion of about 12 degrees a frame summed over the
joints, above its floor of 5% of the peak. Here the floor is the larger of that and `BASELINE_FACTOR` times the clip's median motion, so
the breathing of a ready pose counts as still.

The clip keeps `LEAD_SECONDS` before its first moving frame and `SETTLE_SECONDS` after its last, the window is cut out of every channel of
the clip, and each channel is resampled over it with the same number of keys (the keys then lie closer, the motion keeps its speed).
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Optional, Tuple

import numpy as np

from . import tripo_trim as T
from .tripo_arm_seat import get, put, read_glb, write_glb

BASELINE_FACTOR = 2.0
LEAD_SECONDS = 0.3
SETTLE_SECONDS = 0.5
MIN_KEEP_SECONDS = 1.0


def moving_window(motion: np.ndarray, fps: float = T.FPS) -> Optional[Tuple[float, float]]:
    """(start, end) seconds of the clip's motion with the lead and the settle added, None when the clip moves throughout."""

    motion = np.asarray(motion, float)
    if len(motion) < 4:
        return None
    smoothed = T.smooth(motion)
    peak = float(np.percentile(smoothed, T.PEAK_PERCENTILE))
    floor = max(T.FLOOR_SHARE * peak, BASELINE_FACTOR * float(np.median(smoothed)))
    moving = np.nonzero(smoothed > floor)[0]
    if peak <= 1e-6 or not len(moving):
        return None
    start = max(0.0, (int(moving[0]) - 0.0) / fps - LEAD_SECONDS)
    end = min(len(motion) / fps, (int(moving[-1]) + 1) / fps + SETTLE_SECONDS)
    return start, max(end, start + MIN_KEEP_SECONDS)


def _resample(times: np.ndarray, values: np.ndarray, rotation: bool, start: float, end: float) -> Tuple[np.ndarray, np.ndarray]:
    new_times = np.linspace(0.0, end - start, len(times))
    source = start + new_times
    out = np.stack([np.interp(source, times, values[:, k]) for k in range(values.shape[1])], axis=1)
    if rotation:
        # keep neighbours in one hemisphere before blending, then normalise
        aligned = values.copy()
        for i in range(1, len(aligned)):
            if float(np.dot(aligned[i], aligned[i - 1])) < 0:
                aligned[i] = -aligned[i]
        out = np.stack([np.interp(source, times, aligned[:, k]) for k in range(aligned.shape[1])], axis=1)
        out = out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-12)
    return new_times, out


def cut(source: Path, out: Path, clip: str, start: Optional[float] = None, end: Optional[float] = None) -> Dict[str, object]:
    """Write `out` with the clip named `clip` (exact name or first words) cut to [start, end] seconds, from its motion when they are not given."""

    doc, blob = read_glb(Path(source))
    animation = next((a for a in doc.get("animations", []) if a.get("name", "") == clip), None)
    animation = animation or next((a for a in doc.get("animations", []) if a.get("name", "").startswith(clip)), None)
    if animation is None:
        raise ValueError(f"no clip named or starting {clip!r}")
    cc = T._clip_check()
    full_doc, full_blob = cc.load_glb(Path(source))
    duration = max(float(get(doc, blob, s["input"]).max()) for s in animation["samplers"])
    if start is None or end is None:
        window = moving_window(T.clip_motion(full_doc, full_blob, next(a for a in full_doc["animations"] if a.get("name") == animation["name"])))
        if window is None:
            return {"clip": animation["name"], "cut": False, "duration": round(duration, 2)}
        start = window[0] if start is None else start
        end = window[1] if end is None else end
    end = min(end, duration)
    originals = []
    for channel in animation["channels"]:
        sampler = animation["samplers"][channel["sampler"]]
        originals.append((sampler, get(doc, blob, sampler["input"]).astype(float).ravel(), get(doc, blob, sampler["output"]).astype(float),
                          channel["target"]["path"] == "rotation"))
    for sampler, times, values, rotation in originals:
        new_times, new_values = _resample(times, values, rotation, start, end)
        put(doc, blob, sampler["input"], new_times.astype(np.float32))
        put(doc, blob, sampler["output"], new_values.astype(np.float32))
    write_glb(Path(out), doc, blob)
    return {"clip": animation["name"], "cut": True, "start": round(start, 2), "end": round(end, 2), "from_seconds": round(duration, 2),
            "to_seconds": round(end - start, 2)}
