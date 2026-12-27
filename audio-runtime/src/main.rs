mod capture;
mod mixer;
mod outputs;
mod queue;
mod spool;
mod timeline;

use std::collections::{BTreeMap, BTreeSet, VecDeque};
use std::io::{self, BufRead, Read, Write};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, mpsc};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

use mixer::Packet;
use outputs::{SystemSound, SystemTrack};
use queue::{WriterMessage, WriterReceiver, WriterSender, block_bytes, writer_queue};
use serde_json::{Value, json};
use spool::{Block, RATE, TrackStats, TrackWriter};
use timeline::{Clock, DeviceDiagnostics, State, StreamClock};

const MAX_REQUEST_BYTES: usize = 1024 * 1024;
// Unsaved audio the writer may hold (queued plus kept for a retry). Two
// continuously active tracks produce ~192 KB/s, so this rides out roughly
// five minutes of disk or antivirus stall; it is also the worst-case memory.
const QUEUE_BYTES: usize = 64 * 1024 * 1024;
// Synthetic replay keeps about this much unsaved, like a paced device would.
const SYNTHETIC_BACKLOG_BYTES: usize = 2 * 1024 * 1024;

pub struct Shared {
    clock: Clock,
    tracks: BTreeMap<String, TrackStats>,
    device_diagnostics: BTreeMap<String, DeviceDiagnostics>,
    capture_error: Option<String>,
    save_error: Option<String>,
    // Streams whose device failed while the recording went on with the others.
    stream_errors: BTreeMap<String, String>,
    // Streams the client reopens with `switch` when their device failed.
    reopened: BTreeSet<String>,
    // Outputs whose sound is recorded now, by endpoint id.
    outputs: Vec<String>,
}

impl Shared {
    /// The whole capture cannot continue (disk or queue failure, no stream left).
    fn fail_capture(&mut self, error: String) {
        self.capture_error.get_or_insert(error);
        self.clock.stop();
    }

    /// One device failing must not discard the other stream: it keeps
    /// recording and the failure is reported. Only when no configured stream
    /// is left, nor one the client reopens, does the whole capture fail.
    fn fail_stream(&mut self, label: &str, error: String) {
        self.stream_errors.entry(label.to_string()).or_insert(error);
        let alive = self
            .tracks
            .keys()
            .any(|name| !self.stream_errors.contains_key(name) || self.reopened.contains(name));
        if !alive {
            let summary = self
                .stream_errors
                .iter()
                .map(|(name, error)| format!("{name}: {error}"))
                .collect::<Vec<_>>()
                .join("; ");
            self.fail_capture(summary);
        }
    }

    fn snapshot(&self) -> Value {
        json!({
            "state": self.clock.state,
            "duration": self.clock.elapsed().max(self.tracks.values().map(|t| t.last_end).fold(0.0, f64::max)),
            "streams": self.tracks,
            "device_diagnostics": self.device_diagnostics,
            "capture_error": self.capture_error,
            "stream_errors": self.stream_errors,
            "outputs": self.outputs,
            "save_error": self.save_error,
            "sample_rate": RATE,
        })
    }
}

pub fn submit(shared: &Arc<Mutex<Shared>>, sender: &WriterSender, block: Block) -> bool {
    match sender.try_send_audio(block) {
        Ok(()) => true,
        Err(error) => {
            shared
                .lock()
                .unwrap()
                .fail_capture(format!("audio writer queue unavailable: {error}"));
            false
        }
    }
}

fn checkpoint(
    directory: &Path,
    tracks: &BTreeMap<String, TrackWriter>,
    shared: &Arc<Mutex<Shared>>,
) -> Result<(), String> {
    for track in tracks.values() {
        track.sync().map_err(|error| error.to_string())?;
    }
    let value = shared.lock().unwrap().snapshot();
    spool::atomic_json(
        &directory.join("checkpoint.json"),
        &json!({"version": 1, "capture": value}),
    )
}

