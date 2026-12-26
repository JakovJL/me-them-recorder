use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex, mpsc};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

use serde_json::Value;

use crate::Shared;
use crate::outputs::SystemTrack;
use crate::queue::WriterSender;
use crate::timeline::State;

/// Where the sound of a device goes. The microphone writes a track of its
/// own; the outputs share one, and only their watcher knows whether a failed
/// output leaves the recording without system sound.
pub enum Sink {
    Track(WriterSender),
    Outputs(Arc<SystemTrack>),
}

pub struct Capture {
    stop: Arc<AtomicBool>,
    gate: Arc<Gate>,
    failure: Arc<Mutex<Option<String>>>,
    report: Report,
    thread: Option<JoinHandle<()>>,
}

type Report = Arc<dyn Fn(&str) + Send + Sync>;

/// How far the sound of an open device gets.
#[derive(Default)]
struct Gate {
    /// The device runs, but nothing is recorded yet.
    warming: AtomicBool,
    /// It delivered something other than digital silence.
    heard: AtomicBool,
    /// Its sound is recorded.
    armed: AtomicBool,
    /// Where the track of a microphone ends: written by the stream it
    /// replaced, then by this one.
    end: Mutex<Option<f64>>,
}

/// How long a device may take to open.
const OPENING: Duration = Duration::from_secs(5);
/// How long a microphone may stay digitally silent before it takes over anyway.
const WARM_UP: Duration = Duration::from_secs(1);
/// Digital silence may carry a dithered last bit of 16.
const LAST_BIT: f32 = 1.5 / 32768.0;

/// Waits until the device is open. The flag of an error tells whether its
/// thread still hangs in a driver, where nobody may wait for it.
fn wait_until_open(
    ready: &mpsc::Receiver<Result<(), String>>,
    given_up: impl Fn() -> bool,
) -> Result<(), (String, bool)> {
    let started = Instant::now();
    loop {
        match ready.recv_timeout(Duration::from_millis(100)) {
            Ok(result) => return result.map_err(|error| (error, false)),
            Err(mpsc::RecvTimeoutError::Disconnected) => {
                return Err(("the capture thread ended".into(), false));
            }
            Err(mpsc::RecvTimeoutError::Timeout) => {}
        }
        if given_up() || started.elapsed() >= OPENING {
            return Err(("the device did not open in time".into(), true));
        }
    }
}

impl Capture {
    pub fn activate(&self) {
        // Under the lock: a device that failed before this moment is reported
        // here, a later failure by its thread.
        let failure = self.failure.lock().unwrap();
        self.gate.armed.store(true, Ordering::Release);
        if let Some(error) = &*failure {
            (self.report)(error);
        }
    }

    /// Goes on where the previous stream of the track ended.
    pub fn activate_after(&self, end: Option<f64>) {
        *self.gate.end.lock().unwrap() = end;
        self.activate();
    }

    /// Runs the device without recording it until it hears something. A
    /// microphone that was idle or in another processing mode starts with half
    /// a second of digital silence; the stream it replaces goes on meanwhile.
    pub fn warm_up(&self) -> Result<(), String> {
        self.gate.warming.store(true, Ordering::Release);
        let started = Instant::now();
        while !self.gate.heard.load(Ordering::Acquire) && started.elapsed() < WARM_UP {
            if let Some(error) = self.failure() {
                return Err(error);
            }
            thread::sleep(Duration::from_millis(2));
        }
        Ok(())
    }

    /// Ends the stream and tells where the track of a microphone ends.
    pub fn close(mut self) -> Option<f64> {
        self.stop.store(true, Ordering::Release);
        if let Some(thread) = self.thread.take() {
            let _ = thread.join();
        }
        *self.gate.end.lock().unwrap()
    }

    /// Why the stream ended, if it did.
    pub fn failure(&self) -> Option<String> {
        self.failure.lock().unwrap().clone()
    }

