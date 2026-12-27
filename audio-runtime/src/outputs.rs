//! System sound: every output that plays, captured for one recording.
//!
//! The recording begins with one output. With `follow` a watcher also captures
//! the Windows default output as soon as it changes and any other output as
//! soon as something plays there; `mixer` makes one track of them. Without
//! `follow` only the chosen output is recorded. Either way an output that
//! failed is opened again when it is back, and the recording goes on meanwhile.

use std::collections::BTreeMap;
use std::sync::{Arc, Mutex, mpsc};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

use crate::Shared;
use crate::capture::{Capture, Sink};
use crate::mixer::{Mixer, Packet};
use crate::queue::WriterSender;

const LABEL: &str = "them";
/// How often the watcher looks at the meters and writes the silence of idle
/// outputs. Windows reports device changes by itself; the list is read again
/// after `LIST_SECONDS` in case a notification went missing.
const TICK: Duration = Duration::from_millis(100);
const LIST_SECONDS: f64 = 5.0;
/// Meter reading that makes another output worth capturing, about -60 dBFS.
const PLAYS: f32 = 0.001;
/// Pause before an output that failed is opened again, doubled every time.
const RETRY_SECONDS: f64 = 0.5;
const RETRY_MAX_SECONDS: f64 = 30.0;
/// An output that worked this long starts with the short pause again.
const PROVEN_SECONDS: f64 = 10.0;
/// The user is told when no output could be captured for this long.
const SILENT_SECONDS: f64 = 3.0;

/// The track all outputs write to.
pub struct SystemTrack {
    mixer: Mutex<Mixer>,
    shared: Arc<Mutex<Shared>>,
    sender: WriterSender,
}

impl SystemTrack {
    pub fn new(shared: Arc<Mutex<Shared>>, sender: WriterSender) -> Self {
        Self {
            mixer: Mutex::default(),
            shared,
            sender,
        }
    }

    pub fn add(&self, output: &str) {
        self.mixer.lock().unwrap().add(output);
    }

    fn remove(&self, output: &str) {
        self.mixer.lock().unwrap().remove(output);
    }

    /// Returns whether the recording still takes sound.
    pub fn push(&self, output: &str, packet: &Packet) -> bool {
        let mut mixer = self.mixer.lock().unwrap();
        mixer.push(output, packet);
        self.write(&mut mixer, packet.arrival, false)
    }

    /// Writes what is certain by `now`; everything that is there on `finish`.
    pub fn write_until(&self, now: f64, finish: bool) -> bool {
        self.write(&mut self.mixer.lock().unwrap(), now, finish)
    }

    // The mixer stays locked, so blocks reach the writer in their order.
    fn write(&self, mixer: &mut Mixer, now: f64, finish: bool) -> bool {
        mixer
            .take(now, finish)
            .into_iter()
            .all(|block| crate::submit(&self.shared, &self.sender, block))
    }

    fn report(&self, error: Option<&str>) {
        let mut shared = self.shared.lock().unwrap();
        match error {
            Some(error) => shared.fail_stream(LABEL, error.into()),
            None => {
                shared.stream_errors.remove(LABEL);
            }
        }
    }
}

/// What the watcher needs from Windows; tests put a scripted one in its place.
trait Audio {
    type Stream;
    /// The active outputs and the Windows default among them.
    fn list(&mut self) -> Result<(Vec<String>, Option<String>), String>;
    fn peak(&mut self, id: &str) -> f32;
    fn open(&mut self, id: &str) -> Result<Self::Stream, String>;
    fn failure(&mut self, stream: &Self::Stream) -> Option<String>;
}

struct Watcher<A: Audio> {
    audio: A,
    track: Arc<SystemTrack>,
    follow: bool,
    chosen: String,
    /// Captured outputs and when they were opened.
    streams: BTreeMap<String, (A::Stream, f64)>,
    /// Outputs that failed: when to try again and the pause before that.
    refused: BTreeMap<String, (f64, f64)>,
    present: Vec<String>,
    default: Option<String>,
    listed: f64,
    /// Since when no output is captured, and whether the user was told.
    deaf: Option<(f64, bool)>,
}

