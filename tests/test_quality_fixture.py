import io
import wave

import pytest

from listening_stack.quality_fixture import render_quality, RATE


@pytest.mark.parametrize(
    "name,frames",
    [("silence", 16000), ("short", 4000), ("boundary", 480160), ("held_out", 208000)],
)
def test_labelled_clips(name, frames):
    wav, sections = render_quality(name)
    assert (wav, sections) == render_quality(name)
    with wave.open(io.BytesIO(wav)) as f:
        assert (f.getnchannels(), f.getframerate(), f.getsampwidth()) == (1, RATE, 2)
        assert f.getnframes() == frames == sections[-1]["end"]
        assert any(f.readframes(frames)) == (name != "silence")
    assert [s["start"] for s in sections] == [0] + [s["end"] for s in sections[:-1]]


def test_independent_reference():
    assert render_quality("held_out")[1][0]["kind"] == "chord"
    assert render_quality("held_out")[1][1]["pulses_per_second"] == 3
    assert render_quality("boundary")[1][2]["pulses_per_second"] == 2