    /// `raw` asks Windows for a raw stream that skips the endpoint's optional
    /// effects (APOs). If Windows refuses the option the stream fails to open;
    /// the logged effects line shows whether it took effect.
    pub fn open(
        id: &str,
        label: &str,
        raw: bool,
        shared: Arc<Mutex<Shared>>,
        sink: Sink,
    ) -> Result<Self, String> {
        let stop = Arc::new(AtomicBool::new(false));
        let local_stop = stop.clone();
        let gate = Arc::new(Gate::default());
        let local_gate = gate.clone();
        let failure = Arc::new(Mutex::new(None));
        let local_failure = failure.clone();
        let clock = shared.clone();
        let id = id.to_string();
        let label = label.to_string();
        let report: Report = {
            let (shared, label) = (shared.clone(), label.clone());
            // The other stream keeps recording; the whole capture fails only
            // when no stream is left. An output's watcher asks for `failure`.
            let own_track = matches!(sink, Sink::Track(_));
            Arc::new(move |error: &str| {
                eprintln!("WASAPI {label} stopped: {error}");
                if own_track {
                    shared.lock().unwrap().fail_stream(&label, error.into());
                }
            })
        };
        let local_report = report.clone();
        let (ready_sender, ready_receiver) = mpsc::sync_channel(1);
        let thread = thread::Builder::new()
            .name(format!("wasapi-{label}"))
            .spawn(move || {
                if let Err(error) = platform::record(
                    &id,
                    &label,
                    raw,
                    &shared,
                    &sink,
                    &local_stop,
                    &local_gate,
                    &ready_sender,
                ) {
                    let _ = ready_sender.try_send(Err(error.clone()));
                    let mut failure = local_failure.lock().unwrap();
                    if local_gate.armed.load(Ordering::Acquire) {
                        local_report(&error);
                    }
                    *failure = Some(error);
                }
            })
            .map_err(|error| error.to_string())?;
        let capture = Self {
            stop,
            gate,
            failure,
            report,
            thread: Some(thread),
        };
        let stopped = || clock.lock().unwrap().clock.state == State::Stopped;
        match wait_until_open(&ready_receiver, stopped) {
            Ok(()) => Ok(capture),
            Err((error, hangs)) => {
                if hangs {
                    // It ends by itself when the driver lets it go.
                    capture.stop.store(true, Ordering::Release);
                } else {
                    capture.close();
                }
                Err(error)
            }
        }
    }
}

pub fn devices() -> Result<Value, String> {
    platform::devices()
}

#[cfg(not(windows))]
pub use platform::stamp;
#[cfg(windows)]
pub use platform::{Com, stamp};

#[cfg(windows)]
mod platform {
    use super::*;
    use crate::mixer::Packet;
    use crate::spool::{Block, RATE};
    use crate::timeline::{DeviceDiagnostics, Resampler, StreamClock};
    use serde_json::json;
    use std::ffi::c_void;
    use wasapi::{
        AudioClient, AudioClientProperties, DeviceEnumerator, Direction, SampleType, StreamMode,
        StreamOption, WaveFormat,
    };

    /// The effects Windows applies to this stream, for the log: GUID and
    /// state (1 = on, 0 = off) of each. Needs Windows 11; older systems and
    /// drivers without the manager say so instead of failing the stream.
    fn effects_summary(client: &AudioClient) -> String {
        let effects = client
            .get_audio_effects_manager()
            .and_then(|manager| manager.get_audio_effects());
        match effects {
            Ok(Some(effects)) => effects
                .iter()
                .map(|effect| {
                    format!(
                        "{:?} state={} settable={}",
                        effect.id,
                        effect.state.0,
                        effect.canSetState.as_bool()
                    )
                })
                .collect::<Vec<_>>()
                .join("; "),
            Ok(None) => "none".into(),
            Err(error) => format!("unavailable ({error})"),
        }
    }

    #[link(name = "avrt")]
    unsafe extern "system" {
        fn AvSetMmThreadCharacteristicsW(task: *const u16, index: *mut u32) -> *mut c_void;
        fn AvRevertMmThreadCharacteristics(handle: *mut c_void) -> i32;
    }

    #[link(name = "kernel32")]
    unsafe extern "system" {
        fn QueryPerformanceCounter(count: *mut i64) -> i32;
        fn QueryPerformanceFrequency(frequency: *mut i64) -> i32;
    }

    /// The performance counter in 100-ns units, the scale of WASAPI's stamps.
    pub fn stamp() -> u64 {
        let (mut count, mut frequency) = (0_i64, 0_i64);
        // SAFETY: both pointers are valid for the call; the calls cannot fail
        // on any Windows version this program runs on.
        unsafe {
            QueryPerformanceCounter(&mut count);
            QueryPerformanceFrequency(&mut frequency);
        }
        (i128::from(count) * 10_000_000 / i128::from(frequency.max(1))) as u64
    }

