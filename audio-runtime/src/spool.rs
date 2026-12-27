use std::fs::{File, OpenOptions};
use std::io::{self, Seek, SeekFrom, Write};
use std::path::Path;

use serde::{Deserialize, Serialize};

pub const RATE: u32 = 48000;
pub const RECORD_BYTES: u64 = 48;
pub const HEADER_BYTES: u64 = 16;

#[derive(Clone, Default, Serialize, Deserialize)]
pub struct TrackStats {
    pub device: String,
    pub chunks: u64,
    pub last_end: f64,
    pub peak_rms: f32,
    pub gap_seconds: f64,
    pub gaps: u64,
    pub overflows: u64,
    pub max_callback_interval: f64,
    pub pcm_bytes: u64,
}

pub struct Block {
    pub label: String,
    pub start: f64,
    pub end: f64,
    pub gap: f64,
    pub interval: f64,
    pub flags: u32,
    pub samples: Vec<i16>,
}

pub struct TrackWriter {
    pcm: File,
    index: File,
    pub stats: TrackStats,
}

impl TrackWriter {
    pub fn create(directory: &Path, label: &str, device: String) -> io::Result<Self> {
        let open = |suffix: &str| {
            OpenOptions::new()
                .write(true)
                .create_new(true)
                .open(directory.join(format!("{label}.{suffix}")))
        };
        let pcm = open("pcm")?;
        let mut index = open("idx")?;
        index.write_all(b"MTCAP001")?;
        index.write_all(&RATE.to_le_bytes())?;
        index.write_all(&1u32.to_le_bytes())?;
        index.sync_all()?;
        Ok(Self {
            pcm,
            index,
            stats: TrackStats {
                device,
                ..Default::default()
            },
        })
    }

    pub fn append(&mut self, block: &Block) -> io::Result<()> {
        if block.samples.is_empty()
            || block.samples.len() > RATE as usize
            || !block.start.is_finite()
            || !block.end.is_finite()
            || block.end <= block.start
            || (self.stats.chunks > 0 && block.start < self.stats.last_end - 1e-6)
        {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "invalid audio block",
            ));
        }
        let bytes: Vec<u8> = block
            .samples
            .iter()
            .flat_map(|value| value.to_le_bytes())
            .collect();
        let rms = ((block
            .samples
            .iter()
            .map(|value| (*value as f64).powi(2))
            .sum::<f64>()
            / block.samples.len() as f64)
            .sqrt()
            / 32768.0) as f32;
        let mut entry = Vec::with_capacity(RECORD_BYTES as usize);
        entry.extend_from_slice(&self.stats.pcm_bytes.to_le_bytes());
        entry.extend_from_slice(&(block.samples.len() as u64).to_le_bytes());
        entry.extend_from_slice(&block.start.to_le_bytes());
        entry.extend_from_slice(&block.end.to_le_bytes());
        entry.extend_from_slice(&rms.to_le_bytes());
        entry.extend_from_slice(&block.flags.to_le_bytes());
        entry.extend_from_slice(&crc32fast::hash(&bytes).to_le_bytes());
        entry.extend_from_slice(&crc32fast::hash(&entry).to_le_bytes());
        // A retry overwrites an uncommitted partial tail at the last good boundary.
        self.pcm.set_len(self.stats.pcm_bytes)?;
        self.pcm.seek(SeekFrom::Start(self.stats.pcm_bytes))?;
        let index_end = HEADER_BYTES + self.stats.chunks * RECORD_BYTES;
        self.index.set_len(index_end)?;
        self.index.seek(SeekFrom::Start(index_end))?;
        self.pcm.write_all(&bytes)?;
        self.index.write_all(&entry)?;
        self.stats.chunks += 1;
        self.stats.pcm_bytes += bytes.len() as u64;
        self.stats.last_end = block.end;
        self.stats.peak_rms = self.stats.peak_rms.max(rms);
        self.stats.gap_seconds += block.gap;
        self.stats.gaps += u64::from(block.gap > 1e-6);
        self.stats.overflows += u64::from(block.flags & 1 != 0);
        self.stats.max_callback_interval = self.stats.max_callback_interval.max(block.interval);
        Ok(())
    }

    pub fn sync(&self) -> io::Result<()> {
        self.pcm.sync_data()?;
        self.index.sync_data()
    }
}

pub fn atomic_json(path: &Path, value: &impl Serialize) -> Result<(), String> {
    let temp = path.with_extension("json.part");
    let bytes = serde_json::to_vec(value).map_err(|error| error.to_string())?;
    let mut file = File::create(&temp).map_err(|error| error.to_string())?;
    file.write_all(&bytes)
        .and_then(|_| file.sync_all())
        .map_err(|error| error.to_string())?;
    drop(file);
    // Rust rename replaces a same-directory regular file on Windows as well.
    std::fs::rename(temp, path).map_err(|error| error.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Read;

    #[test]
    fn committed_index_checksums_and_failed_append_preserve_prefix() {
        let directory = std::env::temp_dir().join(format!(
            "me-them-spool-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        std::fs::create_dir(&directory).unwrap();
        let mut writer = TrackWriter::create(&directory, "me", "fixture".into()).unwrap();
        let mut block = Block {
            label: "me".into(),
            start: 0.0,
            end: 0.01,
            gap: 0.0,
            interval: 0.01,
            flags: 1,
            samples: vec![123; 480],
        };
        writer.append(&block).unwrap();
        writer.sync().unwrap();
        block.start = f64::NAN;
        assert!(writer.append(&block).is_err());
        assert_eq!(writer.stats.chunks, 1);
        assert_eq!(writer.stats.overflows, 1);
        drop(writer);
        let mut index = Vec::new();
        File::open(directory.join("me.idx"))
            .unwrap()
            .read_to_end(&mut index)
            .unwrap();
        assert_eq!(index.len(), 64);
        assert_eq!(crc32fast::hash(&index[16..60]).to_le_bytes(), index[60..64]);
        // This directory is unique, created above, and contains only this test's files.
        for name in ["me.idx", "me.pcm"] {
            std::fs::remove_file(directory.join(name)).unwrap();
        }
        std::fs::remove_dir(directory).unwrap();
    }
}
