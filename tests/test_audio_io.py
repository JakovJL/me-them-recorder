from __future__ import annotations

import numpy as np
import soundfile as sf

from audio.capture import CapturedStream, Chunk
from audio.devices import DeviceInfo
from audio.io import save_stream_wav


def test_save_stream_restores_timeline_silence(tmp_path):
    device = DeviceInfo(
        index=1, name="mock", hostapi="mock", max_input_channels=1,
        max_output_channels=0, default_sample_rate=10.0,
    )
    stream = CapturedStream(
        label="them", device=device, sample_rate=10, channels=1, duration=2.0,
        chunks=[
            Chunk(0.0, 0.2, np.array([[100], [100]], dtype=np.int16), 10, 1),
            Chunk(1.0, 1.2, np.array([[200], [200]], dtype=np.int16), 10, 1),
        ],
    )
    path = save_stream_wav(stream, tmp_path / "timeline.wav")
    data, sample_rate = sf.read(str(path), dtype="int16", always_2d=True)

    assert sample_rate == 10
    assert len(data) == 20
    assert data[:2, 0].tolist() == [100, 100]
    assert np.all(data[2:10, 0] == 0)
    assert data[10:12, 0].tolist() == [200, 200]
    assert np.all(data[12:, 0] == 0)