    struct AudioPriority(*mut c_void);
    impl AudioPriority {
        fn new() -> Self {
            let task: Vec<u16> = "Audio".encode_utf16().chain(Some(0)).collect();
            let mut index = 0;
            // SAFETY: the UTF-16 task name is terminated and both pointers
            // remain valid for this synchronous Windows call.
            let handle = unsafe { AvSetMmThreadCharacteristicsW(task.as_ptr(), &mut index) };
            if handle.is_null() {
                eprintln!("audio runtime: MMCSS Audio scheduling unavailable");
            }
            Self(handle)
        }
    }
    impl Drop for AudioPriority {
        fn drop(&mut self) {
            if !self.0.is_null() {
                // SAFETY: this is the live registration returned on this
                // thread above; it is reverted once, before the thread exits.
                unsafe {
                    AvRevertMmThreadCharacteristics(self.0);
                }
            }
        }
    }

    pub struct Com;
    impl Com {
        pub fn new() -> Result<Self, String> {
            wasapi::initialize_mta()
                .ok()
                .map_err(|error| error.to_string())?;
            Ok(Self)
        }
    }
    impl Drop for Com {
        fn drop(&mut self) {
            // SAFETY: this guard balances one successful initialize_mta on this
            // thread, after all audio interfaces created in its scope drop.
            unsafe {
                wasapi::deinitialize();
            }
        }
    }

    pub fn devices() -> Result<Value, String> {
        let _com = Com::new()?;
        let enumerator = DeviceEnumerator::new().map_err(|error| error.to_string())?;
        let mut result = Vec::new();
        for (direction, kind) in [(Direction::Capture, "me"), (Direction::Render, "them")] {
            let default = enumerator
                .get_default_device(direction)
                .ok()
                .and_then(|device| device.get_id().ok());
            let collection = enumerator
                .get_device_collection(direction)
                .map_err(|error| error.to_string())?;
            for device in &collection {
                let device = device.map_err(|error| error.to_string())?;
                let id = device.get_id().map_err(|error| error.to_string())?;
                let name = device
                    .get_friendlyname()
                    .map_err(|error| error.to_string())?;
                result.push(json!({"id": id, "name": name, "stream": kind, "default": default.as_ref() == Some(&id)}));
            }
        }
        Ok(json!({"devices": result}))
    }

