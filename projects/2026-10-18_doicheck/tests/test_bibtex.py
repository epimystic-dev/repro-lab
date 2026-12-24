"""Tests for the BibTeX parser."""

from __future__ import annotations

import time
import unittest
from unittest import mock

from doicheck import bibtex
from doicheck.bibtex import parse_bibtex
from tests.support import rule_ids, scan_string


class ParseTests(unittest.TestCase):
    def test_simple_entry(self):
        text = (
            "@article{smith2020,\n"
            "  author = {Smith, A.},\n"
            "  title = {A paper},\n"
            "  journal = {J},\n"
            "  year = {2020}\n"
            "}\n"
        )
        entries = parse_bibtex(text)
        self.assertEqual(len(entries), 1)
        e = entries[0]
        self.assertEqual(e.entry_type, "article")
        self.assertEqual(e.key, "smith2020")
        self.assertEqual(e.fields["author"], "Smith, A.")
        self.assertEqual(e.fields["year"], "2020")
        self.assertGreater(e.line, 0)

    def test_field_lines_when_the_key_has_its_own_line(self):
        text = "@misc{\n  key,\n  title = {A},\n  note = {B\n    C}\n}\n"
        e = parse_bibtex(text)[0]
        self.assertEqual(e.field_lines, {"title": 3, "note": 4})
        self.assertEqual(e.field_end_lines, {"title": 3, "note": 5})

    def test_two_entries(self):
        text = (
            "@article{one, title = {A}}\n"
            "@book{two, title = {B}, publisher = {P}, year = {2020}}\n"
        )
        entries = parse_bibtex(text)
        self.assertEqual([e.entry_type for e in entries], ["article", "book"])
        self.assertEqual([e.key for e in entries], ["one", "two"])

    def test_quoted_values(self):
        text = '@article{a, title = "A paper", year = "2020"}\n'
        entries = parse_bibtex(text)
        self.assertEqual(entries[0].fields["title"], "A paper")

    def test_percent_comment_skipped(self):
        text = (
            "% this is a comment with @article in it\n"
            "@article{keep, title = {kept}}\n"
        )
        entries = parse_bibtex(text)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].key, "keep")

    def test_nested_braces_preserved(self):
        text = "@article{nested, title = {A {paper} with braces}}\n"
        entries = parse_bibtex(text)
        self.assertEqual(
            entries[0].fields["title"], "A {paper} with braces")

    def test_unbalanced_detected(self):
        text = "@article{bad, title = {A {paper}}\n"
        entries = parse_bibtex(text)
        # The outer brace balancing of the entry fails - parse_bibtex
        # should recover gracefully (zero or one entry).
        # Either way, nothing should raise.
        self.assertIsNotNone(entries)

    def test_unterminated_entry_flagged(self):
        # Entry body never closes - common BibTeX failure that
        # silently truncates downstream fields.
        text = (
            "@article{bad,\n"
            "  title = {A paper with {unbalanced\n"
            "  year = {2020}\n"
        )
        entries = parse_bibtex(text)
        self.assertEqual(len(entries), 1)
        self.assertIn("<entry>", entries[0].unbalanced_fields)

    def test_parenthesised_entry(self):
        text = "@article(parened, title = {A})\n"
        entries = parse_bibtex(text)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].key, "parened")

    def test_string_pseudo_entry_skipped(self):
        # @string is a macro-definition command per the BibTeX user's
        # guide, not a bibliographic entry; it must not appear in the
        # parser output as an entry with a cite-key-shaped payload.
        text = '@string{jcacm = "Communications of the ACM"}\n'
        entries = parse_bibtex(text)
        self.assertEqual(entries, [])

    def test_preamble_pseudo_entry_skipped(self):
        text = '@preamble{" \\newcommand{\\noopsort}[1]{} "}\n'
        entries = parse_bibtex(text)
        self.assertEqual(entries, [])

    def test_comment_pseudo_entry_skipped(self):
        # A @comment body may contain commas; nothing inside it is a key.
        text = "@comment{some notes, including commas and @article tokens}\n"
        entries = parse_bibtex(text)
        self.assertEqual(entries, [])

    def test_string_case_insensitive(self):
        # BibTeX entry types are case-insensitive; the parser lowercases
        # the type for the REQUIRED_FIELDS lookup, so pseudo-entry
        # detection must honor the same casing.
        text = '@STRING{jcacm = "CACM"}\n@String{jipd = "JIPD"}\n'
        entries = parse_bibtex(text)
        self.assertEqual(entries, [])

    def test_pseudo_entries_do_not_swallow_following_article(self):
        # A @string prelude followed by a real @article must still parse
        # the article correctly - i.e. we advance past the pseudo-entry
        # span, not past a single character.
        text = (
            '@string{jcacm = "Communications of the ACM"}\n'
            '@string{jtse = "Trans. Software Eng."}\n'
            "@article{smith2020,\n"
            "  author = {Smith, A.},\n"
            "  title = {A paper},\n"
            "  journal = jcacm,\n"
            "  year = {2020}\n"
            "}\n"
        )
        entries = parse_bibtex(text)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].entry_type, "article")
        self.assertEqual(entries[0].key, "smith2020")
        self.assertEqual(entries[0].fields["year"], "2020")

    def test_string_with_parens_skipped(self):
        # Pseudo-entries also accept the paren shell.
        text = '@string(jcacm = "CACM")\n'
        entries = parse_bibtex(text)
        self.assertEqual(entries, [])

    def test_quoted_concat_preserves_following_fields(self):
        # Regression: a quoted value followed by '#' concatenation must
        # not swallow the fields that come after it. Before this fix the
        # parser read "Hello", did not recognise '#' in the comma-skip
        # loop, failed to read a next field name, and silently dropped
        # author / journal / year.
        text = (
            "@article{foo,\n"
            '  title = "Hello" # " World",\n'
            '  author = "Smith, J.",\n'
            '  journal = "IEEE",\n'
            "  year = 2024\n"
            "}\n"
        )
        entries = parse_bibtex(text)
        self.assertEqual(len(entries), 1)
        e = entries[0]
        self.assertEqual(
            sorted(e.fields.keys()),
            ["author", "journal", "title", "year"],
        )

    def test_quoted_concat_joins_string_components(self):
        # The '#' operator concatenates string components per the BibTeX
        # user's guide; " Hello" # " World" is the single string
        # "Hello World".
        text = (
            "@article{foo,\n"
            '  title = "Hello" # " World"\n'
            "}\n"
        )
        entries = parse_bibtex(text)
        self.assertEqual(entries[0].fields["title"], "Hello World")

    def test_braced_concat_joins_components(self):
        # Braced components also participate in concatenation.
        text = (
            "@article{foo,\n"
            '  title = {A} # {B} # {C},\n'
            "  year = 2024\n"
            "}\n"
        )
        entries = parse_bibtex(text)
        self.assertEqual(entries[0].fields["title"], "ABC")
        self.assertEqual(entries[0].fields["year"], "2024")

    def test_quoted_then_macro_concat(self):
        # A quoted prefix followed by a macro reference must not drop
        # the comma that separates the field from the next one. The
        # macro name is preserved verbatim (this is a hygiene linter
        # and does not resolve macros).
        text = (
            '@string{iet = "Inst. of Engineering Technology"}\n'
            "@article{foo,\n"
            '  journal = "Prefix: " # iet,\n'
            '  year = 2024\n'
            "}\n"
        )
        entries = parse_bibtex(text)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].fields["journal"], "Prefix: iet")
        self.assertEqual(entries[0].fields["year"], "2024")

    def test_concat_spanning_newline(self):
        # BibTeX allows whitespace (including newlines) around '#'.
        text = (
            "@article{foo,\n"
            '  title = "A"\n'
            '         # " paper",\n'
            '  author = "X"\n'
            "}\n"
        )
        entries = parse_bibtex(text)
        self.assertEqual(entries[0].fields["title"], "A paper")
        self.assertEqual(entries[0].fields["author"], "X")

    def test_bare_macro_concat_followed_by_string(self):
        # Macro-name-first concatenation reaches the comma via the bare
        # branch's "read until comma or newline" logic even without the
        # fix, but the test documents the intended behavior so a future
        # refactor of the bare branch cannot regress field preservation.
        text = (
            '@string{iet = "IEEE Trans."}\n'
            "@article{foo,\n"
            '  journal = iet # " on Topic",\n'
            "  year = 2024\n"
            "}\n"
        )
        entries = parse_bibtex(text)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].fields["year"], "2024")


