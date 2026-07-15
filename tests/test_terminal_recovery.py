from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from terminal_recovery import (
    Frame,
    RecoveryClient,
    build_witness,
    load_witness,
    main,
    make_frames,
    utf16_units,
    validate_witness,
)


class DroppedFrameRecoveryTests(unittest.TestCase):
    def test_dropped_unicode_frame_replays_authoritative_transcript_once(self) -> None:
        chunks = ["A", "🙂", "e\u0301", "\x1b[31m", "Z"]
        frames = make_frames(chunks)
        client = RecoveryClient()

        self.assertEqual(client.accept(frames[0]), "appended")
        self.assertEqual(client.accept(frames[2]), "gap")
        self.assertTrue(client.needs_replay)

        snapshot = "".join(chunks[:3])
        client.replay(snapshot, frames[2].end_offset)
        self.assertEqual(client.accept(frames[1]), "discarded")
        self.assertEqual(client.accept(frames[3]), "appended")
        self.assertEqual(client.accept(frames[4]), "appended")

        self.assertEqual(client.transcript, "".join(chunks))
        self.assertEqual(client.expected_end, frames[-1].end_offset)
        self.assertEqual(client.replay_count, 1)

    def test_naive_append_reproduction_duplicates_snapshot(self) -> None:
        chunks = ["A", "🙂", "tail"]
        frames = make_frames(chunks)
        naive_output = chunks[0] + chunks[2]
        replay_snapshot = "".join(chunks)

        naive_output += replay_snapshot

        self.assertNotEqual(naive_output, replay_snapshot)
        self.assertEqual(frames[2].start_offset, utf16_units(chunks[0] + chunks[1]))

    def test_every_nonfinal_dropped_chunk_recovers_once(self) -> None:
        chunks = ["p", "🙂", "e\u0301", "\x1b[2J", "終", "done"]
        frames = make_frames(chunks)
        truth = "".join(chunks)

        for dropped_index in range(len(frames) - 1):
            with self.subTest(dropped_index=dropped_index):
                client = RecoveryClient()
                for frame in frames[:dropped_index]:
                    self.assertEqual(client.accept(frame), "appended")

                trigger = frames[dropped_index + 1]
                self.assertEqual(client.accept(trigger), "gap")
                client.replay(
                    "".join(chunks[: dropped_index + 2]),
                    trigger.end_offset,
                )
                self.assertEqual(client.accept(frames[dropped_index]), "discarded")
                for frame in frames[dropped_index + 2 :]:
                    self.assertEqual(client.accept(frame), "appended")

                self.assertEqual(client.transcript, truth)
                self.assertEqual(client.replay_count, 1)


class OffsetBoundaryTests(unittest.TestCase):
    def test_utf16_units_match_javascript_string_offsets(self) -> None:
        self.assertEqual(utf16_units("A"), 1)
        self.assertEqual(utf16_units("🙂"), 2)
        self.assertEqual(utf16_units("e\u0301"), 2)
        self.assertEqual(utf16_units("\x1b[31m"), 5)
        self.assertEqual(utf16_units("\ud83d"), 1)
        self.assertEqual(utf16_units("\ude42"), 1)

    def test_frame_offsets_are_cumulative_utf16_end_offsets(self) -> None:
        frames = make_frames(["A", "🙂", "Z"], start_offset=10)
        self.assertEqual(
            [(frame.start_offset, frame.end_offset) for frame in frames],
            [(10, 11), (11, 13), (13, 14)],
        )

    def test_split_surrogate_frames_preserve_wire_units(self) -> None:
        client = RecoveryClient()
        frames = make_frames(["\ud83d", "\ude42", "!"])

        self.assertEqual([client.accept(frame) for frame in frames], ["appended"] * 3)
        self.assertEqual([frame.end_offset for frame in frames], [1, 2, 3])
        self.assertEqual(
            client.transcript.encode("utf-16-le", errors="surrogatepass"),
            "🙂!".encode("utf-16-le"),
        )

    def test_trimmed_ring_snapshot_can_have_larger_cumulative_high_water(self) -> None:
        client = RecoveryClient()

        client.replay("retained tail", high_water=100)
        next_frame = Frame("!", end_offset=101)

        self.assertEqual(client.accept(next_frame), "appended")
        self.assertEqual(client.transcript, "retained tail!")

    def test_partial_overlap_fails_closed_until_another_replay(self) -> None:
        client = RecoveryClient()
        client.replay("truth", high_water=5)

        self.assertEqual(client.accept(Frame("overlap", end_offset=8)), "gap")
        self.assertTrue(client.needs_replay)
        self.assertEqual(client.transcript, "truth")
        self.assertEqual(
            client.accept(Frame("later", end_offset=13)), "awaiting_replay"
        )

    def test_invalid_offsets_and_snapshots_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "end_offset"):
            Frame("x", end_offset=-1)
        with self.assertRaisesRegex(ValueError, "starts before offset zero"):
            Frame("🙂", end_offset=1)

        client = RecoveryClient()
        with self.assertRaisesRegex(ValueError, "high_water"):
            client.replay("too long", high_water=1)


class WitnessTests(unittest.TestCase):
    def test_witness_matches_checked_in_contract(self) -> None:
        witness = build_witness()
        validate_witness(witness)
        expected_path = Path(__file__).parents[1] / "examples" / "expected_witness.json"
        expected = json.loads(expected_path.read_text(encoding="utf-8"))
        self.assertEqual(witness, expected)

    def test_checked_in_witness_is_accepted_by_cli_mode(self) -> None:
        expected_path = Path(__file__).parents[1] / "examples" / "expected_witness.json"
        self.assertEqual(main(["--check", str(expected_path)]), 0)
        self.assertEqual(load_witness(expected_path), build_witness())

    def test_unknown_schema_version_fails_closed(self) -> None:
        witness = build_witness()
        witness["schema_version"] = 2
        with self.assertRaisesRegex(ValueError, "schema_version"):
            validate_witness(witness)

    def test_non_object_witness_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "invalid.json"
            path.write_text("[]", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "root must be an object"):
                load_witness(path)

    def test_cli_rejects_boolean_offsets_without_traceback(self) -> None:
        witness = build_witness()
        witness["frames"][0]["end_offset"] = True
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "invalid.json"
            path.write_text(json.dumps(witness), encoding="utf-8")
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                with self.assertRaisesRegex(SystemExit, "2"):
                    main(["--check", str(path)])
            self.assertIn("invalid types", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
