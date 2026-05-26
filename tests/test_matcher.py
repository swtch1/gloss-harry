import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from textwrap import dedent

from vocab.matcher import (
    Term,
    filter_terms,
    find_matches,
    load_glossaries,
    parse_glossary,
)


SAMPLE = dedent(
    """\
    # Sample glossary

    ## Order
    A customer's request to purchase one or more products.

    _Synonyms_: Purchase, transaction

    ## RRPair
    Internal representation of a single recorded request/response.

    _Synonyms_: trace, exchange

    ## MaterializationCascade
    Chain of dependent recomputations triggered by a snapshot refresh.

    ## Snapshot
    Point-in-time copy of state used for replay.

    _Synonyms_: dump
    """
)


class ParseTests(unittest.TestCase):
    def test_parses_primary_and_definition(self):
        terms = parse_glossary(SAMPLE)
        order = next(t for t in terms if t.canonical == "Order")
        self.assertEqual(
            order.definition,
            "A customer's request to purchase one or more products.",
        )

    def test_parses_synonyms(self):
        terms = parse_glossary(SAMPLE)
        order = next(t for t in terms if t.canonical == "Order")
        self.assertEqual(order.synonyms, ["Purchase", "transaction"])

    def test_term_without_synonyms_line(self):
        terms = parse_glossary(SAMPLE)
        mc = next(t for t in terms if t.canonical == "MaterializationCascade")
        self.assertEqual(mc.synonyms, [])

    def test_finds_all_terms(self):
        terms = parse_glossary(SAMPLE)
        names = {t.canonical for t in terms}
        self.assertEqual(
            names, {"Order", "RRPair", "MaterializationCascade", "Snapshot"}
        )

    def test_definition_preserves_multi_line_body(self):
        body = dedent(
            """\
            ## Order
            First paragraph of the definition.

            Second paragraph after a blank line.
            - bullet one
            - bullet two
            """
        )
        terms = parse_glossary(body)
        self.assertEqual(len(terms), 1)
        self.assertEqual(
            terms[0].definition,
            "First paragraph of the definition.\n\n"
            "Second paragraph after a blank line.\n"
            "- bullet one\n"
            "- bullet two",
        )

    def test_intro_prose_above_first_header_is_ignored(self):
        body = dedent(
            """\
            # Title

            Prose intro that should not become a term.

            ## RealTerm
            The actual definition.
            """
        )
        terms = parse_glossary(body)
        self.assertEqual([t.canonical for t in terms], ["RealTerm"])

    def test_code_fence_inside_definition_does_not_split_term(self):
        body = dedent(
            """\
            ## ApiRoute
            Our REST endpoint. Example:

            ```python
            ## /api/v1/orders  <- python comment, not a glossary header
            def get_orders(): ...
            ```
            """
        )
        terms = parse_glossary(body)
        self.assertEqual([t.canonical for t in terms], ["ApiRoute"])
        self.assertIn("## /api/v1/orders", terms[0].definition)
        self.assertIn("def get_orders()", terms[0].definition)

    def test_definition_preserves_sub_headers(self):
        body = dedent(
            """\
            ## Order
            A customer's request.

            ### Examples
            - first
            - second
            """
        )
        terms = parse_glossary(body)
        self.assertEqual([t.canonical for t in terms], ["Order"])
        self.assertIn("### Examples", terms[0].definition)
        self.assertIn("- first", terms[0].definition)

    def test_empty_body_warns_to_stderr_and_skips(self):
        body = dedent(
            """\
            ## EmptyOne

            ## RealOne
            Has a body.
            """
        )
        buf = io.StringIO()
        with redirect_stderr(buf):
            terms = parse_glossary(body, source="fixture.md")
        self.assertEqual([t.canonical for t in terms], ["RealOne"])
        err = buf.getvalue()
        self.assertIn("EmptyOne", err)
        self.assertIn("fixture.md", err)


