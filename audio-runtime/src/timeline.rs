use std::time::Instant;

use serde::Serialize;

#[derive(Clone, Copy, Debug, PartialEq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum State {
    Idle,
    Recording,
    Paused,
    Stopped,
}

pub struct Clock {
    pub state: State,
    origin: Instant,
    origin_stamp: u64,
    paused_at: Option<f64>,
    paused_total: f64,
    stopped_at: f64,
}

impl Clock {
    pub fn new() -> Self {
        Self {
            state: State::Idle,
            origin: Instant::now(),
            origin_stamp: 0,
            paused_at: None,
            paused_total: 0.0,
            stopped_at: 0.0,
        }
    }

    pub fn now(&self) -> f64 {
        self.origin.elapsed().as_secs_f64()
    }

    /// `stamp` is the performance counter in the units of WASAPI time stamps,
    /// read at the same moment.
    pub fn start(&mut self, stamp: u64) {
        self.origin = Instant::now();
        self.origin_stamp = stamp;
        self.state = State::Recording;
    }

    pub fn elapsed_at(&self, now: f64) -> f64 {
        match self.state {
            State::Idle => 0.0,
            State::Stopped => self.stopped_at,
            State::Paused => (self.paused_at.unwrap_or(now) - self.paused_total).max(0.0),
            State::Recording => (now - self.paused_total).max(0.0),
        }
    }

    pub fn elapsed(&self) -> f64 {
        self.elapsed_at(self.now())
    }

    /// Recording time of a WASAPI time stamp.
    pub fn elapsed_at_stamp(&self, stamp: u64) -> f64 {
        self.elapsed_at((stamp as f64 - self.origin_stamp as f64) / 10_000_000.0)
    }

    pub fn pause_at(&mut self, now: f64) {
        if self.state == State::Recording {
            self.paused_at = Some(now);
            self.state = State::Paused;
        }
    }

    pub fn resume_at(&mut self, now: f64) {
        if self.state == State::Paused {
            self.paused_total += now - self.paused_at.take().unwrap_or(now);
            self.state = State::Recording;
        }
    }

    pub fn stop_at(&mut self, now: f64) {
        if self.state != State::Stopped {
            self.stopped_at = self.elapsed_at(now);
            self.state = State::Stopped;
        }
    }

    pub fn stop(&mut self) {
        self.stop_at(self.now());
    }
}

#[derive(Default)]
pub struct StreamClock {
    next_end: Option<f64>,
    last_arrival: Option<f64>,
}

impl StreamClock {
    /// A stream that goes on after another one: a reopened microphone. Its
    /// first packet is placed by its arrival, so what nobody recorded in
    /// between is a hole and does not move everything that follows.
    pub fn starting_after(end: Option<f64>) -> Self {
        Self {
            next_end: end,
            last_arrival: None,
        }
    }

    pub fn stamp(&mut self, frames: usize, rate: u32, arrival: f64) -> (f64, f64, f64, f64) {
        self.stamp_with_device_gap(frames, rate, arrival, 0.0)
    }

    pub fn stamp_with_device_gap(
        &mut self,
        frames: usize,
        rate: u32,
        arrival: f64,
        device_gap_seconds: f64,
    ) -> (f64, f64, f64, f64) {
        let duration = frames as f64 / rate as f64;
        let interval = self.last_arrival.map_or(0.0, |previous| arrival - previous);
        let slack = if self.last_arrival.is_some() {
            0.5
        } else {
            0.0
        };
        self.last_arrival = Some(arrival);
        let predicted = self.next_end.map(|end| end + device_gap_seconds + duration);
        let end = match predicted {
            Some(end) if arrival - end <= slack => end,
            _ => arrival,
        };
        let start = end - duration;
        let gap = self.next_end.map_or(0.0, |old| (start - old).max(0.0));
        self.next_end = Some(end);
        (start, end, gap, interval.max(0.0))
    }
}