    // The complete wiring of one capture thread, passed from one call site.
    #[allow(clippy::too_many_arguments)]
    pub fn record(
        id: &str,
        label: &str,
        raw: bool,
        shared: &Arc<Mutex<Shared>>,
        sink: &Sink,
        stop: &Arc<AtomicBool>,
        gate: &Gate,
        ready: &mpsc::SyncSender<Result<(), String>>,
    ) -> Result<(), String> {
        let _com = Com::new()?;
        let _priority = AudioPriority::new();
        let enumerator = DeviceEnumerator::new().map_err(|error| error.to_string())?;
        let device = enumerator
            .get_device(id)
            .map_err(|error| error.to_string())?;
        let mut client = device
            .get_iaudioclient()
            .map_err(|error| error.to_string())?;
        let mix = client.get_mixformat().map_err(|error| error.to_string())?;
        let source_rate = mix.get_samplespersec();
        let channels = mix.get_nchannels() as usize;
        if channels == 0 || channels > 32 || source_rate == 0 || source_rate > 384000 {
            return Err("unsupported device mix format".into());
        }
        let format = WaveFormat::new(
            32,
            32,
            SampleType::Float,
            source_rate as usize,
            channels,
            None,
        );
        if raw {
            // Must precede Initialize. A raw stream still carries the
            // endpoint's always-on processing, but none of its optional APOs.
            client
                .set_properties(AudioClientProperties::new().set_option(StreamOption::Raw))
                .map_err(|error| format!("raw stream unavailable: {error}"))?;
        }
        client
            .initialize_client(
                &format,
                Direction::Capture,
                StreamMode::EventsShared {
                    autoconvert: true,
                    // A shared buffer is headroom, not the read cadence: drain
                    // every event, retaining audio across ordinary scheduler stalls.
                    buffer_duration_hns: 2000000,
                },
                None,
            )
            .map_err(|error| error.to_string())?;
        let event = client
            .set_get_eventhandle()
            .map_err(|error| error.to_string())?;
        let frames = client
            .get_buffer_size()
            .map_err(|error| error.to_string())? as usize;
        if frames > source_rate as usize {
            return Err("device capture buffer exceeds one second".into());
        }
        eprintln!(
            "WASAPI {label}: source_rate={source_rate} channels={channels} buffer_frames={frames} buffer_ms={:.1} mmcss={} raw={raw}",
            frames as f64 * 1000.0 / source_rate as f64,
            !_priority.0.is_null(),
        );
        eprintln!("WASAPI {label} effects: {}", effects_summary(&client));
        let capture = client
            .get_audiocaptureclient()
            .map_err(|error| error.to_string())?;
        let mut bytes = vec![0u8; frames * channels * 4];
        let mut resampler = Resampler::new(source_rate, RATE);
        let mut diagnostics = DeviceDiagnostics::default();
        let mut reported_glitches = 0;
        ready.send(Ok(())).map_err(|error| error.to_string())?;
        let waiting = || !gate.armed.load(Ordering::Acquire) && !stop.load(Ordering::Acquire);
        while waiting() && !gate.warming.load(Ordering::Acquire) {
            thread::sleep(Duration::from_millis(2));
        }
        if stop.load(Ordering::Acquire) {
            return Ok(());
        }
        client.start_stream().map_err(|error| error.to_string())?;
        while waiting() {
            // Warming up: the stream this one replaces still records.
            while capture
                .get_next_packet_size()
                .map_err(|error| error.to_string())?
                .unwrap_or(0)
                > 0
            {
                let (count, info) = capture
                    .read_from_device(&mut bytes)
                    .map_err(|error| error.to_string())?;
                let samples = bytes[..count as usize * channels * 4].as_chunks::<4>().0;
                let heard = |sample: &[u8; 4]| f32::from_le_bytes(*sample).abs() > LAST_BIT;
                if !info.flags.silent && samples.iter().any(heard) {
                    gate.heard.store(true, Ordering::Release);
                }
            }
            let _ = event.wait_for_event(20);
        }
        let mut clock = StreamClock::starting_after(*gate.end.lock().unwrap());
        let mut polled = Instant::now();
        let result = (|| {
            while !stop.load(Ordering::Acquire) {
                let unread = polled.elapsed().as_secs_f64();
                polled = Instant::now();
                let state = shared.lock().unwrap().clock.state;
                if state == State::Stopped {
                    break;
                }
                while !stop.load(Ordering::Acquire)
                    && capture
                        .get_next_packet_size()
                        .map_err(|error| error.to_string())?
                        .unwrap_or(0)
                        > 0
                {
                    let (count, info) = capture
                        .read_from_device(&mut bytes)
                        .map_err(|error| error.to_string())?;
                    let previous_missing = diagnostics.position_gap_frames;
                    diagnostics.observe(
                        count,
                        source_rate,
                        info.index,
                        info.timestamp,
                        info.flags.data_discontinuity,
                        info.flags.timestamp_error,
                    );
                    let missing = diagnostics.position_gap_frames - previous_missing;
                    if reported_glitches < 5
                        && (info.flags.data_discontinuity
                            || info.flags.timestamp_error
                            || missing > 0)
                    {
                        reported_glitches += 1;
                        eprintln!(
                            "WASAPI {label} packet: position={} frames={count} timestamp_100ns={} discontinuity={} timestamp_error={} missing_frames={missing}",
                            info.index,
                            info.timestamp,
                            info.flags.data_discontinuity,
                            info.flags.timestamp_error,
                        );
                    }
                    let mut state = shared.lock().unwrap();
                    state
                        .device_diagnostics
                        .insert(label.into(), diagnostics.clone());
                    if state.clock.state == State::Stopped {
                        break;
                    }
                    if state.clock.state != State::Recording {
                        continue;
                    }
                    let arrival = state.clock.elapsed();
                    let start = (!info.flags.timestamp_error)
                        .then(|| state.clock.elapsed_at_stamp(info.timestamp));
                    drop(state);
                    let mut mono = Vec::with_capacity(count as usize);
                    for frame in bytes[..count as usize * channels * 4].chunks_exact(channels * 4) {
                        let sum: f32 = frame
                            .as_chunks::<4>()
                            .0
                            .iter()
                            .map(|sample| f32::from_le_bytes(*sample))
                            .sum();
                        let sample = sum / channels as f32;
                        mono.push(if sample.is_finite() { sample } else { 0.0 });
                    }
                    let samples = resampler.process(&mono);
                    if samples.is_empty() {
                        continue;
                    }
                    let sender = match sink {
                        Sink::Track(sender) => sender,
                        Sink::Outputs(track) => {
                            let packet = Packet {
                                start,
                                arrival,
                                missing: missing as f64 / f64::from(source_rate),
                                unread,
                                samples: &samples,
                            };
                            if !track.push(id, &packet) {
                                return Ok(());
                            }
                            continue;
                        }
                    };
                    // WASAPI positions identify absent source frames precisely.
                    // Preserve them here rather than compressing later speech
                    // until accumulated wall-clock lag reaches the resync limit.
                    let (start, end, gap, interval) = clock.stamp_with_device_gap(
                        samples.len(),
                        RATE,
                        arrival,
                        missing as f64 / f64::from(source_rate),
                    );
                    let block = Block {
                        label: label.into(),
                        start,
                        end,
                        gap,
                        interval,
                        flags: u32::from(info.flags.data_discontinuity),
                        samples,
                    };
                    if !crate::submit(shared, sender, block) {
                        return Ok(());
                    }
                    *gate.end.lock().unwrap() = Some(end);
                }
                // A quiet loopback legitimately produces no events. Re-check Stop promptly.
                let _ = event.wait_for_event(50);
            }
            Ok(())
        })();
        let stopped = client.stop_stream().map_err(|error| error.to_string());
        eprintln!(
            "WASAPI {label} device diagnostics: {}",
            serde_json::to_string(&diagnostics).unwrap(),
        );
        result.and(stopped)
    }
}

