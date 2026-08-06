# Audit 5 — documentation drift

## P2 — frontend test command omits the eighth test file

Documents: `README.md` developer test command and `AGENTS.md` test command.

The documents state that there are eight frontend test files, but the command
lists only seven. The missing file is:

```text
frontend/tests/exit-dialog.test.mjs
```

Required correction: add that file to the documented `node --test` command, or
change the command/count if the omission is intentional. The actual build
pipeline already runs the complete frontend test set.

## Verified as consistent

The model checked and found no mismatch in:

- `0.1.0-alpha.100` version references;
- `cu121-v3`, `cpu-v3`, `cu121-v1`, and `local-runtime-v3` names;
- bridge methods and event shapes;
- BuildRelease/BuildRuntime flow;
- device, capture, timeout, storage, analysis, and update constants;
- clean-machine installer smoke and runtime smoke claims.

No files were modified by the audit.