fn writer_loop(
    directory: PathBuf,
    mut tracks: BTreeMap<String, TrackWriter>,
    shared: Arc<Mutex<Shared>>,
    receiver: WriterReceiver,
) {
    let mut pending = VecDeque::new();
    let mut failed = false;
    let mut last_sync = Instant::now();
    let append =
        |block: &Block, tracks: &mut BTreeMap<String, TrackWriter>| -> Result<(), String> {
            let track = tracks.get_mut(&block.label).ok_or("unknown audio stream")?;
            track.append(block).map_err(|error| error.to_string())?;
            // Saved to the spool: only now does the block stop counting
            // against the unsaved-audio budget.
            receiver.release(block_bytes(block));
            let mut state = shared.lock().unwrap();
            if let Some(selected) = state.tracks.get(&block.label) {
                track.stats.device.clone_from(&selected.device);
            }
            state
                .tracks
                .insert(block.label.clone(), track.stats.clone());
            Ok(())
        };
    let fail = |error: String| {
        let mut state = shared.lock().unwrap();
        state.save_error = Some(error.clone());
        state.fail_capture(format!(
            "capture stopped after a spool write error: {error}"
        ));
    };
    loop {
        match receiver.recv_timeout(Duration::from_millis(100)) {
            Ok(WriterMessage::Audio(block)) => {
                if failed {
                    pending.push_back(block);
                } else if let Err(error) = append(&block, &mut tracks) {
                    pending.push_back(block);
                    failed = true;
                    fail(error);
                }
            }
            Ok(WriterMessage::Flush(reply)) => {
                let mut result = Ok(());
                while let Some(block) = pending.front() {
                    if let Err(error) = append(block, &mut tracks) {
                        result = Err(error);
                        break;
                    }
                    pending.pop_front();
                }
                if result.is_ok() {
                    shared.lock().unwrap().save_error = None;
                    result = checkpoint(&directory, &tracks, &shared);
                }
                failed = result.is_err();
                if let Err(error) = &result {
                    fail(error.clone());
                } else {
                    shared.lock().unwrap().save_error = None;
                }
                let _ = reply.send(result);
                last_sync = Instant::now();
            }
            Ok(WriterMessage::Close) | Err(mpsc::RecvTimeoutError::Disconnected) => {
                if pending.is_empty()
                    && let Err(error) = checkpoint(&directory, &tracks, &shared)
                {
                    fail(error);
                }
                break;
            }
            Err(mpsc::RecvTimeoutError::Timeout) => {}
        }
        if !failed && last_sync.elapsed() >= Duration::from_secs(1) {
            if let Err(error) = checkpoint(&directory, &tracks, &shared) {
                failed = true;
                fail(error);
            }
            last_sync = Instant::now();
        }
    }
}

struct Runtime {
    directory: PathBuf,
    shared: Arc<Mutex<Shared>>,
    sender: WriterSender,
    writer: Option<JoinHandle<()>>,
    captures: BTreeMap<String, capture::Capture>,
    /// The outputs behind "them" and the track they write to. A synthetic
    /// recording that follows outputs has only the track.
    system: Option<SystemSound>,
    track: Option<Arc<SystemTrack>>,
    clocks: BTreeMap<String, StreamClock>,
    synthetic: bool,
    synthetic_outputs: BTreeSet<String>,
}

/// Whether an optional list of streams in `start` names the microphone, the
/// only stream such a list may name.
fn names_microphone(params: &Value, key: &str) -> Result<bool, String> {
    let Some(labels) = params.get(key).filter(|value| !value.is_null()) else {
        return Ok(false);
    };
    let labels = labels
        .as_array()
        .ok_or_else(|| format!("{key} must be a list of streams"))?;
    match labels.iter().find(|label| label.as_str() != Some("me")) {
        Some(label) => Err(format!(
            "{key} applies to the microphone only, not to {label}"
        )),
        None => Ok(!labels.is_empty()),
    }
}

