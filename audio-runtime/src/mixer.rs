//! One continuous system-sound track out of every output that plays.
//!
//! A loopback stream delivers nothing while its output is idle, and a call can
//! move to another output at any moment. So every output is captured on its
//! own, its packets are placed by the time stamps Windows gives them, and this
//! module adds them up. Whatever nothing covers is silence: the track has no
//! holes between Start and Stop.
//!
//! An output that turns up later joins the track once it was heard alone. A
//! virtual output (Krisp, Voicemeeter) plays the same sound as the device
//! behind it, a moment apart, and adding both would record an echo. What the
//! newcomer played while it waited is added too, so nothing is lost.

use std::collections::{BTreeMap, VecDeque};

use crate::spool::{Block, RATE};

const fn ms(value: u64) -> u64 {
    value * RATE as u64 / 1000
}

/// Time stamps wander by less than this from packet to packet.
const JITTER: u64 = ms(20);
/// A shorter hole is a glitch that lost sound; an idle output leaves a longer one.
const GLITCH: u64 = ms(50);
/// How far a device clock may run away from the time stamps while it sounds.
/// In silence the difference is taken out at once, where nobody hears it.
const DRIFT: u64 = ms(100);
const DRIFT_IN_SILENCE: u64 = ms(5);
/// Silence of idle outputs is written after this long, and a newcomer has this
/// long to show that it sounds alone.
const HOLD: u64 = ms(500);
/// How much sound of its own a newcomer needs within `HOLD`. Virtual outputs
/// are well under 300 ms apart from the device behind them.
const ALONE: u64 = ms(300);
/// An output that delivered a packet this recently still runs, in seconds.
const RUNNING: f64 = 0.2;
/// Silence is written several times a second. If the clock is this far ahead,
/// the computer slept: that leaves a hole instead of hours of zeros.
const SLEPT: u64 = ms(10_000);
/// Shorter pieces wait for more: every block costs its readers an index entry.
const SHORTEST_BLOCK: u64 = ms(40);
/// Peak of a packet that counts as sound, about -46 dBFS like the output meters.
const AUDIBLE: u16 = 164;

fn frame(seconds: f64) -> u64 {
    (seconds.max(0.0) * f64::from(RATE)).round() as u64
}

fn seconds(frames: u64) -> f64 {
    frames as f64 / f64::from(RATE)
}

fn peak(samples: &[i16]) -> u16 {
    samples
        .iter()
        .map(|sample| sample.unsigned_abs())
        .max()
        .unwrap_or(0)
}

pub struct Packet<'a> {
    /// Recording time of the first sample; `None` without a valid time stamp.
    pub start: Option<f64>,
    /// Recording time at which the packet was read.
    pub arrival: f64,
    /// Reading was held up long enough for Windows to have dropped sound.
    pub late: bool,
    pub samples: &'a [i16],
}

#[derive(Default)]
struct Output {
    joined: bool,
    /// Where its next packet belongs, counted in frames.
    next: Option<u64>,
    /// End of its last packet by the time stamps alone.
    stamped_end: u64,
    /// End of its last sound: nothing of its own is put on top of that.
    sounded: u64,
    /// Recording time at which its last packet arrived.
    heard: f64,
    /// Sound of a newcomer that has not joined yet.
    held: VecDeque<(u64, Vec<i16>)>,
}

impl Output {
    fn runs(&self, now: f64) -> bool {
        self.next.is_some() && now - self.heard <= RUNNING
    }
}

#[derive(Default)]
pub struct Mixer {
    /// First frame that is not written yet.
    cursor: u64,
    /// Sums from `cursor` on; frames beyond it are silence so far.
    pending: VecDeque<i32>,
    /// End of the last sound that was added.
    sound_end: u64,
    outputs: BTreeMap<String, Output>,
    lost: u64,
    interval: f64,
    /// Finished blocks that were not taken yet.
    done: Vec<Block>,
}

impl Mixer {
    pub fn add(&mut self, name: &str) {
        self.outputs.insert(name.into(), Output::default());
    }