impl<A: Audio> Watcher<A> {
    fn new(
        audio: A,
        track: Arc<SystemTrack>,
        chosen: String,
        stream: A::Stream,
        follow: bool,
    ) -> Self {
        Self {
            audio,
            track,
            follow,
            streams: BTreeMap::from([(chosen.clone(), (stream, 0.0))]),
            present: vec![chosen.clone()],
            chosen,
            refused: BTreeMap::new(),
            default: None,
            listed: f64::NEG_INFINITY,
            deaf: None,
        }
    }

    fn refuse(&mut self, id: &str, now: f64) {
        let pause = self.refused.get(id).map_or(RETRY_SECONDS, |(_, pause)| {
            (pause * 2.0).min(RETRY_MAX_SECONDS)
        });
        self.refused.insert(id.into(), (now + pause, pause));
    }

    /// One look at the outputs. `changed`: Windows reported a device change.
    fn step(&mut self, now: f64, changed: bool) {
        let mut stale = changed || now - self.listed >= LIST_SECONDS;
        let failed: Vec<(String, String)> = self
            .streams
            .iter()
            .filter_map(|(id, (stream, _))| Some((id.clone(), self.audio.failure(stream)?)))
            .collect();
        for (id, error) in failed {
            eprintln!("system sound: an output stopped: {error}");
            let opened = self.streams.remove(&id).map_or(now, |(_, opened)| opened);
            self.track.remove(&id);
            if now - opened >= PROVEN_SECONDS {
                self.refused.remove(&id);
            }
            self.refuse(&id, now);
            stale = true;
        }
        if changed {
            // Something was plugged in or switched: no reason to wait.
            for (until, _) in self.refused.values_mut() {
                *until = now;
            }
        }
        if stale {
            self.listed = now;
            match self.audio.list() {
                Ok((present, default)) => (self.present, self.default) = (present, default),
                Err(error) => eprintln!("system sound: outputs unknown: {error}"),
            }
        }
        for id in self.wanted(now) {
            self.track.add(&id);
            match self.audio.open(&id) {
                Ok(stream) => {
                    self.streams.insert(id, (stream, now));
                }
                Err(error) => {
                    self.track.remove(&id);
                    self.refuse(&id, now);
                    eprintln!("system sound: an output did not open: {error}");
                }
            }
        }
        self.tell(now);
        self.name_outputs();
    }

    /// Lets the app show which outputs are recorded.
    fn name_outputs(&self) {
        let mut shared = self.track.shared.lock().unwrap();
        if !self.streams.keys().eq(shared.outputs.iter()) {
            shared.outputs = self.streams.keys().cloned().collect();
        }
    }

    /// Outputs to open now.
    fn wanted(&mut self, now: f64) -> Vec<String> {
        let mut wanted = Vec::new();
        for id in self.present.clone() {
            let waits = self.refused.get(&id).is_some_and(|(until, _)| now < *until);
            if waits || self.streams.contains_key(&id) {
                continue;
            }
            let needed = if self.follow {
                self.default.as_ref() == Some(&id) || self.audio.peak(&id) >= PLAYS
            } else {
                id == self.chosen
            };
            if needed {
                wanted.push(id);
            }
        }
        wanted
    }

    fn tell(&mut self, now: f64) {
        if !self.streams.is_empty() {
            if let Some((_, true)) = self.deaf.take() {
                self.track.report(None);
            }
            return;
        }
        let (since, told) = *self.deaf.get_or_insert((now, false));
        if !told && now - since >= SILENT_SECONDS {
            self.track
                .report(Some("no output to record system sound from"));
            self.deaf = Some((since, true));
        }
    }
}

enum Wake {
    Changed,
    Stop,
}

pub struct SystemSound {
    pub track: Arc<SystemTrack>,
    first: Option<(String, Capture)>,
    follow: bool,
    watcher: Option<(mpsc::SyncSender<Wake>, JoinHandle<()>)>,
}

impl SystemSound {
    /// Opens the output the recording begins with; it must work.
    pub fn open(
        id: &str,
        follow: bool,
        shared: Arc<Mutex<Shared>>,
        sender: WriterSender,
    ) -> Result<Self, String> {
        let track = Arc::new(SystemTrack::new(shared.clone(), sender));
        track.add(id);
        shared.lock().unwrap().outputs = vec![id.into()];
        let capture = Capture::open(id, LABEL, false, shared, Sink::Outputs(track.clone()))?;
        Ok(Self {
            track,
            first: Some((id.into(), capture)),
            follow,
            watcher: None,
        })
    }