class MatchTests(unittest.TestCase):
    def setUp(self):
        self.terms = parse_glossary(SAMPLE)

    def _names(self, text):
        return sorted(t.canonical for t in find_matches(text, self.terms))

    def test_uppercase_primary_is_case_sensitive(self):
        # Order has uppercase O -> matches only "Order", not "order".
        self.assertEqual(self._names("I placed an Order yesterday."), ["Order"])
        self.assertEqual(self._names("I placed an order yesterday."), [])

    def test_camelcase_primary_is_case_sensitive(self):
        self.assertEqual(self._names("Check the RRPair file."), ["RRPair"])
        self.assertEqual(self._names("check the rrpair file."), [])

    def test_uppercase_synonym_is_case_sensitive(self):
        # "Purchase" (capital P) is a synonym -> matches only "Purchase".
        self.assertEqual(self._names("Purchase complete."), ["Order"])
        self.assertEqual(self._names("purchase complete."), [])

    def test_lowercase_synonym_matches_any_case(self):
        # "transaction" is lowercase -> matches any casing in text.
        self.assertEqual(self._names("The transaction went through."), ["Order"])
        self.assertEqual(self._names("The Transaction went through."), ["Order"])
        self.assertEqual(self._names("THE TRANSACTION WENT THROUGH."), ["Order"])

    def test_word_boundary(self):
        # "Orders" should not match "Order".
        self.assertEqual(self._names("Orders are great."), [])

    def test_multiple_matches_dedup_by_canonical(self):
        text = "Order. Purchase. transaction."
        self.assertEqual(self._names(text), ["Order"])

    def test_no_match(self):
        self.assertEqual(self._names("Nothing relevant here."), [])

    def test_term_dataclass_fields(self):
        t = Term(canonical="X", definition="Y", synonyms=["z"])
        self.assertEqual(t.canonical, "X")
        self.assertEqual(t.definition, "Y")
        self.assertEqual(t.synonyms, ["z"])


class LoadAndFilterTests(unittest.TestCase):
    """load_glossaries reads every GLOSSARY.md once; filter_terms keeps
    the root entry plus entries whose dir is in active_dirs."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        (self.root / "GLOSSARY.md").write_text(
            "## RootTerm\nRoot-level definition.\n"
        )
        sub = self.root / "src" / "customer"
        sub.mkdir(parents=True)
        (sub / "GLOSSARY.md").write_text(
            "## SubTerm\nCustomer module definition.\n"
        )

    def _names(self, terms):
        return {t.canonical for t in terms}

    def test_load_glossaries_includes_all(self):
        parsed = load_glossaries(self.root)
        names = {term.canonical for terms in parsed.values() for term in terms}
        self.assertEqual(names, {"RootTerm", "SubTerm"})

    def test_load_glossaries_keys_are_resolved_parent_dirs(self):
        parsed = load_glossaries(self.root)
        self.assertIn(self.root, parsed)
        self.assertIn((self.root / "src" / "customer").resolve(), parsed)

    def test_empty_active_set_still_keeps_root(self):
        parsed = load_glossaries(self.root)
        self.assertEqual(
            self._names(filter_terms(parsed, self.root, set())),
            {"RootTerm"},
        )

    def test_active_dir_includes_its_subterm(self):
        parsed = load_glossaries(self.root)
        active = {(self.root / "src" / "customer").resolve()}
        self.assertEqual(
            self._names(filter_terms(parsed, self.root, active)),
            {"RootTerm", "SubTerm"},
        )

    def test_unrelated_active_dir_does_not_leak_subterm(self):
        parsed = load_glossaries(self.root)
        active = {(self.root / "src" / "elsewhere").resolve()}
        self.assertEqual(
            self._names(filter_terms(parsed, self.root, active)),
            {"RootTerm"},
        )

    def test_inactive_file_does_not_shadow_active_file_with_same_canonical(self):
        cust = self.root / "src" / "customer"
        bill = self.root / "src" / "billing"
        bill.mkdir(parents=True)
        # Customer sorts before billing alphabetically; without dedup-after-
        # filter, customer would shadow billing's Invoice and Invoice would
        # vanish from the output entirely.
        cust_glossary = cust / "GLOSSARY.md"
        cust_glossary.write_text(
            cust_glossary.read_text()
            + "\n## Invoice\nCustomer-flavored invoice.\n"
        )
        (bill / "GLOSSARY.md").write_text(
            "## Invoice\nBilling-flavored invoice.\n"
        )
        parsed = load_glossaries(self.root)
        active = {bill.resolve()}
        result = filter_terms(parsed, self.root, active)
        invoice = next(t for t in result if t.canonical == "Invoice")
        self.assertEqual(invoice.definition, "Billing-flavored invoice.")


if __name__ == "__main__":
    unittest.main()