/// Device positions reveal upstream loss independently of callback scheduling.
/// Collect every packet, including packets deliberately discarded during Pause.
#[derive(Clone, Default, Serialize)]
pub struct DeviceDiagnostics {
    pub packets: u64,
    pub source_frames: u64,
    pub discontinuities: u64,
    pub position_gap_frames: u64,
    pub position_regressions: u64,
    pub timestamp_errors: u64,
    pub max_timestamp_interval: f64,
    pub timestamp_span_seconds: f64,
    #[serde(skip)]
    expected_position: Option<u64>,
    #[serde(skip)]
    first_timestamp: Option<u64>,
    #[serde(skip)]
    previous_timestamp: Option<u64>,
}

impl DeviceDiagnostics {
    pub fn observe(
        &mut self,
        frames: u32,
        rate: u32,
        position: u64,
        timestamp: u64,
        discontinuity: bool,
        timestamp_error: bool,
    ) {
        if frames == 0 {
            return;
        }
        self.packets += 1;
        self.source_frames += u64::from(frames);
        self.discontinuities += u64::from(discontinuity);
        if timestamp_error {
            self.timestamp_errors += 1;
            self.expected_position = None;
            self.previous_timestamp = None;
            return;
        }
        if let Some(expected) = self.expected_position {
            if position >= expected {
                self.position_gap_frames += position - expected;
            } else {
                self.position_regressions += 1;
            }
        }
        self.expected_position = position.checked_add(u64::from(frames));
        if let Some(previous) = self.previous_timestamp {
            self.max_timestamp_interval = self
                .max_timestamp_interval
                .max(timestamp.saturating_sub(previous) as f64 / 10_000_000.0);
        }
        self.previous_timestamp = Some(timestamp);
        let first = *self.first_timestamp.get_or_insert(timestamp);
        self.timestamp_span_seconds = timestamp.saturating_sub(first) as f64 / 10_000_000.0
            + f64::from(frames) / f64::from(rate);
    }
}

/// Stateful linear conversion, retaining the interpolation boundary between packets.
pub struct Resampler {
    source_rate: u32,
    target_rate: u32,
    input_frames: u64,
    output_frames: u64,
    previous: f32,
}

impl Resampler {
    pub fn new(source_rate: u32, target_rate: u32) -> Self {
        assert!(source_rate > 0 && target_rate > 0);
        Self {
            source_rate,
            target_rate,
            input_frames: 0,
            output_frames: 0,
            previous: 0.0,
        }
    }