    pub fn activate(&mut self) -> Result<(), String> {
        let Some((id, capture)) = self.first.take() else {
            return Ok(());
        };
        capture.activate();
        let (track, follow) = (self.track.clone(), self.follow);
        let (sender, receiver) = mpsc::sync_channel(8);
        let wake = sender.clone();
        let thread = thread::Builder::new()
            .name("system-sound".into())
            .spawn(move || platform::watch(&track, id, capture, follow, wake, &receiver))
            .map_err(|error| error.to_string())?;
        self.watcher = Some((sender, thread));
        Ok(())
    }

    /// Closes every output; what they delivered stays in the track.
    pub fn close(&mut self) {
        if let Some((_, capture)) = self.first.take() {
            capture.close();
        }
        if let Some((wake, thread)) = self.watcher.take() {
            let _ = wake.send(Wake::Stop);
            let _ = thread.join();
        }
    }
}

/// The watcher's own time and the recording's: the first goes on during Pause.
fn run<A: Audio>(watcher: &mut Watcher<A>, receiver: &mpsc::Receiver<Wake>) {
    let started = Instant::now();
    loop {
        let mut changed = false;
        match receiver.recv_timeout(TICK) {
            Ok(Wake::Changed) => {
                // One change arrives as several notifications.
                while let Ok(more) = receiver.try_recv() {
                    if matches!(more, Wake::Stop) {
                        return;
                    }
                }
                changed = true;
            }
            Err(mpsc::RecvTimeoutError::Timeout) => {}
            Ok(Wake::Stop) | Err(mpsc::RecvTimeoutError::Disconnected) => return,
        }
        watcher.step(started.elapsed().as_secs_f64(), changed);
        let elapsed = watcher.track.shared.lock().unwrap().clock.elapsed();
        watcher.track.write_until(elapsed, false);
    }
}

#[cfg(windows)]
mod platform {
    use super::*;
    use crate::capture::Com;
    use wasapi::{AudioMeterInformation, DeviceEnumerator, DeviceEventCallbacks, Direction, Role};

    struct Windows {
        enumerator: DeviceEnumerator,
        meters: BTreeMap<String, AudioMeterInformation>,
        track: Arc<SystemTrack>,
        /// Outputs opened after the first one; their number names them in the
        /// log and in the diagnostics ("them+1").
        opened: u32,
    }

    impl Audio for Windows {
        type Stream = Capture;

        fn list(&mut self) -> Result<(Vec<String>, Option<String>), String> {
            self.meters.clear();
            let outputs = self
                .enumerator
                .get_device_collection(Direction::Render)
                .map_err(|error| error.to_string())?;
            let present = outputs
                .into_iter()
                .filter_map(|device| device.ok()?.get_id().ok())
                .collect();
            let default = self
                .enumerator
                .get_default_device(Direction::Render)
                .and_then(|device| device.get_id())
                .ok();
            Ok((present, default))
        }

        fn peak(&mut self, id: &str) -> f32 {
            if !self.meters.contains_key(id) {
                let meter = self
                    .enumerator
                    .get_device(id)
                    .and_then(|device| device.get_audiometerinformation());
                match meter {
                    Ok(meter) => self.meters.insert(id.into(), meter),
                    Err(_) => return 0.0,
                };
            }
            self.meters[id].get_peak_value().unwrap_or(0.0)
        }

        fn open(&mut self, id: &str) -> Result<Capture, String> {
            let name = self
                .enumerator
                .get_device(id)
                .and_then(|device| device.get_friendlyname())
                .unwrap_or_else(|_| id.into());
            let capture = Capture::open(
                id,
                &format!("{LABEL}+{}", self.opened + 1),
                false,
                self.track.shared.clone(),
                Sink::Outputs(self.track.clone()),
            )
            .map_err(|error| format!("{name}: {error}"))?;
            capture.activate();
            self.opened += 1;
            eprintln!("system sound: also recording {name}");
            Ok(capture)
        }

