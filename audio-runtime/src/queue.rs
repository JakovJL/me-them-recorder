//! Writer queue bounded by buffered audio bytes, not by packet count.
//!
//! A packet-count cap is the wrong unit: real WASAPI packets last about
//! 10 ms, so 512 packets across two streams held only ~2.5 s of audio and a
//! short disk or antivirus stall stopped the whole recording. A byte budget
//! keeps worst-case memory fixed while giving a stall minutes of headroom.

use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, mpsc};
use std::thread;
use std::time::Duration;

use crate::spool::Block;

pub enum WriterMessage {
    Audio(Block),
    Flush(mpsc::SyncSender<Result<(), String>>),
    Close,
}

#[derive(Debug, PartialEq)]
pub enum SendError {
    Full { limit: usize },
    Closed,
}

impl std::fmt::Display for SendError {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Full { limit } => write!(
                formatter,
                "more than {} MiB of audio is waiting to be saved",
                limit / (1024 * 1024)
            ),
            Self::Closed => formatter.write_str("the audio writer has stopped"),
        }
    }
}

pub fn block_bytes(block: &Block) -> usize {
    block.samples.len() * size_of::<i16>()
}

/// Producer side; cloned once per capture thread.
#[derive(Clone)]
pub struct WriterSender {
    sender: mpsc::Sender<WriterMessage>,
    queued: Arc<AtomicUsize>,
    limit: usize,
}

/// Consumer side. Budget is released only once a block is durably appended
/// (or dropped), so blocks the writer keeps for a retry still count.
pub struct WriterReceiver {
    receiver: mpsc::Receiver<WriterMessage>,
    queued: Arc<AtomicUsize>,
}

pub fn writer_queue(limit: usize) -> (WriterSender, WriterReceiver) {
    let (sender, receiver) = mpsc::channel();
    let queued = Arc::new(AtomicUsize::new(0));
    (
        WriterSender {
            sender,
            queued: queued.clone(),
            limit,
        },
        WriterReceiver { receiver, queued },
    )
}

impl WriterSender {
    fn reserve(&self, bytes: usize) -> bool {
        let mut current = self.queued.load(Ordering::Acquire);
        loop {
            if current.saturating_add(bytes) > self.limit {
                return false;
            }
            match self.queued.compare_exchange_weak(
                current,
                current + bytes,
                Ordering::AcqRel,
                Ordering::Acquire,
            ) {
                Ok(_) => return true,
                Err(actual) => current = actual,
            }
        }
    }

    fn enqueue(&self, block: Block, bytes: usize) -> Result<(), SendError> {
        self.sender.send(WriterMessage::Audio(block)).map_err(|_| {
            self.queued.fetch_sub(bytes, Ordering::AcqRel);
            SendError::Closed
        })
    }

    /// Never waits: capture threads must not stall on the disk.
    pub fn try_send_audio(&self, block: Block) -> Result<(), SendError> {
        let bytes = block_bytes(&block);
        if !self.reserve(bytes) {
            return Err(SendError::Full { limit: self.limit });
        }
        self.enqueue(block, bytes)
    }

    /// Waits for budget; synthetic replay deliberately runs faster than disk.
    pub fn send_audio_blocking(
        &self,
        block: Block,
        abort: impl Fn() -> bool,
    ) -> Result<(), String> {
        let bytes = block_bytes(&block);
        while !self.reserve(bytes) {
            if abort() {
                return Err("synthetic capture stopped".into());
            }
            thread::sleep(Duration::from_millis(1));
        }
        self.enqueue(block, bytes)
            .map_err(|error| error.to_string())
    }

    /// Waits until at most `bytes` of audio are unsaved. Synthetic replay uses
    /// it to mimic a paced device; otherwise it would fill the whole budget
    /// and the resource probe would report the ceiling instead of steady state.
    pub fn wait_backlog_below(&self, bytes: usize, abort: impl Fn() -> bool) -> Result<(), String> {
        while self.queued.load(Ordering::Acquire) > bytes {
            if abort() {
                return Err("synthetic capture stopped".into());
            }
            thread::sleep(Duration::from_millis(1));
        }
        Ok(())
    }

    /// Control messages are tiny and never counted against the audio budget.
    pub fn send_control(&self, message: WriterMessage) -> Result<(), String> {
        self.sender
            .send(message)
            .map_err(|_| SendError::Closed.to_string())
    }
}

impl WriterReceiver {
    pub fn recv_timeout(&self, timeout: Duration) -> Result<WriterMessage, mpsc::RecvTimeoutError> {
        self.receiver.recv_timeout(timeout)
    }

    pub fn release(&self, bytes: usize) {
        self.queued.fetch_sub(bytes, Ordering::AcqRel);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn packet() -> Block {
        Block {
            label: "me".into(),
            start: 0.0,
            end: 0.01,
            gap: 0.0,
            interval: 0.01,
            flags: 0,
            samples: vec![0; 480],
        }
    }

    #[test]
    fn budget_counts_bytes_so_many_small_packets_fit() {
        // 600 ten-millisecond packets: the old 512-packet cap rejected these.
        let (sender, receiver) = writer_queue(600 * 960);
        for _ in 0..600 {
            assert_eq!(sender.try_send_audio(packet()), Ok(()));
        }
        assert_eq!(
            sender.try_send_audio(packet()),
            Err(SendError::Full { limit: 600 * 960 })
        );
        // Releasing a saved block frees exactly its bytes.
        receiver.release(960);
        assert_eq!(sender.try_send_audio(packet()), Ok(()));
        assert!(sender.try_send_audio(packet()).is_err());
    }

    #[test]
    fn closed_writer_does_not_leak_budget() {
        let (sender, receiver) = writer_queue(10_000);
        drop(receiver);
        assert_eq!(sender.try_send_audio(packet()), Err(SendError::Closed));
        assert_eq!(sender.queued.load(Ordering::Acquire), 0);
    }

    #[test]
    fn replay_pacing_waits_for_the_writer_and_honours_abort() {
        let (sender, receiver) = writer_queue(10_000);
        assert_eq!(sender.try_send_audio(packet()), Ok(()));
        assert!(sender.wait_backlog_below(960, || false).is_ok());
        assert_eq!(sender.try_send_audio(packet()), Ok(()));
        assert!(sender.wait_backlog_below(960, || true).is_err());
        receiver.release(960);
        assert!(sender.wait_backlog_below(960, || true).is_ok());
    }

    #[test]
    fn blocking_send_waits_for_budget_and_honours_abort() {
        let (sender, _receiver) = writer_queue(960);
        assert_eq!(sender.try_send_audio(packet()), Ok(()));
        let error = sender
            .send_audio_blocking(packet(), || true)
            .expect_err("a full queue must not block past an abort");
        assert!(error.contains("stopped"));
        assert_eq!(sender.queued.load(Ordering::Acquire), 960);
    }
}
