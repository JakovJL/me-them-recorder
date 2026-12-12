mod capture;
mod spool;
mod timeline;

use std::collections::{BTreeMap, VecDeque};
use std::io::{self, BufRead, Read, Write};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, mpsc};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

use serde_json::{Value, json};
use spool::{Block, RATE, TrackStats, TrackWriter};
use timeline::{Clock, DeviceDiagnostics, State, StreamClock};

const MAX_REQUEST_BYTES: usize = 1024 * 1024;
// Around 2.5 seconds of two-channel 10-ms packets. Short filesystem flush
// stalls must not exhaust the queue; even one-second packets stay below 47 MiB.
const QUEUE_BLOCKS: usize = 512;

pub struct Shared {
    clock: Clock,
    tracks: BTreeMap<String, TrackStats>,
    device_diagnostics: BTreeMap<String, DeviceDiagnostics>,
    capture_error: Option<String>,
    save_error: Option<String>,
}

impl Shared {
    fn fail_capture(&mut self, error: String) {
        self.capture_error.get_or_insert(error);
        self.clock.stop();
    }

    fn snapshot(&self) -> Value {
        json!({
            "state": self.clock.state,
            "duration": self.clock.elapsed().max(self.tracks.values().map(|t| t.last_end).fold(0.0, f64::max)),
            "streams": self.tracks,
            "device_diagnostics": self.device_diagnostics,
            "capture_error": self.capture_error,
            "save_error": self.save_error,
            "sample_rate": RATE,
        })
    }
}

pub enum WriterMessage {
    Audio(Block),
    Flush(mpsc::SyncSender<Result<(), String>>),
    Close,
}

pub fn submit(
    shared: &Arc<Mutex<Shared>>,
    sender: &mpsc::SyncSender<WriterMessage>,
    block: Block,
) -> bool {
    match sender.try_send(WriterMessage::Audio(block)) {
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
    receiver: mpsc::Receiver<WriterMessage>,
) {
    let mut pending = VecDeque::new();
    let mut failed = false;
    let mut last_sync = Instant::now();
    let append =
        |block: &Block, tracks: &mut BTreeMap<String, TrackWriter>| -> Result<(), String> {
            let track = tracks.get_mut(&block.label).ok_or("unknown audio stream")?;
            track.append(block).map_err(|error| error.to_string())?;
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
    sender: mpsc::SyncSender<WriterMessage>,
    writer: Option<JoinHandle<()>>,
    captures: BTreeMap<String, capture::Capture>,
    clocks: BTreeMap<String, StreamClock>,
    synthetic: bool,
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
        }));
        spool::atomic_json(
            &directory.join("session.json"),
            &json!({
                "version": 1, "sample_rate": RATE, "channels": 1,
                "streams": devices.keys().collect::<Vec<_>>(), "backend": if synthetic { "synthetic" } else { "wasapi" },
            }),
        )?;
        let (sender, receiver) = mpsc::sync_channel(QUEUE_BLOCKS);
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
            clocks: BTreeMap::new(),
            synthetic,
        };
        for (label, id) in devices {
            runtime.clocks.insert(label.clone(), StreamClock::default());
            if !synthetic {
                match capture::Capture::open(
                    &id,
                    &label,
                    runtime.shared.clone(),
                    runtime.sender.clone(),
                ) {
                    Ok(capture) => {
                        runtime.captures.insert(label, capture);
                    }
                    Err(error) => {
                        let _ = runtime.stop();
                        return Err(error);
                    }
                }
            }
        }
        runtime.shared.lock().unwrap().clock.start();
        for capture in runtime.captures.values() {
            capture.activate();
        }
        Ok(runtime)
    }

    fn flush(&self) -> Result<(), String> {
        let (sender, receiver) = mpsc::sync_channel(1);
        self.sender
            .send(WriterMessage::Flush(sender))
            .map_err(|error| error.to_string())?;
        receiver
            .recv_timeout(Duration::from_secs(5))
            .map_err(|error| error.to_string())?
    }

    fn stop(&mut self) -> Result<Value, String> {
        self.shared.lock().unwrap().clock.stop();
        for (_, capture) in std::mem::take(&mut self.captures) {
            capture.close();
        }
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

    fn inject(&mut self, params: &Value, blocking: bool) -> Result<Value, String> {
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
        let accepted = if blocking {
            self.sender
                .send(WriterMessage::Audio(block))
                .map_err(|error| error.to_string())?;
            true
        } else {
            submit(&self.shared, &self.sender, block)
        };
        Ok(json!({"accepted": accepted}))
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
                self.sender
                    .send(WriterMessage::Audio(block))
                    .map_err(|error| error.to_string())?;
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
        for (_, capture) in std::mem::take(&mut self.captures) {
            capture.close();
        }
        let _ = self.sender.send(WriterMessage::Close);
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
                json!({"protocol_version": 1, "runtime": "MeThemAudio", "sample_rate": RATE, "synthetic": synthetic}),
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
            Ok(state.snapshot())
        }
        "stop" => running.stop(),
        "flush" => {
            running.flush()?;
            Ok(running.shared.lock().unwrap().snapshot())
        }
        "inject" => running.inject(params, false),
        "generate" => running.generate(params),
        "switch" => {
            if running.synthetic {
                return Err("synthetic capture has no physical output".into());
            }
            let id = params["device"].as_str().ok_or("device is required")?;
            if !running.captures.contains_key("them") {
                return Err("no loopback stream".into());
            }
            let state = running.shared.lock().unwrap().clock.state;
            if state != State::Recording && state != State::Paused {
                return Err("capture is stopped".into());
            }
            // Open the new endpoint before retiring the old one; a failed move keeps capture.
            let replacement =
                capture::Capture::open(id, "them", running.shared.clone(), running.sender.clone())?;
            if let Some(previous) = running.captures.remove("them") {
                previous.close();
            }
            if let Err(error) = running.flush() {
                replacement.close();
                return Err(error);
            }
            replacement.activate();
            running.captures.insert("them".into(), replacement);
            running
                .shared
                .lock()
                .unwrap()
                .tracks
                .get_mut("them")
                .unwrap()
                .device = id.into();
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

    #[test]
    fn full_writer_queue_stops_capture_and_reports_failure() {
        let shared = Arc::new(Mutex::new(Shared {
            clock: Clock::new(),
            tracks: BTreeMap::new(),
            device_diagnostics: BTreeMap::new(),
            capture_error: None,
            save_error: None,
        }));
        shared.lock().unwrap().clock.start();
        let (sender, _receiver) = mpsc::sync_channel(1);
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
