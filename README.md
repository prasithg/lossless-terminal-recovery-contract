# Lossless Terminal Recovery Contract

A dependency-free, versioned conformance vector for streamed terminals that can look connected while a client has silently missed output. It is designed for implementers to port into browser, server, and protocol test suites—not as another terminal transport library.

The contract gives every live frame a cumulative **UTF-16 code-unit end offset**, matching JavaScript string semantics:

- derive each frame's start as `end_offset - utf16_units(data)`;
- append only when that start equals the client's authoritative high-water;
- detect a gap instead of displaying an incomplete frame;
- replace stale emulator output from an authoritative attach snapshot;
- set the client's high-water to the snapshot boundary, even when the server ring is trimmed; and
- discard delayed frames fully covered by that boundary while rejecting partial overlap.

## Why this contract exists

WebSocket ordering only orders frames that reach the client callback. If one frame is lost elsewhere in the delivery path, naively appending a later attach snapshot duplicates stale text. A sequence is useful only when its unit and authoritative replay boundary are explicit.

## Install and run

```bash
git clone https://github.com/prasithg/lossless-terminal-recovery-contract.git
cd lossless-terminal-recovery-contract
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .

# Print the built-in deterministic witness.
lossless-terminal-recovery-contract

# Validate the checked-in cross-implementation vector.
lossless-terminal-recovery-contract --check examples/expected_witness.json

# Run the complete dependency-free suite.
python -m unittest discover -s tests -v
```

The witness contains one dropped Unicode frame, one authoritative replacement, one delayed-frame discard, and an exact final transcript.

## Versioned wire vector

[`examples/expected_witness.json`](examples/expected_witness.json) is the portable artifact. [`examples/witness.schema.json`](examples/witness.schema.json) describes its JSON shape.

| Field | Contract |
| --- | --- |
| `schema_version` | `1`; validators fail closed on unknown versions |
| `sequence.unit` | UTF-16 code units, matching JavaScript string offsets |
| `sequence.offset_semantics` | cumulative terminal-wide end offset |
| `snapshot.semantics` | authoritative replacement, never append |
| `snapshot.high_water_semantics` | cumulative terminal end, even when retained snapshot text is trimmed |
| `expected_dispositions` | exact ordered outcomes demonstrated by `events` |

Minimal library use:

```python
from terminal_recovery import Frame, RecoveryClient

client = RecoveryClient()
assert client.accept(Frame("A", end_offset=1)) == "appended"
assert client.accept(Frame("tail", end_offset=6)) == "gap"
client.replay("A🙂tail", high_water=7)
```

## Integration shape

Have the server increment a terminal-wide sequence by the UTF-16 length of every emitted chunk and attach the cumulative end value to each live frame. Return the same terminal sequence as the high-water for an authoritative attach snapshot. On a gap, stop appending live frames, reset the terminal emulator through its replay hook, set the expected sequence to the returned high-water, and discard only frames wholly covered by that boundary. Capability-gate this path; a legacy counter without a snapshot high-water cannot prove continuity.

## Scope and security boundary

This is a local protocol fixture, not an OpenClaw patch. It does not implement a WebSocket, PTY, terminal emulator, output ring, reconnect loop, stale-socket probe, protocol negotiation, ANSI rendering, storage, or concurrency. Python strings cannot naturally slice an astral character between its surrogate halves, but `utf16_units` uses `surrogatepass` and tests isolated halves to preserve JavaScript offset semantics. A real browser integration still needs source-blind fake-WebSocket coverage around its emulator reset callback.

The CLI reads local JSON into memory and is intended for trusted conformance fixtures, not unbounded uploads or a network-facing validation service. It never opens a socket, starts a process, writes terminal state, or reads environment credentials. See [SECURITY.md](SECURITY.md) for trust boundaries and vulnerability reporting.

## Provenance and license

This fixture distills the recovery contract from the merged [openclaw/openclaw#107419](https://github.com/openclaw/openclaw/pull/107419). The repository is an independent conformance artifact, not an OpenClaw patch or compatibility claim. Licensed under the [MIT License](LICENSE).