    pub fn process(&mut self, input: &[f32]) -> Vec<i16> {
        if input.is_empty() {
            return Vec::new();
        }
        let base = self.input_frames;
        let end = base + input.len() as u64;
        let total_output = end * self.target_rate as u64 / self.source_rate as u64;
        let mut result = Vec::with_capacity((total_output - self.output_frames) as usize);
        while self.output_frames < total_output {
            // A one-input-frame delay makes interpolation independent of packet boundaries.
            let position = (self.output_frames + 1) as f64 * self.source_rate as f64
                / self.target_rate as f64
                - 1.0;
            let low = position.floor() as i64;
            let fraction = (position - low as f64) as f32;
            let at = |index: i64| {
                if index < base as i64 {
                    self.previous
                } else {
                    input[((index as u64 - base) as usize).min(input.len() - 1)]
                }
            };
            let sample = at(low) * (1.0 - fraction) + at(low + 1) * fraction;
            result.push(
                (sample.clamp(-1.0, 1.0) * 32768.0)
                    .round()
                    .clamp(-32768.0, 32767.0) as i16,
            );
            self.output_frames += 1;
        }
        self.input_frames = end;
        self.previous = *input.last().unwrap();
        result
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pause_and_repeated_stop_freeze_compact_time() {
        let mut clock = Clock::new();
        clock.start(70_000_000);
        clock.pause_at(2.0);
        clock.pause_at(5.0);
        assert_eq!(clock.elapsed_at(20.0), 2.0);
        clock.resume_at(12.0);
        clock.resume_at(14.0);
        // Seven seconds had passed on the counter when the recording began;
        // a packet from before Resume belongs before the pause, not into it.
        assert_eq!(clock.elapsed_at_stamp(200_000_000), 3.0);
        assert!((clock.elapsed_at_stamp(189_900_000) - 1.99).abs() < 1e-9);
        assert_eq!(clock.elapsed_at_stamp(0), 0.0);
        clock.stop_at(15.0);
        clock.stop_at(100.0);
        assert_eq!(clock.elapsed_at(100.0), 5.0);
    }

    #[test]
    fn jitter_is_contiguous_but_a_real_gap_is_preserved() {
        let mut stream = StreamClock::default();
        let first = stream.stamp(480, 48000, 0.02);
        let next = stream.stamp(480, 48000, 0.08);
        assert!((first.1 - next.0).abs() < 1e-12);
        assert_eq!(next.2, 0.0);
        let gap = stream.stamp(480, 48000, 1.0);
        assert!(gap.2 > 0.9);
    }

    #[test]
    fn a_reopened_stream_is_placed_by_its_arrival() {
        let near = |a: f64, b: f64| (a - b).abs() < 1e-9;
        // The headset was pulled out; the next microphone delivers 0.35 s later.
        let mut clock = StreamClock::starting_after(Some(10.0));
        let (start, end, gap, _) = clock.stamp(480, 48_000, 10.36);
        assert!(near(start, 10.35) && near(end, 10.36) && near(gap, 0.35));
        let (start, _, gap, _) = clock.stamp(480, 48_000, 10.39);
        assert!(near(start, 10.36) && near(gap, 0.0));
        // It never reaches back into what the previous stream wrote.
        let mut clock = StreamClock::starting_after(Some(10.0));
        let (start, _, gap, _) = clock.stamp(480, 48_000, 10.002);
        assert!(near(start, 10.0) && near(gap, 0.0));
    }

    #[test]
    fn device_gap_is_preserved_immediately_without_waiting_for_arrival_resync() {
        let mut stream = StreamClock::default();
        stream.stamp(480, 48000, 0.02);
        // A 10-ms position hole belongs before this packet, even if delivery
        // is jittery; it must not shift later speech until a 0.5-s resync.
        let missing = stream.stamp_with_device_gap(480, 48000, 0.08, 0.01);
        assert!((missing.0 - 0.03).abs() < 1e-12);
        assert!((missing.1 - 0.04).abs() < 1e-12);
        assert!((missing.2 - 0.01).abs() < 1e-12);
        let next = stream.stamp(480, 48000, 0.09);
        assert!((next.0 - missing.1).abs() < 1e-12);
        assert_eq!(next.2, 0.0);
    }

    #[test]
    fn device_positions_distinguish_missing_frames_from_discontinuity_flags() {
        let mut diagnostics = DeviceDiagnostics::default();
        diagnostics.observe(480, 48000, 0, 1_000_000, true, false);
        diagnostics.observe(480, 48000, 480, 1_100_000, true, false);
        assert_eq!(diagnostics.position_gap_frames, 0);
        diagnostics.observe(480, 48000, 1920, 1_400_000, true, false);
        assert_eq!(diagnostics.position_gap_frames, 960);
        assert_eq!(diagnostics.discontinuities, 3);
        assert!((diagnostics.timestamp_span_seconds - 0.05).abs() < 1e-12);
        assert!((diagnostics.max_timestamp_interval - 0.03).abs() < 1e-12);
        // An invalid timestamp breaks the correlation; a reset is not a loss.
        diagnostics.observe(480, 48000, 999999, 999999, false, true);
        diagnostics.observe(480, 48000, 0, 1_600_000, false, false);
        diagnostics.observe(480, 48000, 0, 1_700_000, false, false);
        assert_eq!(diagnostics.position_gap_frames, 960);
        assert_eq!(diagnostics.position_regressions, 1);
        assert_eq!(diagnostics.timestamp_errors, 1);
        assert_eq!(diagnostics.packets, 6);
        assert_eq!(diagnostics.source_frames, 2880);
    }

    #[test]
    fn resampling_does_not_accumulate_packet_rounding() {
        let input: Vec<f32> = (0..44100).map(|i| (i as f32 * 0.01).sin() * 0.2).collect();
        let full = Resampler::new(44100, 48000).process(&input);
        let mut streaming = Resampler::new(44100, 48000);
        let pieces: Vec<i16> = input
            .chunks(137)
            .flat_map(|part| streaming.process(part))
            .collect();
        assert_eq!(pieces.len(), 48000);
        assert_eq!(pieces, full);
    }
}
