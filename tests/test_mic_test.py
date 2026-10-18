from audio.mic_test import MicTest


class FakeStream:
    def __init__(self, *a, **k):
        self.started = False
        self.closed = False

    def start(self):
        self.started = True

    def stop(self):
        pass

    def close(self):
        self.closed = True


def test_mic_test_streams_levels_and_closes(monkeypatch):
    monkeypatch.setattr("audio.mic_test.sd.InputStream", FakeStream)
    seen = []
    test = MicTest()
    test.start(None, seen.append)
    assert seen == []
    test._on_audio(type("F", (), {"__iter__": lambda s: iter([[0.5, -0.5]])})(), 0, None, None)
    assert len(seen) == 1 and 0.0 <= seen[0] <= 1.0
    test.stop()
    assert test._stream is None


def test_mic_test_start_twice_is_noop(monkeypatch):
    created = []

    class CountingStream(FakeStream):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            created.append(self)

    monkeypatch.setattr("audio.mic_test.sd.InputStream", CountingStream)
    test = MicTest()
    test.start(None, lambda v: None)
    test.start(None, lambda v: None)  # must not raise / not open a second stream
    assert len(created) == 1
    test.stop()

    test.start(None, lambda v: None)  # after stop a fresh stream may open
    assert len(created) == 2
    test.stop()