        fn failure(&mut self, stream: &Capture) -> Option<String> {
            stream.failure()
        }
    }

    pub fn watch(
        track: &Arc<SystemTrack>,
        id: String,
        capture: Capture,
        follow: bool,
        wake: mpsc::SyncSender<Wake>,
        receiver: &mpsc::Receiver<Wake>,
    ) {
        let started = Com::new().and_then(|com| {
            let enumerator = DeviceEnumerator::new().map_err(|error| error.to_string())?;
            Ok((com, enumerator))
        });
        let (_com, enumerator) = match started {
            Ok(started) => started,
            Err(error) => {
                eprintln!("system sound: outputs cannot be watched: {error}");
                // The first output goes on; only its idle silence is written here.
                while let Err(mpsc::RecvTimeoutError::Timeout) = receiver.recv_timeout(TICK) {
                    let elapsed = track.shared.lock().unwrap().clock.elapsed();
                    track.write_until(elapsed, false);
                }
                capture.close();
                return;
            }
        };
        // Called on a thread of the audio system: pass the news on and return.
        let mut callbacks = DeviceEventCallbacks::new();
        let changed = wake.clone();
        callbacks.set_device_state_callback(move |_, _| {
            let _ = changed.try_send(Wake::Changed);
        });
        callbacks.set_default_device_callback(move |direction, role, _| {
            if direction == Direction::Render && role == Role::Console {
                let _ = wake.try_send(Wake::Changed);
            }
        });
        let registered = enumerator.register_notification_callback(callbacks);
        if let Err(error) = &registered {
            eprintln!("system sound: device changes are only polled: {error}");
        }
        let audio = Windows {
            enumerator,
            meters: BTreeMap::new(),
            track: track.clone(),
            opened: 0,
        };
        let mut watcher = Watcher::new(audio, track.clone(), id, capture, follow);
        run(&mut watcher, receiver);
        drop(registered);
        for (_, (capture, _)) in std::mem::take(&mut watcher.streams) {
            capture.close();
        }
    }
}