impl Runtime {
    fn start(root: &Path, params: &Value, synthetic: bool) -> Result<Self, String> {
        let name = params["session"].as_str().ok_or("session is required")?;
        if name.is_empty()
            || name.len() > 80
            || !name.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'-')
        {
            return Err("invalid session identifier".into());
        }
        let mut devices = BTreeMap::new();
        for label in ["me", "them"] {
            if let Some(id) = params[label].as_str() {
                devices.insert(label.to_string(), id.to_string());
            }
        }
        if !devices.contains_key("me") {
            return Err("microphone endpoint is required".into());
        }
        // Open the microphone raw, without the endpoint's optional effects (BUG-102).
        let raw = names_microphone(params, "raw")?;
        // The client reopens a lost microphone: the recording waits for it (BUG-114).
        let reopen = names_microphone(params, "reopen")?;
        let follow = match params.get("follow_outputs") {
            None | Some(Value::Null) => false,
            Some(value) => value
                .as_bool()
                .ok_or("follow_outputs must be true or false")?,
        };
        if follow && !devices.contains_key("them") {
            return Err("follow_outputs needs an output to begin with".into());
        }
        let directory = root.join(name);
        std::fs::create_dir(&directory).map_err(|error| error.to_string())?;
        let mut tracks = BTreeMap::new();
        for (label, device) in &devices {
            tracks.insert(
                label.clone(),
                TrackWriter::create(&directory, label, device.clone())
                    .map_err(|error| error.to_string())?,
            );
        }
        let shared = Arc::new(Mutex::new(Shared {
            clock: Clock::new(),
            tracks: tracks
                .iter()
                .map(|(key, writer)| (key.clone(), writer.stats.clone()))
                .collect(),
            device_diagnostics: BTreeMap::new(),
            capture_error: None,
            save_error: None,
            stream_errors: BTreeMap::new(),
            reopened: reopen.then(|| "me".to_string()).into_iter().collect(),
            outputs: Vec::new(),
        }));
        spool::atomic_json(
            &directory.join("session.json"),
            &json!({
                "version": 1, "sample_rate": RATE, "channels": 1,
                "streams": devices.keys().collect::<Vec<_>>(), "backend": if synthetic { "synthetic" } else { "wasapi" },
            }),
        )?;
        let (sender, receiver) = writer_queue(QUEUE_BYTES);
        let worker_shared = shared.clone();
        let worker_directory = directory.clone();
        let writer = thread::Builder::new()
            .name("audio-spool".into())
            .spawn(move || {
                writer_loop(worker_directory, tracks, worker_shared, receiver);
            })
            .map_err(|error| error.to_string())?;
        let mut runtime = Self {
            directory,
            shared,
            sender,
            writer: Some(writer),
            captures: BTreeMap::new(),
            system: None,
            track: None,
            clocks: BTreeMap::new(),
            synthetic,
            synthetic_outputs: BTreeSet::new(),
        };
        for label in devices.keys() {
            runtime.clocks.insert(label.clone(), StreamClock::default());
        }
        if synthetic {
            runtime.track = follow.then(|| {
                Arc::new(SystemTrack::new(
                    runtime.shared.clone(),
                    runtime.sender.clone(),
                ))
            });
        } else if let Err(error) = runtime.open(&devices, raw, follow) {
            let _ = runtime.stop();
            return Err(error);
        }
        let mut shared = runtime.shared.lock().unwrap();
        shared.clock.start(capture::stamp());
        drop(shared);
        for capture in runtime.captures.values() {
            capture.activate();
        }
        if let Some(system) = &mut runtime.system {
            system.activate()?;
        }
        Ok(runtime)
    }

    fn open(
        &mut self,
        devices: &BTreeMap<String, String>,
        raw: bool,
        follow: bool,
    ) -> Result<(), String> {
        let (shared, sender) = (&self.shared, &self.sender);
        let sink = capture::Sink::Track(sender.clone());
        let microphone = capture::Capture::open(&devices["me"], "me", raw, shared.clone(), sink)?;
        self.captures.insert("me".into(), microphone);
        if let Some(id) = devices.get("them") {
            let system = SystemSound::open(id, follow, shared.clone(), sender.clone())?;
            self.track = Some(system.track.clone());
            self.system = Some(system);
        }
        Ok(())
    }

    /// Writes the system sound that is still being put together (Pause, Stop).
    fn finish_track(&self) {
        if let Some(track) = &self.track {
            let elapsed = self.shared.lock().unwrap().clock.elapsed();
            track.write_until(elapsed, true);
        }
    }

    fn flush(&self) -> Result<(), String> {
        let (sender, receiver) = mpsc::sync_channel(1);
        self.sender.send_control(WriterMessage::Flush(sender))?;
        receiver
            .recv_timeout(Duration::from_secs(5))
            .map_err(|error| error.to_string())?
    }

    fn stop(&mut self) -> Result<Value, String> {
        self.shared.lock().unwrap().clock.stop();
        self.close_devices();
        self.finish_track();
        // Keep the worker alive on a disk error so the bounded unsaved queue can retry.
        let result = self.flush();
        let snapshot = self.shared.lock().unwrap().snapshot();
        spool::atomic_json(
            &self.directory.join("stopped.json"),
            &json!({"version": 1, "capture": snapshot}),
        )?;
        result?;
        Ok(snapshot)
    }

    fn close_devices(&mut self) {
        for (_, capture) in std::mem::take(&mut self.captures) {
            capture.close();
        }
        if let Some(system) = &mut self.system {
            system.close();
        }
    }

    fn inject(&mut self, params: &Value) -> Result<Value, String> {
        if !self.synthetic {
            return Err("synthetic input is disabled".into());
        }
        let label = params["stream"].as_str().ok_or("stream is required")?;
        let input: Vec<i16> =
            serde_json::from_value(params["samples"].clone()).map_err(|error| error.to_string())?;
        if input.is_empty() || input.len() > RATE as usize {
            return Err("synthetic block must contain 1..48000 samples".into());
        }
        let state = self.shared.lock().unwrap();
        if state.clock.state != State::Recording {
            return Ok(json!({"accepted": false}));
        }
        let last = state.tracks.get(label).ok_or("unknown stream")?.last_end;
        drop(state);
        let arrival = params["end"]
            .as_f64()
            .unwrap_or(last + input.len() as f64 / RATE as f64);
        if !arrival.is_finite() || arrival < 0.0 {
            return Err("invalid synthetic timestamp".into());
        }
        if let Some(output) = params["output"].as_str() {
            let track = self.track.as_ref().ok_or("outputs are not followed")?;
            if self.synthetic_outputs.insert(output.into()) {
                track.add(output);
            }
            let packet = Packet {
                start: Some(arrival - input.len() as f64 / f64::from(RATE)),
                arrival,
                missing: 0.0,
                unread: 0.0,
                samples: &input,
            };
            return Ok(json!({"accepted": track.push(output, &packet)}));
        }
        let gap_frames = match params.get("gap_frames") {
            Some(value) => value.as_u64().ok_or("invalid synthetic gap_frames")?,
            None => 0,
        };
        if gap_frames > 14400 * u64::from(RATE) {
            return Err("synthetic gap exceeds four hours".into());
        }
        let clock = self.clocks.get_mut(label).ok_or("unknown stream")?;
        let (start, end, gap, interval) = clock.stamp_with_device_gap(
            input.len(),
            RATE,
            arrival,
            gap_frames as f64 / f64::from(RATE),
        );
        let block = Block {
            label: label.into(),
            start,
            end,
            gap,
            interval,
            flags: 0,
            samples: input,
        };
        let accepted = submit(&self.shared, &self.sender, block);
        Ok(json!({"accepted": accepted}))
    }

    /// Synthetic stand-in for a device error on one stream (no hardware).
    fn fail_stream(&mut self, params: &Value) -> Result<Value, String> {
        if !self.synthetic {
            return Err("synthetic input is disabled".into());
        }
        let label = params["stream"].as_str().ok_or("stream is required")?;
        let error = params["error"]
            .as_str()
            .unwrap_or("synthetic device failure");
        let mut state = self.shared.lock().unwrap();
        if !state.tracks.contains_key(label) {
            return Err("unknown stream".into());
        }
        state.fail_stream(label, error.into());
        Ok(state.snapshot())
    }

    fn generate(&mut self, params: &Value) -> Result<Value, String> {
        if !self.synthetic {
            return Err("synthetic input is disabled".into());
        }
        let seconds = params["seconds"].as_u64().ok_or("seconds is required")?;
        if seconds == 0 || seconds > 14400 {
            return Err("seconds must be 1..14400".into());
        }
        let labels: Vec<String> = self.clocks.keys().cloned().collect();
        let packet_frames = params["packet_frames"].as_u64().unwrap_or(RATE as u64);
        if packet_frames == 0 || packet_frames > RATE as u64 {
            return Err("packet_frames must be 1..48000".into());
        }
        let total_frames = seconds * RATE as u64;
        let mut offset = 0;
        while offset < total_frames {
            let frames = packet_frames.min(total_frames - offset) as usize;
            for label in &labels {
                if self.shared.lock().unwrap().clock.state != State::Recording {
                    return Err("synthetic capture stopped".into());
                }
                let value = if label == "me" { 123 } else { -456 };
                let arrival = (offset + frames as u64) as f64 / RATE as f64;
                let (start, end, gap, interval) = self
                    .clocks
                    .get_mut(label)
                    .unwrap()
                    .stamp(frames, RATE, arrival);
                let block = Block {
                    label: label.clone(),
                    start,
                    end,
                    gap,
                    interval,
                    flags: 0,
                    samples: vec![value; frames],
                };
                // Synthetic replay may run faster than disk; it intentionally
                // waits for the bounded writer without claiming physical RTF.
                let shared = self.shared.clone();
                let stopped = move || shared.lock().unwrap().clock.state != State::Recording;
                self.sender
                    .wait_backlog_below(SYNTHETIC_BACKLOG_BYTES, &stopped)?;
                self.sender.send_audio_blocking(block, &stopped)?;
            }
            offset += frames as u64;
        }
        self.flush()?;
        Ok(self.shared.lock().unwrap().snapshot())
    }
}