class CodeInDocuments(unittest.TestCase):
    """Outside a .bib file "@word{" and "@word(" are often program code."""

    CODE = (
        "/** @param {string} a\n * @param {string} b\n * @returns {number} */",
        "@media (max-width: 600px) { a { color: red } }\n"
        "@media (max-width: 600px) { b { color: red } }",
        "@page { margin: 1cm }\n@page { margin: 1cm }",
        "@dataclass(frozen=True)\nclass A: pass\n@dataclass(frozen=True)",
        "@Test(timeout = 5)\nvoid a() {}\n@Test(TIMEOUT = 5)\nvoid b() {}",
        '@SuppressWarnings({"unchecked"})\n@SuppressWarnings({"unchecked"})',
        "@patch(target, autospec=True)\n@patch(target, autospec=True)",
        "@Input() name\n@Input() name",
    )

    def test_code_is_no_entry(self):
        for code in self.CODE:
            with self.subTest(code=code.split("\n")[0]):
                self.assertEqual(parse_bibtex(code, bibliography=False), [])
                text = "# How to\n\n```\n" + code + "\n```\n"
                self.assertEqual(rule_ids(scan_string(text, path="a.md")), ())

    def test_everything_is_an_entry_in_a_bibliography(self):
        text = "@software{a}\n@software{a}\n"
        for path in ("B.BIB", "b.bibtex"):
            self.assertIn("DOI-013", rule_ids(scan_string(text, path=path)))
        self.assertNotIn("DOI-013", rule_ids(scan_string(text, path="b.md")))

    def test_entries_are_found_in_documents(self):
        one = "@software{tool, title = {T}, doi = {10.1000}}\n"
        self.assertEqual(rule_ids(scan_string(one, path="a.md")), ("DOI-015",))
        for head in ("@article{", "@article(", "@online{"):
            end = ")" if head.endswith("(") else "}"
            text = (self.CODE[0] + "\n" + head + "k, author = {A}, title = {T},"
                    " journal = {J}, year = 2020" + end + "\n")
            with self.subTest(head=head):
                entries = parse_bibtex(text, bibliography=False)
                self.assertEqual([e.key for e in entries], ["k"])
                self.assertEqual(entries[0].line, 4)

    def test_a_key_may_hold_parentheses_and_an_apostrophe(self):
        for key in ("S0140-6736(20)30183-5", "o'neil2020"):
            with self.subTest(key=key):
                text = "@online{" + key + ", doi = {11.1/x}}"
                self.assertEqual([e.key for e in parse_bibtex(text, False)],
                                 [key])
                self.assertEqual(rule_ids(scan_string(text, path="a.md")),
                                 ("DOI-015",))

    def test_the_rest_of_the_document_is_read_only_for_an_entry(self):
        # Each of these has no end, so its body would be the whole rest.
        for line in ("* @param {string name\n", "@param(name x\n", "@x{"):
            with self.subTest(line=line), mock.patch.object(
                    bibtex, "_read_balanced", wraps=bibtex._read_balanced
            ) as read:
                entry = "@online{k, doi = {10.1000/x}}"
                found = parse_bibtex(line * 50 + entry, bibliography=False)
                self.assertEqual([e.key for e in found], ["k"])
                # Once for the entry and once for its field.
                self.assertEqual(read.call_count, 2)

    def test_a_known_type_is_judged_even_if_it_is_damaged(self):
        found = rule_ids(scan_string("@article{k author = {A}}", path="a.md"))
        self.assertIn("DOI-010", found)

    def test_only_braces_around_the_whole_value_are_ignored(self):
        for value, want in (("{10.1000/x}", ()), ("{ {10.1000/x} }", ()),
                            ("{10.1000/x}{y}", ("DOI-015",)),
                            ("{{10.1000/x}{y}}", ("DOI-015",))):
            with self.subTest(value=value):
                text = "@misc{a, doi = {" + value + "}}"
                self.assertEqual(rule_ids(scan_string(text, path="a.bib")), want)

    def test_many_braces_are_read_quickly(self):
        text = "@misc{a, doi = {" + "{" * 40000 + "10.1000/x" + "}" * 40000 + "}}"
        start = time.perf_counter()
        self.assertEqual(rule_ids(scan_string(text, path="a.bib")), ())
        self.assertLess(time.perf_counter() - start, 10)


if __name__ == "__main__":
    unittest.main()