#[cfg(not(windows))]
mod platform {
    use super::*;
    pub fn watch(
        _: &Arc<SystemTrack>,
        _: String,
        _: Capture,
        _: bool,
        _: mpsc::SyncSender<Wake>,
        _: &mpsc::Receiver<Wake>,
    ) {
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::queue::{WriterMessage, WriterReceiver, writer_queue};
    use std::cell::RefCell;
    use std::collections::BTreeSet;
    use std::rc::Rc;

    #[derive(Default)]
    struct Desk {
        present: Vec<String>,
        default: Option<String>,
        peaks: BTreeMap<String, f32>,
        /// Outputs that cannot be opened, and running ones that broke.
        closed: BTreeSet<String>,
        broken: BTreeSet<String>,
        opened: Vec<String>,
        metered: BTreeSet<String>,
    }

    struct Fake(Rc<RefCell<Desk>>);

    impl Audio for Fake {
        type Stream = String;
        fn list(&mut self) -> Result<(Vec<String>, Option<String>), String> {
            let desk = self.0.borrow();
            Ok((desk.present.clone(), desk.default.clone()))
        }
        fn peak(&mut self, id: &str) -> f32 {
            let mut desk = self.0.borrow_mut();
            desk.metered.insert(id.into());
            desk.peaks.get(id).copied().unwrap_or(0.0)
        }
        fn open(&mut self, id: &str) -> Result<String, String> {
            let mut desk = self.0.borrow_mut();
            desk.opened.push(id.into());
            if desk.closed.contains(id) {
                return Err("in use".into());
            }
            desk.broken.remove(id);
            Ok(id.into())
        }
        fn failure(&mut self, stream: &String) -> Option<String> {
            let broken = self.0.borrow().broken.contains(stream);
            broken.then(|| "device invalidated".into())
        }
    }

    struct Bench {
        desk: Rc<RefCell<Desk>>,
        shared: Arc<Mutex<Shared>>,
        watcher: Watcher<Fake>,
        now: f64,
        receiver: WriterReceiver,
    }

    impl Bench {
        /// A recording that began on the speakers, the default output.
        fn new(follow: bool) -> Self {
            let shared = Arc::new(Mutex::new(crate::tests::shared_with(&["me", "them"])));
            let (sender, receiver) = writer_queue(1_000_000);
            let track = Arc::new(SystemTrack::new(shared.clone(), sender));
            track.add("speakers");
            let desk = Rc::new(RefCell::new(Desk::default()));
            let fake = Fake(desk.clone());
            let watcher = Watcher::new(fake, track, "speakers".into(), "speakers".into(), follow);
            let mut bench = Self {
                desk,
                shared,
                watcher,
                now: 0.0,
                receiver,
            };
            bench.plug(&["speakers"], "speakers");
            bench.tick(1);
            bench
        }

        fn plug(&mut self, present: &[&str], default: &str) {
            let mut desk = self.desk.borrow_mut();
            desk.present = present.iter().map(|id| id.to_string()).collect();
            desk.default = Some(default.into());
        }

        fn changed(&mut self) {
            self.now += 0.1;
            self.watcher.step(self.now, true);
        }

        fn tick(&mut self, count: usize) {
            for _ in 0..count {
                self.now += 0.1;
                self.watcher.step(self.now, false);
            }
        }

        /// Sound of 10-ms packets from `start` on, written up to its end.
        fn play(&self, id: &str, start: f64, packets: usize, value: i16) {
            for index in 0..packets {
                let start = start + index as f64 / 100.0;
                let packet = Packet {
                    start: Some(start),
                    arrival: start + 0.01,
                    missing: 0.0,
                    unread: 0.0,
                    samples: &[value; 480],
                };
                assert!(self.watcher.track.push(id, &packet));
            }
            let end = start + packets as f64 / 100.0;
            assert!(self.watcher.track.write_until(end, true));
        }

        fn written(&self) -> Vec<i16> {
            let mut track = Vec::new();
            while let Ok(WriterMessage::Audio(block)) = self.receiver.recv_timeout(Duration::ZERO) {
                track.extend(block.samples);
            }
            track
        }

        fn opened(&self) -> Vec<String> {
            self.desk.borrow().opened.clone()
        }

        fn recorded(&self) -> Vec<&str> {
            self.watcher.streams.keys().map(String::as_str).collect()
        }

        fn warning(&self) -> Option<String> {
            self.shared
                .lock()
                .unwrap()
                .stream_errors
                .get(LABEL)
                .cloned()
        }
    }

    #[test]
    fn a_new_default_output_is_captured_at_once_and_the_old_one_stays() {
        let mut bench = Bench::new(true);
        bench.plug(&["speakers", "headset"], "headset");
        bench.changed();
        assert_eq!(bench.recorded(), ["headset", "speakers"]);
        // Without a notification the list is still read every few seconds.
        bench.plug(&["speakers", "headset", "dock"], "dock");
        bench.tick(52);
        assert_eq!(bench.recorded(), ["dock", "headset", "speakers"]);
        assert_eq!(bench.opened(), ["headset", "dock"]);
    }

    #[test]
    fn another_output_is_captured_only_while_it_plays() {
        let mut bench = Bench::new(true);
        bench.plug(&["speakers", "hdmi"], "speakers");
        bench.changed();
        bench.tick(20);
        assert_eq!(bench.recorded(), ["speakers"]);
        bench.desk.borrow_mut().peaks.insert("hdmi".into(), 0.2);
        bench.tick(1);
        assert_eq!(bench.recorded(), ["hdmi", "speakers"]);
        // Reading a meter costs a call to the audio service: never for a
        // captured output, whose sound is here anyway.
        assert!(!bench.desk.borrow().metered.contains("speakers"));
    }

    #[test]
    fn a_chosen_output_is_the_only_one_that_is_recorded() {
        let mut bench = Bench::new(false);
        bench.plug(&["speakers", "headset"], "headset");
        bench.desk.borrow_mut().peaks.insert("headset".into(), 0.9);
        bench.changed();
        bench.tick(60);
        assert_eq!(bench.recorded(), ["speakers"]);
        // Unplugged and back: it is recorded again, still nothing else is.
        bench.desk.borrow_mut().broken.insert("speakers".into());
        bench.plug(&["headset"], "headset");
        bench.changed();
        bench.tick(60);
        assert!(bench.recorded().is_empty());
        bench.plug(&["speakers", "headset"], "speakers");
        bench.changed();
        assert_eq!(bench.recorded(), ["speakers"]);
        assert_eq!(bench.opened(), ["speakers"]);
    }

    #[test]
    fn an_unplugged_headset_gives_way_to_the_speakers() {
        let mut bench = Bench::new(true);
        bench.plug(&["speakers", "headset"], "headset");
        bench.changed();
        bench.desk.borrow_mut().broken.insert("headset".into());
        bench.plug(&["speakers"], "speakers");
        bench.changed();
        assert_eq!(bench.recorded(), ["speakers"]);
        assert_eq!(bench.warning(), None);
        // Plugged in again it is captured again, without waiting.
        bench.plug(&["speakers", "headset"], "headset");
        bench.changed();
        assert_eq!(bench.recorded(), ["headset", "speakers"]);
    }

    #[test]
    fn what_replaces_a_lost_output_is_recorded_from_its_first_sound() {
        let mut bench = Bench::new(true);
        bench.play("speakers", 0.0, 10, 1000);
        bench.desk.borrow_mut().broken.insert("speakers".into());
        bench.plug(&["headset"], "headset");
        bench.changed();
        // Shorter than a newcomer next to a working output would need.
        bench.play("headset", 0.2, 5, 2000);
        let track = bench.written();
        assert_eq!(track[4_799], 1000);
        assert_eq!(track[4_800..9_600], [0; 4_800]);
        assert_eq!(track[9_600..], [2000; 2_400]);
    }

    #[test]
    fn an_output_that_does_not_open_is_tried_less_and_less_often() {
        let mut bench = Bench::new(true);
        bench.desk.borrow_mut().closed.insert("headset".into());
        bench.plug(&["speakers", "headset"], "headset");
        bench.changed();
        bench.tick(300);
        // After 0.5, 1, 2, 4, 8 and 16 seconds instead of 300 times.
        assert_eq!(bench.opened().len(), 6);
        bench.desk.borrow_mut().closed.clear();
        bench.changed();
        assert_eq!(bench.recorded(), ["headset", "speakers"]);
    }

    #[test]
    fn a_stream_that_breaks_after_long_work_is_reopened_quickly() {
        let mut bench = Bench::new(true);
        for _ in 0..5 {
            bench.tick(150);
            bench.desk.borrow_mut().broken.insert("speakers".into());
            bench.tick(7);
            assert_eq!(bench.recorded(), ["speakers"]);
        }
        assert_eq!(bench.opened().len(), 5);
    }

    #[test]
    fn the_user_is_told_only_while_nothing_can_be_captured() {
        let mut bench = Bench::new(true);
        bench.desk.borrow_mut().broken.insert("speakers".into());
        bench.plug(&[], "none");
        bench.changed();
        bench.tick(20);
        assert_eq!(bench.warning(), None);
        assert!(bench.shared.lock().unwrap().outputs.is_empty());
        bench.tick(20);
        assert!(bench.warning().unwrap().contains("no output"));
        // The microphone goes on, and so does the track of silence.
        assert!(bench.shared.lock().unwrap().capture_error.is_none());
        bench.plug(&["headset"], "headset");
        bench.changed();
        assert_eq!(bench.warning(), None);
        assert_eq!(bench.recorded(), ["headset"]);
        assert_eq!(bench.shared.lock().unwrap().outputs, ["headset"]);
    }

    #[test]
    fn the_watcher_writes_silence_and_stops_when_it_is_told_to() {
        let mut bench = Bench::new(true);
        let (sender, receiver) = mpsc::sync_channel(8);
        sender.send(Wake::Changed).unwrap();
        let stopper = thread::spawn(move || {
            thread::sleep(Duration::from_millis(900));
            sender.send(Wake::Stop).unwrap();
        });
        let started = Instant::now();
        run(&mut bench.watcher, &receiver);
        assert!(started.elapsed() < Duration::from_secs(3));
        stopper.join().unwrap();
        // Nothing played for 0.9 s: all but the last half second is certain.
        let track = bench.written();
        assert!(track.iter().all(|&sample| sample == 0));
        assert!(
            (10_000..30_000).contains(&track.len()),
            "{} frames",
            track.len()
        );
    }
}