impl Drop for Runtime {
    fn drop(&mut self) {
        self.shared.lock().unwrap().clock.stop();
        self.close_devices();
        let _ = self.sender.send_control(WriterMessage::Close);
        if let Some(writer) = self.writer.take() {
            let _ = writer.join();
        }
    }
}

fn dispatch(
    root: &Path,
    synthetic: bool,
    runtime: &mut Option<Runtime>,
    request: &Value,
) -> Result<Value, String> {
    let method = request["method"].as_str().ok_or("method is required")?;
    let params = &request["params"];
    match method {
        "hello" => {
            return Ok(
                json!({"protocol_version": 1, "runtime": "MeThemAudio", "sample_rate": RATE, "synthetic": synthetic,
                    // Streams `switch` can reopen, and whether `start` takes
                    // `follow_outputs`; a client must not ask an older worker.
                    "switch_streams": ["me"], "follows_outputs": true}),
            );
        }
        "devices" => return capture::devices(),
        "start" => {
            if runtime.is_some() {
                return Err("this worker already owns a recording".into());
            }
            *runtime = Some(Runtime::start(root, params, synthetic)?);
        }
        _ => {}
    }
    let running = runtime.as_mut().ok_or("recording has not started")?;
    match method {
        "start" | "stats" => Ok(running.shared.lock().unwrap().snapshot()),
        "pause" | "resume" => {
            let mut state = running.shared.lock().unwrap();
            let now = state.clock.now();
            if method == "pause" {
                state.clock.pause_at(now);
            } else {
                state.clock.resume_at(now);
            }
            drop(state);
            if method == "pause" {
                running.finish_track();
            }
            Ok(running.shared.lock().unwrap().snapshot())
        }
        "stop" => running.stop(),
        "flush" => {
            running.flush()?;
            Ok(running.shared.lock().unwrap().snapshot())
        }
        "inject" => running.inject(params),
        "fail_stream" => running.fail_stream(params),
        "generate" => running.generate(params),
        "switch" => {
            // The microphone is reopened in the other processing mode
            // (BUG-110) or on another device (BUG-114). The system sound
            // finds its outputs by itself.
            let label = params["stream"].as_str().unwrap_or("them");
            if label != "me" {
                return Err(format!("this stream cannot be reopened: {label}"));
            }
            let raw = params["raw"].as_bool().unwrap_or(false);
            if running.synthetic {
                return Err("synthetic capture has no physical devices".into());
            }
            let id = params["device"].as_str().ok_or("device is required")?;
            if !running.captures.contains_key(label) {
                return Err(format!("the recording has no stream: {label}"));
            }
            let state = running.shared.lock().unwrap().clock.state;
            if state != State::Recording && state != State::Paused {
                return Err("capture is stopped".into());
            }
            // Open the new endpoint before retiring the old one; a failed move
            // keeps capture, and a running microphone records until the new
            // one hears something.
            let replacement = capture::Capture::open(
                id,
                label,
                raw,
                running.shared.clone(),
                capture::Sink::Track(running.sender.clone()),
            )?;
            let runs = {
                let state = running.shared.lock().unwrap();
                !state.stream_errors.contains_key(label)
            };
            if runs && let Err(error) = replacement.warm_up() {
                replacement.close();
                return Err(error);
            }
            let end = running
                .captures
                .remove(label)
                .and_then(capture::Capture::close);
            {
                let mut state = running.shared.lock().unwrap();
                state.tracks.get_mut(label).unwrap().device = id.into();
                // A working endpoint replaces a failed one: the stream is alive again.
                state.stream_errors.remove(label);
            }
            replacement.activate_after(end);
            running.captures.insert(label.into(), replacement);
            Ok(running.shared.lock().unwrap().snapshot())
        }
        _ => Err("unknown method".into()),
    }
}

