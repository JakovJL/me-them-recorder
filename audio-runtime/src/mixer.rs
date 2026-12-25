//! One continuous system-sound track out of every output that plays.
//!
//! A loopback stream delivers nothing while its output is idle, and a call can
//! move to another output at any moment. So every output is captured on its
//! own, its packets are placed by the time stamps Windows gives them, and this
//! module adds them up. Whatever nothing covers is silence: the track has no
//! holes between Start and Stop.
//!
//! Two outputs can carry the same sound: a virtual one (Krisp, Voicemeeter)
//! and the device behind it, a moment apart. Adding both would record an echo.
//! So an output that turns up later joins the track only with sound that the
//! others do not repeat, and once a second its loudness is compared with
//! theirs: a copy is left out, a different sound joins even while they play.

use std::collections::{BTreeMap, BTreeSet, VecDeque};

use crate::spool::{Block, RATE};

const fn ms(value: u64) -> u64 {
    value * RATE as u64 / 1000
}

/// Time stamps wander by less than this from packet to packet.
const JITTER: u64 = ms(20);
/// A shorter hole is a glitch that lost sound; an idle output leaves a longer one.
const GLITCH: u64 = ms(50);
/// Fewer frames than this may be missing while a stream finds its pace.
const SMALLEST_LOSS: u64 = ms(5);
/// The buffer of a stream holds 200 ms; not read for this long, in seconds,
/// Windows may have dropped sound.
const LATE: f64 = 0.15;
/// How far a device clock may run away from the time stamps while it sounds.
/// Where it is quiet the difference is taken out at once and nobody hears it.
const DRIFT: u64 = ms(100);
const DRIFT_IN_SILENCE: u64 = ms(5);
/// Silence of idle outputs is written after this long, and sound of a newcomer
/// waits this long for another output to repeat it.
const HOLD: u64 = ms(500);
/// Virtual outputs are less than this apart from the device behind them.
const LAG: u64 = ms(300);
/// An output that delivered a packet this recently still runs, in seconds.
const RUNNING: f64 = 0.2;
/// Silence is written several times a second. If the clock is this far ahead,
/// the computer slept: that leaves a hole instead of hours of zeros.
const SLEPT: u64 = ms(10_000);
/// Shorter pieces wait for more: every block costs its readers an index entry.
const SHORTEST_BLOCK: u64 = ms(40);
/// Peak of a packet that counts as sound, about -46 dBFS like the output
/// meters, and the peak below which a few milliseconds are not missed.
const AUDIBLE: u16 = 164;
const QUIET: u16 = 33;

/// Loudness is compared in steps of 10 ms over the last 2 to 3 s. The same
/// speech reaches a correlation of 0.95 and more, through a noise filter and a
/// compressor too; other speech or music stayed below 0.71.
const STEP: u64 = ms(10);
const WINDOW: u64 = 300;
const SHORTEST_WINDOW: u64 = 200;
const LAG_STEPS: u64 = LAG / STEP;
const ALIKE: f64 = 0.9;
/// Less sound, or sound that rises and falls less often, proves nothing.
const LOUD_STEPS: usize = 100;
const TURNS: usize = 6;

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

/// Peaks of the last seconds in steps of 10 ms.
#[derive(Default)]
struct Levels {
    first: u64,
    peaks: VecDeque<u16>,
}

impl Levels {
    fn add(&mut self, mut at: u64, mut samples: &[i16]) {
        while !samples.is_empty() {
            let step = at / STEP;
            let count = ((step + 1) * STEP - at).min(samples.len() as u64);
            let (now, later) = samples.split_at(count as usize);
            let fresh = step >= self.first + self.peaks.len() as u64 + WINDOW;
            if fresh || self.peaks.is_empty() {
                self.peaks.clear();
                self.first = step;
            }
            if step >= self.first {
                let index = (step - self.first) as usize;
                if self.peaks.len() <= index {
                    self.peaks.resize(index + 1, 0);
                }
                self.peaks[index] = self.peaks[index].max(peak(now));
            }
            while self.peaks.len() as u64 > WINDOW + 4 * LAG_STEPS {
                self.peaks.pop_front();
                self.first += 1;
            }
            (at, samples) = (at + count, later);
        }
    }

