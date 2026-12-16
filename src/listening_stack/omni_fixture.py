"""Six deterministic ten-second sections. Mono PCM16 WAV at the worker rate."""

import hashlib
import io
import sys
import wave
from array import array
from math import exp, log, sin, tau
from random import Random

RATE = 16000
SEED = 20261216


def render():
    rng = Random(SEED)
    pink = [0.0] * 14
    pcm = array("h")
    for section in range(6):
        for i in range(10 * RATE):
            t = i / RATE
            if section == 0:
                x = sin(tau * 440 * t)
            elif section == 1:
                # Voss-McCartney, with an independent white component.
                row = ((i + 1) & -(i + 1)).bit_length() - 1
                if row < len(pink):
                    pink[row] = rng.uniform(-1, 1)
                x = (sum(pink) + rng.uniform(-1, 1)) / 9
            elif section == 2:
                x = (
                    sum(sin(tau * f * t) for f in (261.625565, 329.627557, 391.995436))
                    / 3
                )
            elif section == 3:
                u = t % 0.5
                x = sin(tau * 1500 * u) * exp(-160 * u)
            elif section == 4:
                u = t % 1
                x = sin(tau * (300 * u + 900 * u * u) + 4 * sin(tau * 8 * u)) * sin(
                    tau * u / 2
                )
            else:
                k = log(7000 / 40) / 10
                x = sin(tau * 40 * (exp(k * t) - 1) / k)
            pcm.append(round(16000 * x))
    # Independent reference for ffmpeg's normalized float32 view.
    view = array("f", (v / 32768 for v in pcm))
    if sys.byteorder != "little":
        pcm.byteswap()
        view.byteswap()
    out = io.BytesIO()
    with wave.open(out, "wb") as stream:
        stream.setparams((1, 2, RATE, len(pcm), "NONE", "not compressed"))
        stream.writeframes(pcm.tobytes())
    return out.getvalue(), hashlib.sha256(view).hexdigest()