fn run() -> Result<(), String> {
    let arguments: Vec<String> = std::env::args().skip(1).collect();
    let root_position = arguments
        .iter()
        .position(|arg| arg == "--spool-root")
        .ok_or("--spool-root is required")?;
    let root = PathBuf::from(
        arguments
            .get(root_position + 1)
            .ok_or("spool root is required")?,
    );
    if !root.is_absolute() {
        return Err("spool root must be absolute".into());
    }
    std::fs::create_dir_all(&root).map_err(|error| error.to_string())?;
    let root = root.canonicalize().map_err(|error| error.to_string())?;
    let synthetic = arguments.iter().any(|arg| arg == "--synthetic");
    let mut runtime: Option<Runtime> = None;
    let mut input = io::stdin().lock();
    let mut output = io::stdout().lock();
    loop {
        let mut bytes = Vec::new();
        let count = input
            .by_ref()
            .take((MAX_REQUEST_BYTES + 1) as u64)
            .read_until(b'\n', &mut bytes)
            .map_err(|error| error.to_string())?;
        if count == 0 {
            break;
        }
        if count > MAX_REQUEST_BYTES {
            return Err("control request exceeds the size limit".into());
        }
        let request: Result<Value, _> = serde_json::from_slice(&bytes);
        let response = match request {
            Ok(request) => {
                let id = request.get("id").cloned().unwrap_or(Value::Null);
                match dispatch(&root, synthetic, &mut runtime, &request) {
                    Ok(result) => json!({"id": id, "ok": true, "result": result}),
                    Err(error) => json!({"id": id, "ok": false, "error": error}),
                }
            }
            Err(error) => json!({"id": null, "ok": false, "error": error.to_string()}),
        };
        writeln!(output, "{response}")
            .and_then(|_| output.flush())
            .map_err(|error| error.to_string())?;
    }
    if let Some(running) = runtime.as_mut() {
        running.stop()?;
    }
    Ok(())
}