    /// `count` steps from `begin` on: how many are audible, and their peaks
    /// around the mean.
    fn window(&self, begin: u64, count: u64) -> (usize, Vec<f64>) {
        let peak = |step: u64| {
            let index = step.checked_sub(self.first)?;
            self.peaks.get(index as usize).copied()
        };
        let peaks: Vec<u16> = (begin..begin + count)
            .map(|step| peak(step).unwrap_or(0))
            .collect();
        let loud = peaks.iter().filter(|peak| **peak >= AUDIBLE).count();
        let mean = peaks.iter().map(|peak| f64::from(*peak)).sum::<f64>() / count as f64;
        let around = peaks.iter().map(|peak| f64::from(*peak) - mean);
        (loud, around.collect())
    }

    /// Whether this is the sound of `other`, up to `LAG` earlier or later.
    /// `None` while there is too little of it before `end` to tell.
    fn repeats(&self, other: &Levels, end: u64) -> Option<bool> {
        let end = end.checked_sub(LAG_STEPS)?;
        // Only the time in which both were listened to says something.
        let begin = end.saturating_sub(WINDOW);
        let begin = begin.max(self.first).max(other.first + LAG_STEPS);
        let count = end.checked_sub(begin)?;
        if count < SHORTEST_WINDOW {
            return None;
        }
        let (loud, own) = self.window(begin, count);
        let turns = own
            .windows(2)
            .filter(|pair| (pair[0] < 0.0) != (pair[1] < 0.0))
            .count();
        if loud < LOUD_STEPS || turns < TURNS {
            return None;
        }
        let power = |levels: &[f64]| levels.iter().map(|level| level * level).sum::<f64>();
        let own_power = power(&own);
        Some((begin - LAG_STEPS..=begin + LAG_STEPS).any(|begin| {
            let (_, other) = other.window(begin, count);
            let common: f64 = own.iter().zip(&other).map(|(one, two)| one * two).sum();
            common > 0.0 && common >= ALIKE * (own_power * power(&other)).sqrt()
        }))
    }
}

pub struct Packet<'a> {
    /// Recording time of the first sample; `None` without a valid time stamp.
    pub start: Option<f64>,
    /// Recording time at which the packet was read.
    pub arrival: f64,
    /// Seconds of sound the device itself reports as dropped before it.
    pub missing: f64,
    /// Seconds since the stream was looked at before.
    pub unread: f64,
    pub samples: &'a [i16],
}

#[derive(Default)]
struct Output {
    /// When it joined the track, as a running number; `None` for a newcomer.
    joined: Option<u64>,
    /// Outputs whose sound it repeats.
    copies: BTreeSet<String>,
    /// Where its next packet belongs, counted in frames.
    next: Option<u64>,
    /// End of its last packet by the time stamps alone.
    stamped_end: u64,
    /// End of its last sound: nothing of its own is put on top of that.
    sounded: u64,
    /// Recording time at which its last packet arrived.
    heard: f64,
    /// Sound of a newcomer that waits for another output to repeat it.
    held: VecDeque<(u64, Vec<i16>)>,
    levels: Levels,
}

impl Output {
    fn runs(&self, now: f64) -> bool {
        self.next.is_some() && now - self.heard <= RUNNING
    }

    /// Where the packet begins, and how much sound was lost right before it.
    fn place(&mut self, packet: &Packet, level: u16) -> (u64, u64) {
        let count = packet.samples.len() as u64;
        let arrived = frame(packet.arrival).saturating_sub(count);
        let stamped = packet
            .start
            .filter(|start| (0.0..=1.0).contains(&(packet.arrival - start)))
            .map(frame);
        let mut lost = 0;
        let (at, stamped) = match (self.next, stamped) {
            (None, stamped) => {
                let at = stamped.unwrap_or(arrived);
                (at, at)
            }
            (Some(next), stamped) => {
                // Without a stamp packets follow each other while that is plausible.
                let follows = self.runs(packet.arrival) && next + HOLD > arrived;
                let stamped = stamped.unwrap_or(if follows { next } else { arrived });
                let hole = stamped.saturating_sub(self.stamped_end);
                if hole > JITTER {
                    // Mostly the output was idle. Lost is what a glitch dropped
                    // or what the buffer could not hold.
                    lost = if hole <= GLITCH {
                        hole
                    } else if packet.unread > LATE {
                        hole.min(frame(packet.unread))
                    } else {
                        0
                    };
                    (stamped, stamped)
                } else {
                    // The device counts the frames, but the stamps must agree.
                    let missing = frame(packet.missing).min(hole + ms(1));
                    lost = if missing >= SMALLEST_LOSS { missing } else { 0 };
                    let at = next + lost;
                    let allowed = if level < QUIET {
                        DRIFT_IN_SILENCE
                    } else {
                        DRIFT
                    };
                    let fits = stamped.abs_diff(at) <= allowed;
                    (if fits { at } else { stamped }, stamped)
                }
            }
        };
        self.next = Some(at + count);
        self.stamped_end = stamped + count;
        self.heard = packet.arrival;
        (at, lost)
    }

