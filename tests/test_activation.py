import tempfile
import unittest
from pathlib import Path

from vocab.activation import (
    activation_for_file,
    activation_from_text,
    active_dirs_path,
    load_active_dirs,
    save_active_dirs,
)
from vocab.matcher import load_glossaries


class StateFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_load_empty_when_no_state_file(self):
        self.assertEqual(load_active_dirs(self.root, "s1"), set())

    def test_save_then_load_roundtrip(self):
        d1 = self.root / "src" / "customer"
        d2 = self.root / "src" / "billing"
        d1.mkdir(parents=True)
        d2.mkdir(parents=True)
        save_active_dirs(self.root, "s1", {d1, d2})
        self.assertEqual(load_active_dirs(self.root, "s1"), {d1.resolve(), d2.resolve()})

    def test_state_path_is_namespaced_by_session(self):
        p = active_dirs_path(self.root, "abc-123")
        self.assertEqual(p.name, "vocab-active-dirs-abc-123.json")
        self.assertEqual(p.parent.name, "state")
        self.assertEqual(p.parent.parent.name, ".claude")

    def test_sessions_are_isolated(self):
        d = self.root / "src"
        d.mkdir()
        save_active_dirs(self.root, "A", {d})
        save_active_dirs(self.root, "B", set())
        self.assertEqual(load_active_dirs(self.root, "A"), {d.resolve()})
        self.assertEqual(load_active_dirs(self.root, "B"), set())


class ActivationForFileTests(unittest.TestCase):
    """activation_for_file walks file_path's parents up to (but not including) cwd,
    returning every dir in `glossary_dirs`. The repo root is excluded because
    root GLOSSARY.md is always-on, not progressive."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()

    def _touch(self, *parts):
        p = self.root.joinpath(*parts)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x")
        return p

    def _glossary_dirs(self):
        return set(load_glossaries(self.root))

    def test_no_glossary_files_returns_empty(self):
        f = self._touch("src", "customer", "foo.go")
        self.assertEqual(activation_for_file(f, self.root, self._glossary_dirs()), set())

    def test_activates_immediate_parent_when_it_has_glossary(self):
        self._touch("src", "customer", "GLOSSARY.md")
        f = self._touch("src", "customer", "foo.go")
        self.assertEqual(
            activation_for_file(f, self.root, self._glossary_dirs()),
            {(self.root / "src" / "customer").resolve()},
        )

    def test_activates_all_ancestor_glossary_dirs(self):
        self._touch("src", "GLOSSARY.md")
        self._touch("src", "customer", "GLOSSARY.md")
        f = self._touch("src", "customer", "orders", "checkout.go")
        self.assertEqual(
            activation_for_file(f, self.root, self._glossary_dirs()),
            {
                (self.root / "src").resolve(),
                (self.root / "src" / "customer").resolve(),
            },
        )

    def test_root_glossary_is_not_in_activation_set(self):
        # Root GLOSSARY.md is always-on by filter_terms; activation_for_file
        # must not include cwd even when glossary_dirs contains it.
        self._touch("GLOSSARY.md")
        self._touch("src", "customer", "GLOSSARY.md")
        f = self._touch("src", "customer", "foo.go")
        result = activation_for_file(f, self.root, self._glossary_dirs())
        self.assertNotIn(self.root, result)
        self.assertIn((self.root / "src" / "customer").resolve(), result)

    def test_file_outside_cwd_returns_empty(self):
        self._touch("src", "GLOSSARY.md")
        outside = Path("/tmp") / "elsewhere.go"
        self.assertEqual(activation_for_file(outside, self.root, self._glossary_dirs()), set())


class ActivationFromTextTests(unittest.TestCase):
    """activation_from_text scans `text` against each parsed sub-GLOSSARY.md
    and returns the parent dirs of those whose terms (canonical or synonym)
    appear. Root GLOSSARY.md is excluded - it's always-on."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        (self.root / "GLOSSARY.md").write_text(
            "## RootTerm\nThe root definition.\n"
        )
        (self.root / "src" / "customer").mkdir(parents=True)
        (self.root / "src" / "customer" / "GLOSSARY.md").write_text(
            "## Invoice\nA formal request for payment.\n\n_Synonyms_: bill\n"
        )
        (self.root / "src" / "billing").mkdir(parents=True)
        (self.root / "src" / "billing" / "GLOSSARY.md").write_text(
            "## Ledger\nThe canonical record of account postings.\n"
        )
        self.parsed = load_glossaries(self.root)

    def test_text_mentioning_sub_term_activates_its_dir(self):
        self.assertEqual(
            activation_from_text("Tell me about Invoice", self.root, self.parsed),
            {(self.root / "src" / "customer").resolve()},
        )

    def test_text_mentioning_synonym_activates_dir(self):
        self.assertEqual(
            activation_from_text("send the bill", self.root, self.parsed),
            {(self.root / "src" / "customer").resolve()},
        )

    def test_text_mentioning_root_term_does_not_return_root(self):
        self.assertEqual(
            activation_from_text("about RootTerm", self.root, self.parsed),
            set(),
        )

    def test_text_mentioning_terms_from_multiple_sub_dirs(self):
        self.assertEqual(
            activation_from_text("Invoice and Ledger together", self.root, self.parsed),
            {
                (self.root / "src" / "customer").resolve(),
                (self.root / "src" / "billing").resolve(),
            },
        )

    def test_text_with_no_matches_returns_empty(self):
        self.assertEqual(
            activation_from_text("nothing relevant here", self.root, self.parsed),
            set(),
        )


if __name__ == "__main__":
    unittest.main()
