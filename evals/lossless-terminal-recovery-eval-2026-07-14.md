# Lossless terminal recovery eval — 2026-07-14

## Selection

OpenClaw PR #107419 was selected because silent terminal-output loss affects long-running agent trust, the merged implementation supplies concrete protocol evidence, and its core invariant fits a small deterministic fixture.

## Intent

Treat a live terminal sequence as a cumulative UTF-16 code-unit end offset. A client appends only a frame whose derived start equals its authoritative high-water; otherwise it stops live delivery, replaces stale output from an attach snapshot, adopts the snapshot high-water, and discards only delayed frames wholly covered by that boundary.

## Baseline / red proof

Before production code existed, the targeted behavior test could not import the contract:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_terminal_recovery.DroppedFrameRecoveryTests.test_dropped_unicode_frame_replays_authoritative_transcript_once -v
```

Observed output:

```text
test_terminal_recovery (unittest.loader._FailedTest) ... ERROR

======================================================================
ERROR: test_terminal_recovery (unittest.loader._FailedTest)
----------------------------------------------------------------------
ImportError: Failed to import test module: test_terminal_recovery
Traceback (most recent call last):
  File "/Library/Developer/CommandLineTools/Library/Frameworks/Python3.framework/Versions/3.9/lib/python3.9/unittest/loader.py", line 154, in loadTestsFromName
    module = __import__(module_name)
  File "tests/test_terminal_recovery.py", line 7, in <module>
    from terminal_recovery import (
ModuleNotFoundError: No module named 'terminal_recovery'

----------------------------------------------------------------------
Ran 1 test in 0.000s

FAILED (errors=1)
```

The retained naive baseline also shows the user-visible failure shape: appending a later frame after a dropped Unicode chunk and then appending the replay snapshot duplicates stale output. Its deterministic behavior reproduction failed as expected:

```bash
python3 - <<'PY'
chunks = ["A", "🙂", "tail"]
visible_after_gap = chunks[0] + chunks[2]
authoritative_replay = "".join(chunks)
naive_recovery = visible_after_gap + authoritative_replay
assert naive_recovery == authoritative_replay, (
    f"duplicate replay: {naive_recovery!r} != {authoritative_replay!r}"
)
PY
```

```text
Traceback (most recent call last):
  File "<stdin>", line 5, in <module>
AssertionError: duplicate replay: 'AtailA🙂tail' != 'A🙂tail'
```

Recovery must replace, not append.

## Green contract

`Frame` derives its start from the frame's UTF-16 length. `RecoveryClient` appends a contiguous frame, discards a frame wholly behind its high-water, and enters a fail-closed replay state for a forward gap or partial overlap. `replay` replaces the transcript and adopts its cumulative high-water; the snapshot may be shorter than the high-water because a server output ring can be trimmed.

Targeted recovery output:

```text
test_dropped_unicode_frame_replays_authoritative_transcript_once (tests.test_terminal_recovery.DroppedFrameRecoveryTests) ... ok

----------------------------------------------------------------------
Ran 1 test in 0.000s

OK
```

Focused boundary output:

```text
test_frame_offsets_are_cumulative_utf16_end_offsets (tests.test_terminal_recovery.OffsetBoundaryTests) ... ok
test_invalid_offsets_and_snapshots_are_rejected (tests.test_terminal_recovery.OffsetBoundaryTests) ... ok
test_partial_overlap_fails_closed_until_another_replay (tests.test_terminal_recovery.OffsetBoundaryTests) ... ok
test_split_surrogate_frames_preserve_wire_units (tests.test_terminal_recovery.OffsetBoundaryTests) ... ok
test_trimmed_ring_snapshot_can_have_larger_cumulative_high_water (tests.test_terminal_recovery.OffsetBoundaryTests) ... ok
test_utf16_units_match_javascript_string_offsets (tests.test_terminal_recovery.OffsetBoundaryTests) ... ok

----------------------------------------------------------------------
Ran 6 tests in 0.001s

OK
```

Project gate output:

```text
test_dropped_unicode_frame_replays_authoritative_transcript_once (tests.test_terminal_recovery.DroppedFrameRecoveryTests) ... ok
test_every_nonfinal_dropped_chunk_recovers_once (tests.test_terminal_recovery.DroppedFrameRecoveryTests) ... ok
test_naive_append_reproduction_duplicates_snapshot (tests.test_terminal_recovery.DroppedFrameRecoveryTests) ... ok
test_frame_offsets_are_cumulative_utf16_end_offsets (tests.test_terminal_recovery.OffsetBoundaryTests) ... ok
test_invalid_offsets_and_snapshots_are_rejected (tests.test_terminal_recovery.OffsetBoundaryTests) ... ok
test_partial_overlap_fails_closed_until_another_replay (tests.test_terminal_recovery.OffsetBoundaryTests) ... ok
test_split_surrogate_frames_preserve_wire_units (tests.test_terminal_recovery.OffsetBoundaryTests) ... ok
test_trimmed_ring_snapshot_can_have_larger_cumulative_high_water (tests.test_terminal_recovery.OffsetBoundaryTests) ... ok
test_utf16_units_match_javascript_string_offsets (tests.test_terminal_recovery.OffsetBoundaryTests) ... ok
test_witness_matches_checked_in_contract (tests.test_terminal_recovery.WitnessTests) ... ok

----------------------------------------------------------------------
Ran 10 tests in 0.001s

OK
```

Witness validation printed `PASS witness matches examples/expected_witness.json`. Compilation printed `PASS compileall`. Ruff printed `All checks passed!` and `3 files already formatted`. The isolated PEP 517 gate built `lossless_terminal_recovery_contract-0.1.0-py3-none-any.whl` successfully.

The publication pass versioned the vector, added a JSON Schema and file-consuming CLI mode, and expanded the suite to 14 test methods. A fresh isolated PEP 517 build produced `lossless_terminal_recovery_contract-0.1.0-py3-none-any.whl`; installing that wheel into a new Python 3.9 virtual environment verified the package name/version, module import, built-in witness, and `--check` entry point.

## Negative space and review

The spike does not patch or independently validate OpenClaw. It does not model WebSocket ordering, PTY ownership, output-ring mutation, terminal rendering, reconnect timing, stale-socket probing, protocol negotiation, persistence, or concurrent callbacks. It intentionally rejects partial overlaps instead of splicing unknown text. A terminal with no subsequent frame cannot infer that the final frame was lost; the integration still needs an attach/probe or exit boundary. Legacy clients lacking an authoritative attach high-water cannot use this arithmetic safely and need a separately capability-gated fallback.

Self-review found all changes contained inside the isolated spike, no placeholders, no secret-bearing fixture data, and no external state. The local test/witness is the replayable regression; a product-level case belongs in OpenClaw's browser terminal suite if upstream work is approved.

## Packaging and content angle

Package this as a tiny cross-implementation conformance vector: chunk text, UTF-16 start/end offsets, one dropped frame, one replay high-water, stale-frame disposition, and exact final transcript. Content angle: **“WebSocket ordered does not mean the UI saw every terminal character.”** Show the failed append trace beside the replacement trace; the useful lesson is that sequence values need both a unit and an authoritative snapshot boundary.

## One next action

Port `examples/expected_witness.json` into a source-blind fake-WebSocket test around OpenClaw's real terminal emulator replay callback, preserving the capability gate for legacy clients.
