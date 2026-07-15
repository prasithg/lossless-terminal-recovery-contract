from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence


SCHEMA_VERSION = 1
SEQUENCE_UNIT = "utf16_code_units"
SNAPSHOT_SEMANTICS = "authoritative_replace"
EXPECTED_DISPOSITIONS = (
    "appended",
    "gap",
    "replaced",
    "discarded",
    "appended",
    "appended",
)


def utf16_units(text: str) -> int:
    """Return JavaScript-compatible UTF-16 code-unit length."""

    return len(text.encode("utf-16-le", errors="surrogatepass")) // 2


@dataclass(frozen=True)
class Frame:
    """One live terminal chunk with its cumulative UTF-16 end offset."""

    data: str
    end_offset: int

    def __post_init__(self) -> None:
        if self.end_offset < 0:
            raise ValueError("end_offset must be non-negative")
        if self.start_offset < 0:
            raise ValueError("frame starts before offset zero")

    @property
    def start_offset(self) -> int:
        return self.end_offset - utf16_units(self.data)


class RecoveryClient:
    """Fail-closed client for live frames plus authoritative replay snapshots."""

    def __init__(self) -> None:
        self.transcript = ""
        self.expected_end = 0
        self.needs_replay = False
        self.replay_count = 0

    def accept(self, frame: Frame) -> str:
        if self.needs_replay:
            return "awaiting_replay"
        if frame.end_offset <= self.expected_end:
            return "discarded"
        if frame.start_offset != self.expected_end:
            self.needs_replay = True
            return "gap"

        self.transcript += frame.data
        self.expected_end = frame.end_offset
        return "appended"

    def replay(self, snapshot: str, high_water: int) -> None:
        if high_water < 0:
            raise ValueError("high_water must be non-negative")
        if utf16_units(snapshot) > high_water:
            raise ValueError("snapshot UTF-16 length exceeds high_water")

        self.transcript = snapshot
        self.expected_end = high_water
        self.needs_replay = False
        self.replay_count += 1


def make_frames(chunks: Iterable[str], start_offset: int = 0) -> List[Frame]:
    if start_offset < 0:
        raise ValueError("start_offset must be non-negative")

    offset = start_offset
    frames: List[Frame] = []
    for chunk in chunks:
        offset += utf16_units(chunk)
        frames.append(Frame(chunk, offset))
    return frames


def build_witness() -> Dict[str, Any]:
    chunks = ["A", "🙂", "e\u0301", "\x1b[31m", "Z"]
    frames = make_frames(chunks)
    client = RecoveryClient()
    events: List[Dict[str, Any]] = []

    def record(action: str, outcome: str) -> None:
        events.append(
            {
                "action": action,
                "outcome": outcome,
                "expected_end": client.expected_end,
                "needs_replay": client.needs_replay,
            }
        )

    record("accept:0", client.accept(frames[0]))
    record("accept:2", client.accept(frames[2]))
    client.replay("".join(chunks[:3]), frames[2].end_offset)
    record("replay:0-2", "replaced")
    record("accept-stale:1", client.accept(frames[1]))
    record("accept:3", client.accept(frames[3]))
    record("accept:4", client.accept(frames[4]))

    return {
        "schema_version": SCHEMA_VERSION,
        "sequence": {
            "unit": SEQUENCE_UNIT,
            "offset_semantics": "cumulative_end",
        },
        "snapshot": {
            "semantics": SNAPSHOT_SEMANTICS,
            "high_water_semantics": "terminal_cumulative_end",
        },
        "expected_dispositions": list(EXPECTED_DISPOSITIONS),
        "frames": [
            {
                "data": frame.data,
                "start_offset": frame.start_offset,
                "end_offset": frame.end_offset,
            }
            for frame in frames
        ],
        "events": events,
        "result": {
            "transcript": client.transcript,
            "expected_end": client.expected_end,
            "replay_count": client.replay_count,
        },
    }


def validate_witness(witness: Dict[str, Any]) -> None:
    schema_version = witness.get("schema_version")
    if type(schema_version) is not int or schema_version != SCHEMA_VERSION:
        raise ValueError(f"unsupported schema_version; expected {SCHEMA_VERSION}")

    sequence = witness.get("sequence")
    if not isinstance(sequence, dict) or sequence.get("unit") != SEQUENCE_UNIT:
        raise ValueError("witness uses the wrong sequence unit")
    if sequence.get("offset_semantics") != "cumulative_end":
        raise ValueError("witness uses the wrong offset semantics")

    snapshot = witness.get("snapshot")
    if not isinstance(snapshot, dict):
        raise ValueError("witness snapshot contract is missing")
    if snapshot.get("semantics") != SNAPSHOT_SEMANTICS:
        raise ValueError("witness uses the wrong snapshot semantics")
    if snapshot.get("high_water_semantics") != "terminal_cumulative_end":
        raise ValueError("witness uses the wrong snapshot high-water semantics")

    if witness.get("expected_dispositions") != list(EXPECTED_DISPOSITIONS):
        raise ValueError("witness expected dispositions do not match this contract")

    raw_frames = witness.get("frames")
    if not isinstance(raw_frames, list) or not raw_frames:
        raise ValueError("witness must contain frames")

    prior_end = 0
    truth_parts: List[str] = []
    for raw in raw_frames:
        if not isinstance(raw, dict):
            raise ValueError("frame witness must be an object")
        data = raw.get("data")
        start = raw.get("start_offset")
        end = raw.get("end_offset")
        if (
            not isinstance(data, str)
            or type(start) is not int
            or type(end) is not int
        ):
            raise ValueError("frame witness fields have invalid types")
        if start != prior_end or end - start != utf16_units(data):
            raise ValueError("frame witness offsets are not contiguous UTF-16 units")
        prior_end = end
        truth_parts.append(data)

    result = witness.get("result")
    if not isinstance(result, dict):
        raise ValueError("witness result is missing")
    if result.get("transcript") != "".join(truth_parts):
        raise ValueError("recovered transcript does not equal server truth")
    result_end = result.get("expected_end")
    if type(result_end) is not int or result_end != prior_end:
        raise ValueError("recovered high-water does not equal server truth")
    replay_count = result.get("replay_count")
    if type(replay_count) is not int or replay_count != 1:
        raise ValueError("witness must recover with exactly one replay")

    events = witness.get("events")
    if not isinstance(events, list) or not all(
        isinstance(event, dict) for event in events
    ):
        raise ValueError("witness events must be objects")
    outcomes = [event.get("outcome") for event in events]
    if outcomes != list(EXPECTED_DISPOSITIONS):
        raise ValueError("witness does not prove gap, replacement, and stale discard")


def load_witness(path: Path) -> Dict[str, Any]:
    try:
        witness = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot read witness {path}: {error}") from error
    if not isinstance(witness, dict):
        raise ValueError("witness root must be an object")
    return witness


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate the lossless terminal recovery conformance witness."
    )
    parser.add_argument(
        "--check",
        type=Path,
        metavar="WITNESS.json",
        help="validate an existing witness instead of printing the built-in vector",
    )
    args = parser.parse_args(argv)

    if args.check is not None:
        try:
            witness = load_witness(args.check)
            validate_witness(witness)
        except ValueError as error:
            parser.error(str(error))
        print(f"PASS {args.check}")
        return 0

    witness = build_witness()
    validate_witness(witness)
    print(json.dumps(witness, indent=2, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