#[cfg(not(windows))]
mod platform {
    use super::*;
    pub fn devices() -> Result<Value, String> {
        Err("WASAPI requires Windows".into())
    }
    pub fn stamp() -> u64 {
        0
    }
    pub fn record(
        _: &str,
        _: &str,
        _: bool,
        _: &Arc<Mutex<Shared>>,
        _: &Sink,
        _: &Arc<AtomicBool>,
        _: &Gate,
        _: &mpsc::SyncSender<Result<(), String>>,
    ) -> Result<(), String> {
        Err("WASAPI requires Windows".into())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A capture without a device, and what it reported.
    fn deviceless() -> (Capture, Arc<Mutex<Vec<String>>>) {
        let said = Arc::new(Mutex::new(Vec::new()));
        let heard = said.clone();
        let capture = Capture {
            stop: Arc::default(),
            gate: Arc::default(),
            failure: Arc::default(),
            report: Arc::new(move |error: &str| heard.lock().unwrap().push(error.into())),
            thread: None,
        };
        (capture, said)
    }

    #[test]
    fn a_new_microphone_takes_over_once_it_hears_something() {
        let (capture, _) = deviceless();
        let gate = capture.gate.clone();
        let device = thread::spawn(move || {
            while !gate.warming.load(Ordering::Acquire) {
                thread::sleep(Duration::from_millis(1));
            }
            thread::sleep(Duration::from_millis(60));
            assert!(!gate.armed.load(Ordering::Acquire));
            gate.heard.store(true, Ordering::Release);
        });
        let started = Instant::now();
        capture.warm_up().unwrap();
        assert!(started.elapsed() >= Duration::from_millis(50) && started.elapsed() < WARM_UP);
        device.join().unwrap();
        capture.activate_after(Some(12.5));
        assert!(capture.gate.armed.load(Ordering::Acquire));
        // Nothing written yet: the next stream goes on from the same place.
        assert_eq!(capture.close(), Some(12.5));
    }

    #[test]
    fn a_silent_microphone_takes_over_after_a_second() {
        let (capture, said) = deviceless();
        let started = Instant::now();
        capture.warm_up().unwrap();
        assert!(started.elapsed() >= WARM_UP);
        assert!(said.lock().unwrap().is_empty());
    }

    #[test]
    fn a_microphone_that_fails_on_the_way_is_never_lost_silently() {
        let (capture, said) = deviceless();
        *capture.failure.lock().unwrap() = Some("unplugged".into());
        // While the old one records: the move is given up.
        assert_eq!(capture.warm_up(), Err("unplugged".into()));
        assert!(said.lock().unwrap().is_empty());
        // Between the opening and the first block: reported at once.
        capture.activate();
        assert_eq!(*said.lock().unwrap(), ["unplugged"]);
    }

    #[test]
    fn a_device_that_hangs_while_it_opens_does_not_hold_up_stop() {
        let (sender, receiver) = mpsc::sync_channel(1);
        let started = Instant::now();
        // Stop was pressed after a third of a second; the driver never answers.
        let stopped = || started.elapsed() > Duration::from_millis(300);
        let (_, hangs) = wait_until_open(&receiver, stopped).unwrap_err();
        assert!(hangs && started.elapsed() < Duration::from_secs(1));
        sender.send(Err("in use".into())).unwrap();
        let refused = wait_until_open(&receiver, || false);
        assert_eq!(refused, Err(("in use".into(), false)));
        sender.send(Ok(())).unwrap();
        assert_eq!(wait_until_open(&receiver, || false), Ok(()));
        drop(sender);
        assert!(!wait_until_open(&receiver, || false).unwrap_err().1);
    }
}
