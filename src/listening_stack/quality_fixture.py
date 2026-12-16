"""Labelled, synthetic research clips separate from deployment admission."""

from array import array
from io import BytesIO
from math import exp, sin, tau
from random import Random
import sys
import wave

RATE = 16000
# Each entry has a name, sample count, frequencies and optional pulse rate.
_SECTIONS = {
    "silence": [("silence", RATE, (), 0)],
    "short": [("tone", RATE // 4, (660,), 0)],
    "boundary": [
        ("tone", 5 * RATE, (330,), 0),
        ("white_noise", 5 * RATE, (), 0),
        ("clicks", 5 * RATE, (1350,), 2),
        ("chord", 5 * RATE, (220, 261.6256, 329.6276), 0),
        ("rising_sweep", 5 * RATE, (100, 1800), 0),
        ("ambiguous", 5 * RATE + 160, (390, 394), 0),
    ],
    "held_out": [
        ("chord", 3 * RATE, (293.665, 369.994, 440), 0),
        ("clicks", 4 * RATE, (990,), 3),
        ("white_noise", 3 * RATE, (), 0),
        ("tone", 3 * RATE, (880,), 0),
    ],
}


def render_quality(name):
    """Return mono PCM16 bytes and exact reference intervals in sample frames."""
    rng = Random(815339 if name == "held_out" else 415317)
    pcm = array("h")
    labels = []
    for kind, frames, hz, pulses in _SECTIONS[name]:
        start = len(pcm)
        for i in range(frames):
            t = i / RATE
            if kind == "silence":
                x = 0
            elif kind == "white_noise":
                x = rng.uniform(-1, 1)
            elif kind == "clicks":
                u = (t * pulses % 1) / pulses
                x = sin(tau * hz[0] * u) * exp(-130 * u)
            elif kind == "rising_sweep":
                x = sin(
                    tau * (hz[0] * t + (hz[1] - hz[0]) * t * t * RATE / (2 * frames))
                )
            else:
                x = sum(sin(tau * f * t) for f in hz) / len(hz)
                if kind == "ambiguous":
                    x = 0.08 * x + 0.5 * rng.uniform(-1, 1)
            pcm.append(round(15000 * x))
        labels.append(
            dict(kind=kind, start=start, end=len(pcm), hz=hz, pulses_per_second=pulses)
        )
    if sys.byteorder != "little":
        pcm.byteswap()
    out = BytesIO()
    with wave.open(out, "wb") as stream:
        stream.setparams((1, 2, RATE, len(pcm), "NONE", "not compressed"))
        stream.writeframes(pcm.tobytes())
    return out.getvalue(), labels
