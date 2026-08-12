# Live streaming audit — 2026-08-12

This folder is the release gate for the native streaming implementation. The
repository includes a deterministic benchmark harness, but it does not include
private meeting audio, raw references, or raw hypotheses.

Run it only with a consented corpus stored outside Git:

```powershell
.venv\Scripts\python.exe tools\live_benchmark.py `
  --manifest D:\consented-corpus\samples.jsonl `
  --runtime release\live-runtime\MeThemLiveRuntime.exe `
  --model models\live\nemotron-3.5-asr-streaming-0.6b-Q4_K_M.gguf `
  --backend vulkan `
  --out D:\consented-corpus\results-q4.json
```

Only aggregate results, fixture hashes, runtime/model hashes, and the signed
go/no-go reconciliation should replace the current `not_run` record. The
feature must not be published merely because unit tests pass.
