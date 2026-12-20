import json
import pathlib
import tempfile
import unittest
from unittest import mock

import sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import output_publish


class PublishOutputsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.temp.name)
        self.rules = self.root / "rules"
        self.rules.mkdir()
        self.stage = self.root / "stage"
        self.stage.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def test_successful_multi_file_publish(self):
        old_a, old_b = self.rules / "a.txt", self.rules / "b.txt"
        old_a.write_text("old-a")
        old_b.write_text("old-b")
        new_a, new_b = self.stage / "a.txt", self.stage / "b.txt"
        new_a.write_text("new-a")
        new_b.write_text("new-b")

        output_publish.publish_outputs({new_a: old_a, new_b: old_b}, minimum_size=4)

        self.assertEqual(old_a.read_text(), "new-a")
        self.assertEqual(old_b.read_text(), "new-b")
        self.assertFalse((self.rules / output_publish.JOURNAL_NAME).exists())

    def test_rejects_small_staged_file_without_touching_destination(self):
        destination = self.rules / "rules.txt"
        destination.write_text("known-good")
        staged = self.stage / "rules.txt"
        staged.write_text("x")

        with self.assertRaises(RuntimeError):
            output_publish.publish_outputs({staged: destination}, minimum_size=10)

        self.assertEqual(destination.read_text(), "known-good")

    def test_recovers_interrupted_publish_to_previous_generation(self):
        destination_a = self.rules / "a.txt"
        destination_b = self.rules / "b.txt"
        destination_a.write_text("partially-new-a")
        # b.txt did not exist before the interrupted transaction.
        backup_dir = self.rules / ".publish-backup-test"
        backup_dir.mkdir()
        backup_a = backup_dir / "0"
        backup_a.write_text("old-a")
        journal = {
            "backup_dir": str(backup_dir),
            "entries": [
                {"destination": str(destination_a), "backup": str(backup_a)},
                {"destination": str(destination_b), "backup": None},
            ],
        }
        (self.rules / output_publish.JOURNAL_NAME).write_text(json.dumps(journal))

        self.assertTrue(output_publish.recover_pending_outputs(self.rules))
        self.assertEqual(destination_a.read_text(), "old-a")
        self.assertFalse(destination_b.exists())
        self.assertFalse((self.rules / output_publish.JOURNAL_NAME).exists())

    def test_rolls_back_on_replacement_error(self):
        destination_a = self.rules / "a.txt"
        destination_b = self.rules / "b.txt"
        destination_a.write_text("old-a")
        destination_b.write_text("old-b")
        staged_a = self.stage / "a.txt"
        staged_b = self.stage / "b.txt"
        staged_a.write_text("new-a")
        staged_b.write_text("new-b")

        real_replace = output_publish.os.replace
        calls = 0

        def fail_second_file(source, destination):
            nonlocal calls
            calls += 1
            # 1 = journal install, 2 = first staged output, 3 = second output.
            if calls == 3:
                raise OSError("simulated replacement failure")
            return real_replace(source, destination)

        with mock.patch.object(output_publish.os, "replace", side_effect=fail_second_file):
            with self.assertRaises(OSError):
                output_publish.publish_outputs(
                    {staged_a: destination_a, staged_b: destination_b}, minimum_size=4
                )

        self.assertEqual(destination_a.read_text(), "old-a")
        self.assertEqual(destination_b.read_text(), "old-b")
        self.assertFalse((self.rules / output_publish.JOURNAL_NAME).exists())


if __name__ == "__main__":
    unittest.main()