fn main() {
    if let Err(error) = run() {
        eprintln!("audio runtime: {error}");
        std::process::exit(1);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    pub fn shared_with(labels: &[&str]) -> Shared {
        let mut shared = Shared {
            clock: Clock::new(),
            tracks: labels
                .iter()
                .map(|label| (label.to_string(), TrackStats::default()))
                .collect(),
            device_diagnostics: BTreeMap::new(),
            capture_error: None,
            save_error: None,
            stream_errors: BTreeMap::new(),
            reopened: BTreeSet::new(),
            outputs: Vec::new(),
        };
        shared.clock.start(0);
        shared
    }

    #[test]
    fn one_failed_stream_keeps_the_other_recording() {
        let mut shared = shared_with(&["me", "them"]);
        shared.fail_stream("them", "device unplugged".into());
        shared.fail_stream("them", "a later, different error".into());
        assert_eq!(shared.clock.state, State::Recording);
        assert!(shared.capture_error.is_none());
        assert_eq!(shared.stream_errors["them"], "device unplugged");
        let snapshot = shared.snapshot();
        assert_eq!(snapshot["state"], "recording");
        assert_eq!(snapshot["stream_errors"]["them"], "device unplugged");
        // The last working stream failing leaves nothing to record.
        shared.fail_stream("me", "device unplugged".into());
        assert_eq!(shared.clock.state, State::Stopped);
        let error = shared.capture_error.as_deref().unwrap();
        assert!(error.contains("me:") && error.contains("them:"));
    }

    #[test]
    fn failing_the_only_stream_fails_the_whole_capture() {
        let mut shared = shared_with(&["me"]);
        shared.fail_stream("me", "device unplugged".into());
        assert_eq!(shared.clock.state, State::Stopped);
        assert!(shared.capture_error.is_some());
    }

    #[test]
    fn a_microphone_the_client_reopens_does_not_end_the_recording() {
        for labels in [&["me"][..], &["me", "them"]] {
            let mut shared = shared_with(labels);
            shared.reopened.insert("me".into());
            for label in labels {
                shared.fail_stream(label, "device unplugged".into());
            }
            assert_eq!(shared.clock.state, State::Recording);
            assert!(shared.capture_error.is_none());
            assert_eq!(shared.stream_errors["me"], "device unplugged");
        }
    }

    #[test]
    fn full_writer_queue_stops_capture_and_reports_failure() {
        let shared = Arc::new(Mutex::new(shared_with(&[])));
        // Room for exactly one 480-sample packet (960 bytes).
        let (sender, _receiver) = writer_queue(960);
        let packet = || Block {
            label: "me".into(),
            start: 0.0,
            end: 0.01,
            gap: 0.0,
            interval: 0.01,
            flags: 0,
            samples: vec![0; 480],
        };
        assert!(submit(&shared, &sender, packet()));
        assert!(!submit(&shared, &sender, packet()));
        let state = shared.lock().unwrap();
        assert_eq!(state.clock.state, State::Stopped);
        assert!(state.capture_error.is_some());
    }
}
