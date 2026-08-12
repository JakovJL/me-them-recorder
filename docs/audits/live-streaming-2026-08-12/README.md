# Live streaming audit — 2026-08-12

This folder is the release gate for the native streaming implementation. The
repository includes a deterministic benchmark harness, but it does not include
private meeting audio, raw references, or raw hypotheses.

Run it only with a consented corpus stored outside Git:

```powershell
.venv\Scripts\python.exe tools\live_benchmark.py `
  --manifest D:\consented-corpus\samples.jsonl `
  --runtime live-runtimes\transcribe-cpp-0.2.0-856d7c1-protocol-1\MeThemLiveRuntime.exe `
  --model models\live\nemotron-3.5-asr-streaming-0.6b-Q4_K_M.gguf `
  --backend vulkan `
  --out D:\consented-corpus\results-q4.json
```

The current `smoke_only` record proves package integrity and one installed Q4
Vulkan speech path. Only aggregate corpus results, fixture hashes, and the
signed go/no-go reconciliation can advance the release gate. The feature must
not be published merely because unit tests and the local smoke pass.
