# Audit 4 — test coverage gaps

The existing suite was judged strong in live transcription, runtime/device
selection, Stop/final drain, installer/update, protocol compatibility, and
localization. The model proposed these missing regression tests, in priority
order.

| Priority | Target | Proposed test | Risk covered |
|---|---|---|---|
| 1 | `tests/test_live_worker.py` | `test_live_final_drain_harvests_after_stop_request` | Late final window is dropped or emits stale `partial`. |
| 2 | `tests/test_web_api_recording.py` | `test_stop_recording_keeps_prior_source_audio_on_save_failure` | Retryable source paths are overwritten after save failure. |
| 3 | `tests/test_runtime_manager.py` | `test_client_start_rejects_protocol_version_mismatch` | Wrong worker protocol is reused. |
| 4 | `tests/test_updater.py` | `test_verify_download_requires_size_and_sha256` | Installer integrity gate regresses. |
| 5 | `tests/test_web_api_settings.py` | `test_set_local_device_rolls_back_settings_on_save_failure` | Device preference changes despite failed persistence. |
| 6 | `tests/test_live_worker.py` | `test_final_drain_uses_me_offset_when_them_silent` | First drained segment receives timestamp 0. |
| 7 | `tests/test_runtime_manager.py` | `test_client_aborts_worker_when_active_runtime_version_changes` | Stale worker survives runtime replacement. |
| 8 | `tests/test_web_api_misc.py` | `test_update_download_cancel_returns_to_available_state` | Update job remains stuck after cancellation. |
| 9 | `tests/test_web_api_recording.py` | `test_stop_recording_while_paused_reaches_idle` | Paused session remains stuck. |
| 10 | `tests/test_runtime_manager.py` | `test_runtime_parts_fail_atomic_delete_of_archive_and_part_on_verify_failure` | Multi-GB partials remain after terminal failure. |
| 11 | `tests/test_settings.py` | `test_ui_language_invalid_value_falls_back_to_en` | Invalid locale reaches the UI. |
| 12 | `tests/test_runtime_manager.py` | `test_protocol_capabilities_ignores_device_metadata` | Device metadata is treated as a protocol feature. |
| 13 | `frontend/tests/i18n.test.mjs` | Retranslate persistent status/warning payloads after locale switch | Runtime language switch leaves old messages frozen. |
| 14 | `tests/test_updater.py` | `test_stale_part_larger_than_release_is_discarded` | Invalid resume offset loops or corrupts downloads. |
| 15 | `tests/test_runtime_manager.py` | `test_transcribe_array_removes_temp_npy_after_request` | Live temp `.npy` files accumulate. |

No files were modified by the audit. Validate each proposed test against the
current implementation before adding it; some overlap with findings in the
other reports.
