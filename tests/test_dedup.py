import tempfile
import unittest
from pathlib import Path

from vocab.dedup import load_injected, save_injected, state_path


class DedupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_load_empty_when_no_state_file(self):
        self.assertEqual(load_injected(self.root, "session-A"), set())

    def test_save_then_load_roundtrip(self):
        save_injected(self.root, "session-A", {"Order", "Snapshot"})
        self.assertEqual(
            load_injected(self.root, "session-A"), {"Order", "Snapshot"}
        )

    def test_state_path_is_namespaced_by_session_id(self):
        p = state_path(self.root, "abc-123")
        self.assertEqual(p.name, "vocab-injected-abc-123.json")
        # Must live under .claude/state/.
        self.assertEqual(p.parent.name, "state")
        self.assertEqual(p.parent.parent.name, ".claude")

    def test_sessions_are_isolated(self):
        save_injected(self.root, "session-A", {"Order"})
        save_injected(self.root, "session-B", {"Snapshot"})
        self.assertEqual(load_injected(self.root, "session-A"), {"Order"})
        self.assertEqual(load_injected(self.root, "session-B"), {"Snapshot"})

    def test_save_creates_parent_dirs(self):
        # No .claude/state pre-created - save should mkdir -p.
        save_injected(self.root, "fresh", {"X"})
        self.assertTrue(state_path(self.root, "fresh").exists())


if __name__ == "__main__":
    unittest.main()