    pub fn remove(&mut self, name: &str) {
        self.outputs.remove(name);
    }

    pub fn push(&mut self, name: &str, packet: &Packet) {
        self.wake_up(packet.arrival);
        let first = !self.outputs.values().any(|output| output.joined);
        let Some(output) = self.outputs.get_mut(name) else {
            return;
        };
        let count = packet.samples.len() as u64;
        let level = peak(packet.samples);
        let stamped = match packet.start {
            Some(start) if (0.0..=1.0).contains(&(packet.arrival - start)) => frame(start),
            _ => match output.next {
                Some(next) if output.runs(packet.arrival) => next,
                _ => frame(packet.arrival).saturating_sub(count),
            },
        };
        output.joined |= first;
        let next = output.next.unwrap_or(0);
        let mut at = stamped;
        if output.next.is_some() {
            let hole = stamped.saturating_sub(output.stamped_end);
            let drift = stamped.abs_diff(next);
            if hole > JITTER {
                if output.joined && (packet.late || hole <= GLITCH) {
                    self.lost += hole;
                }
            } else {
                if output.joined {
                    self.interval = self.interval.max(packet.arrival - output.heard);
                }
                if drift <= if level <= 1 { DRIFT_IN_SILENCE } else { DRIFT } {
                    at = next;
                }
            }
        }
        output.next = Some(at + count);
        output.stamped_end = stamped + count;
        output.heard = packet.arrival;
        let skip = output.sounded.saturating_sub(at).min(count);
        if level > 1 {
            output.sounded = output.sounded.max(at + count);
        }
        let (at, samples) = (at + skip, &packet.samples[skip as usize..]);
        if !output.joined {
            if level < AUDIBLE && output.held.is_empty() {
                return;
            }
            output.held.push_back((at, samples.to_vec()));
            let alone: usize = output
                .held
                .iter()
                .filter(|(_, samples)| peak(samples) >= AUDIBLE)
                .map(|(_, samples)| samples.len())
                .sum();
            if (alone as u64) < ALONE {
                return;
            }
            output.joined = true;
            for (at, samples) in std::mem::take(&mut output.held) {
                self.mix(at, &samples);
            }
        } else if level > 1 {
            self.mix(at, samples);
        }
        if level >= AUDIBLE {
            // Whatever the newcomers play now is not theirs alone.
            for other in self.outputs.values_mut() {
                other.held.clear();
            }
        }
    }

    fn wake_up(&mut self, now: f64) {
        let time = frame(now);
        if time.saturating_sub(self.cursor) <= SLEPT {
            return;
        }
        self.finish_until(self.cursor + self.pending.len() as u64);
        let now = time - HOLD;
        self.lost += now - self.cursor;
        self.cursor = now;
        for output in self.outputs.values_mut() {
            output.held.clear();
            // Its next packet starts afresh, so this hole is counted once.
            output.next = None;
        }
    }

    fn mix(&mut self, at: u64, samples: &[i16]) {
        // What is already written stays; the rest of the packet still fits.
        let written = self.cursor.saturating_sub(at).min(samples.len() as u64);
        let samples = &samples[written as usize..];
        if samples.is_empty() {
            return;
        }
        let offset = (at + written - self.cursor) as usize;
        let end = offset + samples.len();
        if self.pending.len() < end {
            self.pending.resize(end, 0);
        }
        for (sum, sample) in self.pending.range_mut(offset..end).zip(samples) {
            *sum += i32::from(*sample);
        }
        self.sound_end = self.sound_end.max(self.cursor + end as u64);
    }