    fn alone(&self) -> u64 {
        self.held
            .iter()
            .filter(|(_, samples)| peak(samples) >= AUDIBLE)
            .map(|(_, samples)| samples.len() as u64)
            .sum()
    }
}

#[derive(Default)]
pub struct Mixer {
    /// First frame that is not written yet.
    cursor: u64,
    /// Sums from `cursor` on; frames beyond it are silence so far.
    pending: VecDeque<i32>,
    /// End of the last sound in the track, and of the last audible one.
    sound_end: u64,
    audible_end: u64,
    outputs: BTreeMap<String, Output>,
    joins: u64,
    compared: u64,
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
        for output in self.outputs.values_mut() {
            output.copies.remove(name);
        }
    }

    pub fn push(&mut self, name: &str, packet: &Packet) {
        self.wake_up(packet.arrival);
        let nobody = !self.outputs.values().any(|output| output.joined.is_some());
        let copy = self.is_copy(name, packet.arrival);
        let Some(output) = self.outputs.get_mut(name) else {
            return;
        };
        let before = output.heard;
        let level = peak(packet.samples);
        let count = packet.samples.len() as u64;
        let (at, lost) = output.place(packet, level);
        let skip = output.sounded.saturating_sub(at).min(count);
        let (at, samples) = (at + skip, &packet.samples[skip as usize..]);
        if level > 1 {
            output.sounded = output.sounded.max(at + samples.len() as u64);
        }
        output.levels.add(at, samples);
        if output.joined.is_some() {
            self.lost += lost;
            if packet.arrival - before <= RUNNING {
                self.interval = self.interval.max(packet.arrival - before);
            }
            if level > 1 {
                self.mix(at, samples);
            }
            if level >= AUDIBLE {
                self.sounds_until(at + samples.len() as u64);
            }
            return;
        }
        if copy {
            return;
        }
        if level >= AUDIBLE || !output.held.is_empty() {
            output.held.push_back((at, samples.to_vec()));
        }
        if nobody || output.alone() >= LAG {
            self.join(name);
        }
    }

    /// Whether the output is known to repeat one that is in the track and runs.
    fn is_copy(&self, name: &str, now: f64) -> bool {
        self.outputs.get(name).is_some_and(|output| {
            output.copies.iter().any(|other| {
                let other = self.outputs.get(other);
                other.is_some_and(|other| other.joined.is_some() && other.runs(now))
            })
        })
    }

    /// The output becomes part of the track, with the sound it waited with.
    fn join(&mut self, name: &str) {
        let Some(output) = self.outputs.get_mut(name) else {
            return;
        };
        self.joins += 1;
        output.joined = Some(self.joins);
        for (at, samples) in std::mem::take(&mut output.held) {
            self.mix(at, &samples);
            if peak(&samples) >= AUDIBLE {
                self.sounds_until(at + samples.len() as u64);
            }
        }
    }

    /// The track is audible up to `end`: what newcomers hold may repeat that.
    fn sounds_until(&mut self, end: u64) {
        self.audible_end = self.audible_end.max(end);
        for output in self.outputs.values_mut() {
            output.held.clear();
        }
    }

    /// Nobody repeated what these newcomers held for long enough: they join.
    fn admit(&mut self, time: u64, finish: bool) {
        if self.outputs.values().all(|output| output.held.is_empty()) {
            return;
        }
        for name in self.outputs.keys().cloned().collect::<Vec<_>>() {
            let output = &self.outputs[&name];
            let waited = |at: u64| finish || at + HOLD < time;
            if !output.held.front().is_some_and(|(at, _)| waited(*at)) {
                continue;
            }
            // Right after sound of the track it may only be its end, repeated.
            let own = output
                .held
                .iter()
                .any(|(at, samples)| *at >= self.audible_end + LAG && peak(samples) >= AUDIBLE);
            if own {
                self.join(&name);
            } else if let Some(output) = self.outputs.get_mut(&name) {
                while output.held.front().is_some_and(|(at, _)| waited(*at)) {
                    output.held.pop_front();
                }
            }
        }
    }

    /// Compares every output with those that joined before it.
    fn compare(&mut self, now: f64) {
        // The newest steps may still be on their way.
        let Some(end) = (frame(now) / STEP).checked_sub(10) else {
            return;
        };
        for name in self.outputs.keys().cloned().collect::<Vec<_>>() {
            let output = &self.outputs[&name];
            let mut copies = output.copies.clone();
            let (mut compared, mut decided) = (false, true);
            for (other_name, other) in &self.outputs {
                let earlier = match (other.joined, output.joined) {
                    (Some(other), Some(own)) => other < own,
                    (other, _) => other.is_some() && *other_name != name,
                };
                if !earlier || !other.runs(now) {
                    copies.remove(other_name);
                    continue;
                }
                compared = true;
                match output.levels.repeats(&other.levels, end) {
                    Some(true) => {
                        copies.insert(other_name.clone());
                    }
                    Some(false) => {
                        copies.remove(other_name);
                    }
                    None => decided = false,
                }
            }
            let is_copy = !copies.is_empty();
            let newcomer = output.joined.is_none();
            if let Some(output) = self.outputs.get_mut(&name) {
                output.copies = copies;
                if is_copy {
                    output.joined = None;
                    output.held.clear();
                }
            }
            if newcomer && compared && decided && !is_copy {
                self.join(&name);
            }
        }
    }

    fn wake_up(&mut self, now: f64) {
        let time = frame(now);
        if time.saturating_sub(self.cursor) <= SLEPT {
            return;
        }
        self.finish_until(self.cursor + self.pending.len() as u64);
        let now = (time - HOLD).max(self.cursor);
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
        self.admit(time, finish);
        if self.outputs.len() > 1 && time >= self.compared + u64::from(RATE) {
            self.compared = time;
            self.compare(now);
        }
        let limit = if finish {
            time.max(self.cursor + self.pending.len() as u64)
        } else {
            // Outputs that run are added up before they are written.
            let running = self
                .outputs
                .values()
                .filter(|output| output.joined.is_some() && output.runs(now))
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
    const LOUD: [i16; 480] = [1000; 480];

    fn packet(start: f64, samples: &[i16]) -> Packet<'_> {
        Packet {
            start: Some(start),
            arrival: start + 0.01 + LATENCY,
            missing: 0.0,
            unread: 0.01,
            samples,
        }
    }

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
            assert!(self.mixer.pending.len() <= RATE as usize);
        }

        fn push(&mut self, name: &str, packet: &Packet) {
            self.mixer.push(name, packet);
            self.take(packet.arrival, false);
        }

        /// Runs time from `from` to `to`; each output plays what `level` says,
        /// or delivers nothing while it says `None`.
        fn run(&mut self, from: f64, to: f64, level: impl Fn(&str, f64) -> Option<i16>) {
            let names: Vec<String> = self.mixer.outputs.keys().cloned().collect();
            for step in (from * 100.0).round() as u64..(to * 100.0).round() as u64 {
                let start = step as f64 / 100.0;
                for name in &names {
                    if let Some(value) = level(name, start + 0.001) {
                        self.push(name, &packet(start, &[value; 480]));
                    }
                }
                self.take(start + 0.01 + LATENCY, false);
            }
        }

        fn at(&self, second: f64) -> i16 {
            self.track[frame(second) as usize]
        }

        /// Seconds of the track with exactly this value.
        fn lasts(&self, value: i16) -> f64 {
            seconds(self.track.iter().filter(|&&sample| sample == value).count() as u64)
        }
    }

    fn during(time: f64, from: f64, to: f64) -> bool {
        (from..to).contains(&time)
    }

    /// Something like speech: syllables of 0.1 s with levels of their own and
    /// pauses, different for every `voice`.
    fn speech(voice: u64, time: f64) -> i16 {
        if time < 0.0 {
            return 0;
        }
        let mut mixed = ((time * 10.0) as u64 + (voice << 32)).wrapping_mul(0x9E37_79B9_7F4A_7C15);
        mixed = (mixed ^ (mixed >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        mixed = (mixed ^ (mixed >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
        mixed ^= mixed >> 31;
        [0, 0, 700, 1500, 2500, 4000, 6000, 9000][(mixed % 8) as usize]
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
    fn short_replies_on_the_new_output_are_recorded_too() {
        for old_keeps_running in [false, true] {
            let mut bench = Bench::with(&["speakers"]);
            bench.run(0.0, 2.0, |_, _| Some(1000));
            bench.mixer.add("headset");
            bench.run(2.0, 8.0, |name, time| match name {
                "headset" => {
                    let short = during(time, 3.0, 3.2) || during(time, 4.0, 4.25);
                    let speaks = short || during(time, 5.0, 5.28) || during(time, 7.0, 7.6);
                    speaks.then_some(3000)
                }
                _ => old_keeps_running.then_some(0),
            });
            bench.take(8.0, true);
            let missing = 0.2 + 0.25 + 0.28 + 0.6 - bench.lasts(3000);
            assert!(missing.abs() <= 0.021, "{missing} s are missing");
            assert_eq!(bench.at(3.1), 3000);
        }
    }

    #[test]
    fn a_reply_that_stop_interrupts_is_kept() {
        let mut bench = Bench::with(&["speakers"]);
        bench.run(0.0, 1.0, |_, _| Some(1000));
        bench.mixer.add("headset");
        bench.run(1.0, 3.2, |name, time| {
            (name == "headset" && time > 3.0).then_some(3000)
        });
        bench.take(3.22, true);
        assert!(bench.lasts(3000) >= 0.19);
    }

    #[test]
    fn different_sounds_that_play_together_are_added_up() {
        // Music on the speakers never pauses while the call is on the headset.
        let mut bench = Bench::with(&["speakers"]);
        bench.run(0.0, 1.0, |_, time| Some(speech(1, time)));
        bench.mixer.add("headset");
        bench.run(1.0, 30.0, |name, time| {
            Some(match name {
                "headset" => speech(2, time),
                _ => speech(1, time) / 2 + 300,
            })
        });
        bench.take(30.0, true);
        for step in 400..2990 {
            let time = step as f64 / 100.0 + 0.001;
            let both = speech(1, time) / 2 + 300 + speech(2, time);
            assert_eq!(bench.at(time), both, "at {time}");
        }
    }

    #[test]
    fn the_same_sound_on_a_virtual_output_is_not_recorded_twice() {
        for delay in [-0.25, -0.04, 0.04, 0.15, 0.25] {
            for pause in [0.2, 0.4, 2.0] {
                let mut bench = Bench::with(&["speakers"]);
                bench.run(0.0, 0.5, |_, _| Some(0));
                bench.mixer.add("virtual");
                // Phrases of 0.6 s; after a long pause the end of one, repeated
                // late, must not look like a sound of its own.
                let phrase = |time: f64| time > 1.0 && time.rem_euclid(0.6 + pause) < 0.6;
                bench.run(1.0, 15.0, |name, time| {
                    let time = if name == "virtual" {
                        time - delay
                    } else {
                        time
                    };
                    Some(if phrase(time) { 4000 } else { 0 })
                });
                bench.take(15.0, true);
                let doubled = bench.track.iter().any(|&sample| sample > 4000);
                assert!(!doubled, "delay {delay}, pause {pause}");
                assert!(bench.mixer.outputs["virtual"].joined.is_none());
            }
        }
    }

    #[test]
    fn a_virtual_output_that_filters_noise_leaves_no_lasting_echo() {
        // The headset gets the call without the noise of the other side. Noise
        // that only the virtual output plays lets it join; speech tells.
        let mut bench = Bench::with(&["headset"]);
        bench.run(0.0, 1.0, |_, _| Some(0));
        bench.mixer.add("virtual");
        let noise = |time: f64| during(time.rem_euclid(20.0), 2.0, 2.6);
        let call = |time: f64| {
            let speaks = time.rem_euclid(20.0) > 4.0;
            if speaks { speech(3, time) } else { 0 }
        };
        bench.run(1.0, 120.0, |name, time| {
            Some(match name {
                "virtual" if noise(time) => 400,
                "virtual" => call(time),
                _ => call(time - 0.04) / 2,
            })
        });
        bench.take(120.0, true);
        let clean = (0..11_990)
            .map(|step| step as f64 / 100.0 + 0.001)
            .filter(|&time| bench.at(time) == call(time - 0.04) / 2);
        // Out of 96 s of speech only the first seconds carry the echo.
        let echo = 119.9 - clean.count() as f64 / 100.0;
        assert!(echo < 6.0, "{echo} s are not the headset's sound alone");
    }

    #[test]
    fn a_copy_takes_over_when_its_original_falls_silent_for_good() {
        for original_is_removed in [false, true] {
            let mut bench = Bench::with(&["virtual"]);
            bench.run(0.0, 0.5, |_, _| Some(0));
            bench.mixer.add("headset");
            bench.run(0.5, 10.0, |name, time| {
                let time = if name == "headset" { time - 0.04 } else { time };
                Some(speech(4, time))
            });
            assert!(!bench.mixer.outputs["headset"].copies.is_empty());
            // The filter is switched off: the call goes to the headset itself.
            if original_is_removed {
                bench.mixer.remove("virtual");
            }
            bench.run(10.0, 14.0, |name, time| {
                (name == "headset").then(|| speech(5, time))
            });
            bench.take(14.0, true);
            for step in 1_030..1_390 {
                let time = step as f64 / 100.0 + 0.001;
                assert_eq!(bench.at(time), speech(5, time), "at {time}");
            }
        }
    }

    #[test]
    fn of_two_new_outputs_with_the_same_sound_only_one_joins() {
        for delay in [0.0, 0.04] {
            for length in [0.2, 3.0] {
                let mut bench = Bench::with(&["speakers"]);
                bench.run(0.0, 0.5, |_, _| Some(0));
                // A headset is plugged in together with the program that filters it.
                bench.mixer.add("headset");
                bench.mixer.add("virtual");
                let sound = |time: f64| during(time, 1.0, 1.0 + length).then_some(4000);
                bench.run(0.5, 5.0, |name, time| match name {
                    "speakers" => None,
                    "headset" => sound(time - delay),
                    _ => sound(time),
                });
                bench.take(5.0, true);
                assert!(!bench.track.iter().any(|&sample| sample > 4000));
                assert!((bench.lasts(4000) - length).abs() < 0.05);
            }
        }
    }

    #[test]
    fn the_next_output_takes_over_at_once_when_the_last_one_is_gone() {
        let mut bench = Bench::with(&["headset"]);
        bench.run(0.0, 1.0, |_, _| Some(500));
        bench.mixer.remove("headset");
        bench.push("headset", &packet(1.0, &LOUD)); // a late packet of the lost output
        bench.mixer.add("speakers");
        bench.run(1.5, 1.6, |_, _| Some(700));
        bench.take(1.7, true);
        assert_eq!(bench.at(0.99), 500);
        assert_eq!(bench.at(1.2), 0);
        assert_eq!(bench.at(1.55), 700);
    }

    #[test]
    fn what_a_newcomer_held_is_kept_when_the_last_output_is_gone() {
        let mut bench = Bench::with(&["headset"]);
        bench.run(0.0, 1.0, |_, _| Some(500));
        bench.mixer.add("speakers");
        bench.run(1.0, 2.25, |name, time| {
            (name == "speakers" && time > 2.0).then_some(700)
        });
        // The watcher notices only now that the headset was unplugged.
        bench.mixer.remove("headset");
        bench.run(2.25, 2.5, |_, _| Some(700));
        bench.take(2.5, true);
        assert!((bench.lasts(700) - 0.5).abs() < 0.015);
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
            let slept = |start: f64| Packet {
                unread: 28_800.0,
                ..packet(start, &LOUD)
            };
            mixer.push("speakers", &slept(0.0));
            let woken = 8.0 * 3600.0;
            if sound_first {
                mixer.push("speakers", &slept(woken));
            }
            let mut blocks = mixer.take(woken + 0.03, false);
            mixer.push("speakers", &packet(woken + 0.01, &LOUD));
            blocks.extend(mixer.take(woken + 0.02, true));
            // The sound from before is kept and nothing overlaps.
            assert_eq!(blocks[0].samples, LOUD);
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
    fn an_output_that_falls_behind_does_not_hold_up_the_track() {
        // Its stamps are useless and it drops every thirtieth packet.
        let mut bench = Bench::with(&["speakers"]);
        bench.run(0.0, 0.5, |_, _| Some(100));
        bench.mixer.add("headset");
        for step in 50..40_000 {
            let start = step as f64 / 100.0;
            if step % 30 != 0 {
                let mut late = packet(start, &[100; 480]);
                late.start = None;
                bench.push("speakers", &late);
            }
            bench.push("headset", &packet(start, &[speech(6, start); 480]));
            assert!(start + 0.026 - seconds(bench.track.len() as u64) < 1.1);
        }
        bench.take(400.0, true);
        assert_eq!(bench.track.len() as u64, frame(400.0));
    }

    #[test]
    fn a_device_clock_that_runs_fast_or_slow_is_corrected_where_it_is_quiet() {
        for error in [-200e-6, 200e-6] {
            let mut bench = Bench::with(&["speakers"]);
            let mut time = 0.0;
            for step in 0..60_000_u64 {
                // Ten minutes of speech with a pause of faint noise every four seconds.
                let level = if step % 400 < 300 { 1000 } else { 20 };
                bench.push("speakers", &packet(time, &[level; 480]));
                time += 0.01 * (1.0 + error);
            }
            assert_eq!(bench.gap, 0.0);
            // The last phrase begins at step 59 600.
            let spoken = 59_600.0 * 0.01 * (1.0 + error);
            let mut index = frame(spoken + 1.0) as usize;
            while bench.track[index] == 1000 {
                index -= 1;
            }
            let written = seconds(index as u64 + 1);
            assert!((written - spoken).abs() < 0.01, "{written} for {spoken}");
        }
    }

    #[test]
    fn sound_without_a_pause_is_never_doubled_by_a_wrong_device_clock() {
        for step in [0.00999, 0.01001] {
            let mut bench = Bench::with(&["speakers"]);
            let mut time = 0.0;
            while time < 250.0 {
                bench.push("speakers", &packet(time, &LOUD));
                time += step;
            }
            bench.take(time, true);
            let end = seconds(bench.track.len() as u64);
            assert!((end - time).abs() <= 0.11, "{end} for {time}");
            assert!(
                bench
                    .track
                    .iter()
                    .all(|&sample| sample == 0 || sample == 1000)
            );
        }
    }

    #[test]
    fn single_lost_packets_are_reported_and_leave_their_hole() {
        let mut bench = Bench::with(&["speakers"]);
        let mut missing = 0.0;
        for step in 0..2_000 {
            if step % 20 == 7 {
                missing += 0.01;
                continue;
            }
            let start = step as f64 / 100.0;
            let level = 1 + step as i16;
            let mut packet = packet(start, &[0; 480]);
            let samples = [level; 480];
            (packet.samples, packet.missing) = (&samples, missing);
            bench.push("speakers", &packet);
            missing = 0.0;
        }
        bench.take(20.0, true);
        assert!((bench.gap - 1.0).abs() < 1e-9, "{} s reported", bench.gap);
        for step in [6, 7, 8, 1_500, 1_507, 1_999] {
            let level = if step % 20 == 7 { 0 } else { 1 + step as i16 };
            assert_eq!(bench.at(step as f64 / 100.0 + 0.005), level, "{step}");
        }
    }

    #[test]
    fn a_device_that_counts_its_frames_wrong_tears_no_holes() {
        let mut bench = Bench::with(&["speakers"]);
        for step in 0..500 {
            let missing = [0.001, 0.03, 9.0][step % 3];
            let next = packet(step as f64 / 100.0, &LOUD);
            bench.push("speakers", &Packet { missing, ..next });
        }
        bench.take(5.0, true);
        assert_eq!(bench.track, vec![1000; 5 * RATE as usize]);
        assert_eq!(bench.gap, 0.0);
    }

    #[test]
    fn only_sound_windows_dropped_counts_as_lost() {
        let lost = |start: f64, unread: f64| {
            let mut mixer = Mixer::default();
            mixer.add("speakers");
            mixer.push("speakers", &packet(0.0, &LOUD));
            let next = packet(start, &LOUD);
            mixer.push("speakers", &Packet { unread, ..next });
            let blocks = mixer.take(start + 0.03, true);
            (blocks[0].gap, blocks[0].flags)
        };
        assert_eq!(lost(2.0, 0.05), (0.0, 0), "the output was idle");
        assert_eq!(lost(0.04, 0.01), (0.03, 1), "the audio engine stumbled");
        assert_eq!(lost(0.51, 0.6), (0.5, 1), "we read too late");
        // Idle for long and then read late: only the late part may be lost.
        assert_eq!(lost(9.0, 0.2), (0.2, 1));
    }

    #[test]
    fn packets_without_a_usable_time_stamp_follow_each_other() {
        let mut bench = Bench::with(&["speakers"]);
        for step in 0..100 {
            let arrival = step as f64 / 100.0 + 0.01;
            // A missing stamp, one from the future and one from long ago.
            let start = [None, Some(arrival + 5.0), Some(arrival - 90.0)][step % 3];
            let packet = Packet {
                start,
                arrival,
                ..packet(0.0, &LOUD)
            };
            bench.push("speakers", &packet);
        }
        bench.take(1.0, true);
        assert_eq!(bench.track, vec![1000; RATE as usize]);
    }

    /// Three outputs with their own delays play, fall silent, stop, vanish and
    /// return at random. Their levels add up to a number that names them, so
    /// every moment of the track can be compared with what really played.
    #[test]
    fn random_outputs_are_recorded_once_and_in_their_place() {
        const LEVELS: [(&str, i16); 3] = [("a", 1000), ("b", 2000), ("c", 4000)];
        const SLOTS: usize = 6_000;
        let (mut expected, mut heard_of_them) = (0_u32, 0_u32);
        for seed in 1..=12_u64 {
            let mut state = seed.wrapping_mul(0x9E37_79B9_7F4A_7C15);
            let mut random = move |limit: u64| {
                state ^= state << 13;
                state ^= state >> 7;
                state ^= state << 17;
                state % limit
            };
            // What each output does in each 10 ms, and when that is heard.
            let mut played = vec![[None; 3]; SLOTS];
            let mut events = Vec::new();
            for (output, (_, level)) in LEVELS.iter().enumerate() {
                let delay = 0.005 + random(30) as f64 / 1000.0;
                let mut slot = random(300) as usize;
                while slot < SLOTS {
                    let (kind, length) = (random(4), 5 + random(400) as usize);
                    let until = (slot + length).min(SLOTS);
                    for (now, moment) in played.iter_mut().enumerate().take(until).skip(slot) {
                        let value = match kind {
                            0 => None,    // idle: no packets at all
                            1 => Some(0), // open, but nothing plays
                            _ => Some(*level),
                        };
                        moment[output] = value;
                        if let Some(value) = value {
                            let start = now as f64 / 100.0;
                            let jitter = random(1000) as f64 / 1e6;
                            events.push((start + 0.01 + delay + jitter, output, start, value));
                        }
                    }
                    slot += length;
                }
            }
            events.sort_by(|one, other| one.0.total_cmp(&other.0));
            let mut bench = Bench::with(&["a", "b", "c"]);
            let mut joined = vec![[false; 3]; SLOTS];
            for (arrival, output, start, value) in events {
                let samples = [value; 480];
                let packet = Packet {
                    arrival,
                    ..packet(start, &samples)
                };
                bench.push(LEVELS[output].0, &packet);
                let now = bench.mixer.outputs[LEVELS[output].0].joined.is_some();
                joined[(start * 100.0).round() as usize][output] = now;
            }
            bench.take(SLOTS as f64 / 100.0, true);
            for slot in 0..SLOTS {
                // Away from the edges, which move by less than a packet.
                let heard = bench.at(slot as f64 / 100.0 + 0.005) / 1000;
                for (output, (name, level)) in LEVELS.iter().enumerate() {
                    let plays = |slot: usize| played[slot][output] == Some(*level);
                    let recorded = heard & (level / 1000) != 0;
                    let mut near = slot.saturating_sub(1)..(slot + 2).min(SLOTS);
                    assert!(
                        !recorded || near.any(plays),
                        "seed {seed}: {name} at {slot} never played"
                    );
                    // The first moments after a stop may come too late.
                    let steady = slot >= 5 && (slot - 5..=slot).all(plays);
                    if steady && joined[slot][output] && joined[slot - 1][output] {
                        assert!(recorded, "seed {seed}: {name} is missing at {slot}");
                    }
                    expected += u32::from(plays(slot));
                    heard_of_them += u32::from(plays(slot) && recorded);
                }
            }
        }
        // A steady tone cannot be told from a copy while another one plays, so
        // not every tone joins at once; real sound rises and falls.
        let share = f64::from(heard_of_them) / f64::from(expected);
        assert!(share > 0.85, "only {share} of the sound was recorded");
    }

    #[test]
    fn a_sum_that_is_too_loud_is_clipped() {
        let mut mixer = Mixer::default();
        mixer.mix(0, &[30_000, -30_000]);
        mixer.mix(0, &[30_000, -30_000]);
        assert_eq!(mixer.take(0.0, true)[0].samples, [32_767, -32_768]);
    }
}