    /// Blocks of the track that are certain by now. `finish` (Pause, Stop)
    /// writes everything up to `now`.
    pub fn take(&mut self, now: f64, finish: bool) -> Vec<Block> {
        self.wake_up(now);
        let time = frame(now);
        for output in self.outputs.values_mut() {
            while finish && !output.held.is_empty()
                || output.held.front().is_some_and(|(at, _)| at + HOLD < time)
            {
                output.held.pop_front();
            }
        }
        let limit = if finish {
            time.max(self.cursor + self.pending.len() as u64)
        } else {
            // Two outputs that both run are added up before they are written.
            let running = self
                .outputs
                .values()
                .filter(|output| output.joined && output.runs(now))
                .filter_map(|output| output.next)
                .min();
            let certain = running.unwrap_or(self.sound_end.max(time.saturating_sub(HOLD)));
            self.outputs
                .values()
                .filter_map(|output| output.held.front().map(|(at, _)| *at))
                .fold(certain, u64::min)
        };
        if finish || limit.saturating_sub(self.cursor) >= SHORTEST_BLOCK {
            self.finish_until(limit);
        }
        std::mem::take(&mut self.done)
    }

    fn finish_until(&mut self, limit: u64) {
        while limit > self.cursor {
            let count = (limit - self.cursor).min(u64::from(RATE));
            let summed = self.pending.len().min(count as usize);
            let mut samples: Vec<i16> = self
                .pending
                .drain(..summed)
                .map(|sum| sum.clamp(-32768, 32767) as i16)
                .collect();
            samples.resize(count as usize, 0);
            let lost = std::mem::take(&mut self.lost);
            self.done.push(Block {
                label: "them".into(),
                start: seconds(self.cursor),
                end: seconds(self.cursor + count),
                gap: seconds(lost),
                interval: std::mem::take(&mut self.interval),
                flags: u32::from(lost > 0),
                samples,
            });
            self.cursor += count;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const LATENCY: f64 = 0.016;

    /// Feeds packets of 10 ms and collects the track, checking that it has no holes.
    #[derive(Default)]
    struct Bench {
        mixer: Mixer,
        track: Vec<i16>,
        gap: f64,
        blocks: usize,
    }

    impl Bench {
        fn with(outputs: &[&str]) -> Self {
            let mut bench = Self::default();
            for name in outputs {
                bench.mixer.add(name);
            }
            bench
        }

        fn take(&mut self, now: f64, finish: bool) {
            for block in self.mixer.take(now, finish) {
                assert_eq!(block.start, seconds(self.track.len() as u64));
                assert_eq!(block.samples.len() as u64, frame(block.end - block.start));
                assert!(block.samples.len() <= RATE as usize);
                self.track.extend(&block.samples);
                self.gap += block.gap;
                self.blocks += 1;
            }
        }

        fn packet(&mut self, name: &str, start: f64, value: i16) {
            let arrival = start + 0.01 + LATENCY;
            self.mixer.push(
                name,
                &Packet {
                    start: Some(start),
                    arrival,
                    late: false,
                    samples: &[value; 480],
                },
            );
            self.take(arrival, false);
        }

        /// Runs time from `from` to `to`; each output plays what `level` says,
        /// or delivers nothing while it says `None`.
        fn run(&mut self, from: f64, to: f64, level: impl Fn(&str, f64) -> Option<i16>) {
            let names: Vec<String> = self.mixer.outputs.keys().cloned().collect();
            for step in (from * 100.0).round() as u64..(to * 100.0).round() as u64 {
                let start = step as f64 / 100.0;
                for name in &names {
                    if let Some(value) = level(name, start + 0.001) {
                        self.packet(name, start, value);
                    }
                }
                self.take(start + 0.01 + LATENCY, false);
            }
        }

        fn at(&self, second: f64) -> i16 {
            self.track[frame(second) as usize]
        }
    }

    fn during(time: f64, from: f64, to: f64) -> bool {
        (from..to).contains(&time)
    }

    #[test]
    fn an_idle_output_leaves_exact_silence() {
        let mut bench = Bench::with(&["speakers"]);
        bench.run(0.0, 5.0, |_, time| {
            (during(time, 1.0, 1.5) || during(time, 1.8, 2.0) || during(time, 4.0, 4.3))
                .then_some(1000)
        });
        bench.take(5.0, true);
        assert_eq!(bench.track.len(), 5 * RATE as usize);
        let edges: Vec<usize> = (1..bench.track.len())
            .filter(|&index| bench.track[index] != bench.track[index - 1])
            .collect();
        assert_eq!(
            edges,
            [48_000, 72_000, 86_400, 96_000, 192_000, 206_400],
            "every tone starts and ends where it was played"
        );
        // Idle is not lost sound, so it must not look like a broken recording.
        assert_eq!(bench.gap, 0.0);
    }

    #[test]
    fn silence_reaches_the_track_without_waiting_for_the_next_sound() {
        let mut bench = Bench::with(&["speakers"]);
        bench.run(0.0, 3.0, |_, time| during(time, 0.0, 1.0).then_some(1000));
        assert!(bench.track.len() as u64 >= frame(2.4));
        // An output that runs but plays nothing is certain at once.
        let mut running = Bench::with(&["speakers"]);
        running.run(0.0, 1.0, |_, _| Some(0));
        assert!(running.track.len() as u64 >= frame(0.95));
        assert!(running.blocks <= 25);
    }

    #[test]
    fn outputs_that_play_together_are_added_up() {
        let mut bench = Bench::with(&["headset", "speakers"]);
        // The speakers play alone first, so the headset has to join.
        bench.run(0.0, 4.0, |name, time| match name {
            "speakers" => during(time, 0.0, 3.0).then_some(if time < 1.0 { 0 } else { 100 }),
            _ => during(time, 0.4, 2.0).then_some(2000),
        });
        bench.take(4.0, true);
        assert_eq!(bench.at(0.5), 2000);
        assert_eq!(bench.at(1.5), 2100);
        assert_eq!(bench.at(2.5), 100);
        assert_eq!(bench.at(3.5), 0);
    }

    #[test]
    fn a_call_that_moves_to_another_output_loses_nothing() {
        for old_keeps_running in [false, true] {
            let mut bench = Bench::with(&["speakers"]);
            bench.run(0.0, 2.0, |_, _| Some(1000));
            bench.mixer.add("headset");
            bench.run(2.0, 6.0, |name, time| match name {
                "headset" => (time > 2.05).then_some(3000),
                _ => old_keeps_running.then_some(0),
            });
            bench.take(6.0, true);
            assert_eq!(bench.at(1.99), 1000);
            assert_eq!(bench.at(2.03), 0);
            // At most one packet of the first sound may already be written.
            assert_eq!(bench.at(2.07), 3000, "running: {old_keeps_running}");
            assert_eq!(bench.at(5.9), 3000);
        }
    }

    #[test]
    fn the_same_sound_on_a_virtual_output_is_not_recorded_twice() {
        for delay in [-0.04, 0.04, 0.15] {
            let mut bench = Bench::with(&["speakers"]);
            bench.run(0.0, 0.5, |_, _| Some(0));
            bench.mixer.add("virtual");
            let speech = |time: f64| if time.rem_euclid(1.0) < 0.6 { 4000 } else { 0 };
            bench.run(1.0, 9.0, |name, time| {
                Some(speech(if name == "virtual" {
                    time - delay
                } else {
                    time
                }))
            });
            bench.take(9.0, true);
            assert!(
                bench
                    .track
                    .iter()
                    .all(|&sample| sample == 0 || sample == 4000),
                "delay {delay}"
            );
            assert_eq!(bench.at(4.3), 4000);
        }
    }

    #[test]
    fn of_two_new_outputs_with_the_same_sound_only_one_joins() {
        for delay in [0.0, 0.04] {
            let mut bench = Bench::with(&["speakers"]);
            bench.run(0.0, 0.5, |_, _| Some(0));
            // A headset is plugged in together with the program that filters it.
            bench.mixer.add("headset");
            bench.mixer.add("virtual");
            bench.run(0.5, 4.0, |name, time| match name {
                "speakers" => None,
                "headset" => (time - delay > 1.0).then_some(4000),
                _ => (time > 1.0).then_some(4000),
            });
            bench.take(4.0, true);
            assert!(
                bench
                    .track
                    .iter()
                    .all(|&sample| sample == 0 || sample == 4000),
                "delay {delay}"
            );
            assert_eq!((bench.at(1.05), bench.at(3.9)), (4000, 4000));
        }
    }

    #[test]
    fn a_short_notification_elsewhere_does_not_join() {
        let mut bench = Bench::with(&["headset"]);
        bench.run(0.0, 1.0, |_, _| Some(0));
        bench.mixer.add("speakers");
        bench.run(1.0, 4.0, |name, time| match name {
            "speakers" => during(time, 2.0, 2.2).then_some(9000),
            _ => Some(0),
        });
        bench.take(4.0, true);
        assert!(bench.track.iter().all(|&sample| sample == 0));
        assert_eq!(bench.track.len() as u64, frame(4.0));
    }

    #[test]
    fn the_next_output_takes_over_at_once_when_the_last_one_is_gone() {
        let mut bench = Bench::with(&["headset"]);
        bench.run(0.0, 1.0, |_, _| Some(500));
        bench.mixer.remove("headset");
        bench.packet("headset", 1.0, 500); // a late packet of the lost output
        bench.mixer.add("speakers");
        bench.run(1.5, 1.6, |_, _| Some(700));
        bench.take(1.7, true);
        assert_eq!(bench.at(0.99), 500);
        assert_eq!(bench.at(1.2), 0);
        assert_eq!(bench.at(1.55), 700);
    }

    #[test]
    fn pause_and_stop_write_what_is_there_and_repeat_nothing() {
        let mut bench = Bench::with(&["speakers"]);
        bench.run(0.0, 1.0, |_, _| Some(1000));
        // Pause: recording time stands still at 1.015 s.
        bench.take(1.015, true);
        assert_eq!(bench.track.len() as u64, frame(1.015));
        bench.take(1.015, true);
        // The first packet after Resume was captured partly before it; the
        // rest of it belongs to the recording.
        bench.run(1.01, 2.0, |_, _| Some(2000));
        bench.take(2.0, true);
        assert_eq!(bench.track.len() as u64, frame(2.0));
        assert_eq!(bench.at(0.5), 1000);
        assert_eq!(bench.at(1.0149), 0);
        assert_eq!(bench.at(1.0151), 2000);
        assert_eq!(bench.gap, 0.0);
    }

    #[test]
    fn a_computer_that_slept_leaves_a_hole_instead_of_hours_of_zeros() {
        for sound_first in [false, true] {
            let mut mixer = Mixer::default();
            mixer.add("speakers");
            let packet = |start: f64| Packet {
                start: Some(start),
                arrival: start + 0.01,
                late: true,
                samples: &[1000; 480],
            };
            mixer.push("speakers", &packet(0.0));
            let woken = 8.0 * 3600.0;
            if sound_first {
                mixer.push("speakers", &packet(woken));
            }
            let mut blocks = mixer.take(woken + 0.01, false);
            mixer.push("speakers", &packet(woken + 0.01));
            blocks.extend(mixer.take(woken + 0.02, true));
            // The sound from before is kept and nothing overlaps.
            assert_eq!(blocks[0].samples, [1000; 480]);
            assert!(blocks.windows(2).all(|pair| pair[1].start >= pair[0].end));
            let frames: usize = blocks.iter().map(|block| block.samples.len()).sum();
            assert!(frames < RATE as usize, "{frames} frames written");
            let last = blocks.last().unwrap();
            assert!((last.end - woken - 0.02).abs() < 1e-6);
            assert_eq!(last.samples.last(), Some(&1000));
            let lost: f64 = blocks.iter().map(|block| block.gap).sum();
            assert!((lost - woken).abs() < 1.0, "{lost} s reported as lost");
        }
    }

    #[test]
    fn a_device_clock_that_runs_fast_or_slow_is_corrected_in_silence() {
        for error in [-200e-6, 200e-6] {
            let mut mixer = Mixer::default();
            mixer.add("speakers");
            let mut track = Vec::new();
            let mut time = 0.0;
            for step in 0..60_000_u64 {
                // Ten minutes of speech with a pause every four seconds.
                let speaks = step % 400 < 300;
                let samples = [if speaks { 1000 } else { 0 }; 480];
                let arrival = time + 0.01 + LATENCY;
                mixer.push(
                    "speakers",
                    &Packet {
                        start: Some(time),
                        arrival,
                        late: false,
                        samples: &samples,
                    },
                );
                for block in mixer.take(arrival, false) {
                    assert_eq!(block.gap, 0.0);
                    track.extend(block.samples);
                }
                time += 0.01 * (1.0 + error);
            }
            // The last phrase begins at step 59 600.
            let spoken = 59_600.0 * 0.01 * (1.0 + error);
            let mut index = frame(spoken + 1.0) as usize;
            while track[index] != 0 {
                index -= 1;
            }
            let written = seconds(index as u64 + 1);
            assert!((written - spoken).abs() < 0.01, "{written} for {spoken}");
        }
    }

    #[test]
    fn sound_without_a_pause_is_never_doubled_by_a_wrong_device_clock() {
        for step in [0.00999, 0.01001] {
            let mut mixer = Mixer::default();
            mixer.add("speakers");
            let mut track = Vec::new();
            let mut time = 0.0;
            while time < 250.0 {
                let arrival = time + 0.01 + LATENCY;
                let packet = Packet {
                    start: Some(time),
                    arrival,
                    late: false,
                    samples: &[1000; 480],
                };
                mixer.push("speakers", &packet);
                track.extend(mixer.take(arrival, false));
                time += step;
            }
            track.extend(mixer.take(time, true));
            assert!(track.windows(2).all(|pair| pair[1].start == pair[0].end));
            let end = track.last().unwrap().end;
            assert!((end - time).abs() <= 0.11, "{end} for {time}");
            let mut samples = track.iter().flat_map(|block| &block.samples);
            assert!(samples.all(|&sample| sample == 0 || sample == 1000));
        }
    }

    #[test]
    fn only_sound_windows_dropped_counts_as_lost() {
        let packet = |start: f64, late: bool| Packet {
            start: Some(start),
            arrival: start + 0.026,
            late,
            samples: &[1000; 480],
        };
        let lost = |start: f64, late: bool| {
            let mut mixer = Mixer::default();
            mixer.add("speakers");
            mixer.push("speakers", &packet(0.0, false));
            mixer.push("speakers", &packet(start, late));
            let blocks = mixer.take(start + 0.03, true);
            (blocks[0].gap, blocks[0].flags)
        };
        assert_eq!(lost(2.0, false), (0.0, 0), "the output was idle");
        assert_eq!(lost(0.04, false), (0.03, 1), "a glitch of the audio engine");
        assert_eq!(lost(0.51, true), (0.5, 1), "we read too late");
    }

    #[test]
    fn packets_without_a_usable_time_stamp_follow_each_other() {
        let mut bench = Bench::with(&["speakers"]);
        for step in 0..100 {
            let arrival = step as f64 / 100.0 + 0.01;
            // A missing stamp, one from the future and one from long ago.
            let start = [None, Some(arrival + 5.0), Some(arrival - 90.0)][step % 3];
            bench.mixer.push(
                "speakers",
                &Packet {
                    start,
                    arrival,
                    late: false,
                    samples: &[1000; 480],
                },
            );
            bench.take(arrival, false);
        }
        bench.take(1.0, true);
        assert_eq!(bench.track, vec![1000; RATE as usize]);
    }

    #[test]
    fn a_sum_that_is_too_loud_is_clipped() {
        let mut mixer = Mixer::default();
        mixer.mix(0, &[30_000, -30_000]);
        mixer.mix(0, &[30_000, -30_000]);
        assert_eq!(mixer.take(0.0, true)[0].samples, [32_767, -32_768]);
    }
}
