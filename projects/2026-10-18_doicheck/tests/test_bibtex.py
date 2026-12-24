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


class DamagedEntries(unittest.TestCase):
    """No doi, eprint or isbn field is passed over without a word."""

    HEAD = "author = {A}, title = {T}, journal = {J}, year = {2020}"
    BAD = "doi = {11.1234/abc}"

    def _ids(self, text, path="a.bib"):
        return rule_ids(scan_string(text, path=path))

    def test_text_that_is_no_field_does_not_hide_the_next_field(self):
        for before in ("% ok\n", "\n% checked by JD, twice\n", "% a = {b},\n",
                       "% ok, ", "citeulike:id = {1},", "a.b = {1},",
                       "note {x},", "note, ", "= ,", "{x},", "#,",
                       'note = "5" disk",', 'month = jan # "1, 2",',
                       "note = {x} #", "note = x # ", "note = jan ",
                       "note = {x} ", "note =\u00a0{x},", "\u00a0"):
            for path in ("a.bib", "a.md"):
                with self.subTest(before=before, path=path):
                    text = ("@article{a, " + self.HEAD + ", " + before
                            + self.BAD + "}\n")
                    self.assertEqual(self._ids(text, path), ("DOI-015",))

    def test_all_fields_behind_a_comment_are_read(self):
        text = ("@article{a, % one, two\n  author = {A} % three\n"
                "  , title = % four\n  {T}, journal = {J},\n"
                "  year = 2020 % five, six\n  , doi % seven\n"
                "  = {10.1234/x}}\n")
        self.assertEqual(self._ids(text), ())
        e = parse_bibtex(text)[0]
        self.assertEqual(e.fields, {
            "author": "A", "title": "T", "journal": "J", "year": "2020",
            "doi": "10.1234/x"})
        self.assertEqual(e.field_lines["doi"], 6)
        self.assertEqual(e.field_end_lines["doi"], 7)

    def test_a_field_in_a_comment_is_not_checked(self):
        self.assertEqual(self._ids(
            "@misc{a,\n  title = {T}, % " + self.BAD + ",\n  % " + self.BAD
            + "\n}\n"), ())

    def test_every_identifier_field_is_found(self):
        for value in ("eprint = {1713.00001}", "isbn = {0-201-89683-5}",
                      "DOI {11.1234/abc}", "doi: {11.1234/abc}",
                      "doi = 11.1234/abc"):
            with self.subTest(value=value):
                self.assertEqual(
                    self._ids("@misc{a, % x\n " + value + "}"), ("DOI-015",))

    def test_the_place_of_the_comma_behind_the_key(self):
        for text in ("@misc{a\n " + self.BAD + "}",
                     "@misc{a " + self.BAD + ", title = {T}}",
                     "@misc{title = {A, B}, " + self.BAD + "}"):
            with self.subTest(text=text):
                self.assertEqual(self._ids(text), ("DOI-015",))

    def test_a_field_inside_another_value(self):
        for value in ("note = {bad {x},\n BAD},\n", 'note = "x,\n BAD',
                      "isbn = {bad {x},\n BAD},\n"):
            for bad in (self.BAD, "doi = 11.1234/abc", "isbn={0201896835}"):
                with self.subTest(value=value, bad=bad):
                    found = scan_string("@misc{a, " + value.replace("BAD", bad)
                                        + "}\n", path="a.bib")
                    self.assertEqual(rule_ids(found), ("DOI-015",))
                    self.assertEqual(found[0].line, 2)
        text = "@misc{a, note = {bad {x}, " + self.BAD + "}\n"
        self.assertEqual(sorted(self._ids(text)),
                         ["DOI-014", "DOI-015"])

    def test_a_correct_value_that_mentions_a_field(self):
        for note in ("where doi = 10.1234/abc is given",
                     "https://example.org/?doi=11.1234/abc",
                     "@misc{b, eprint = {10.2307/4486062},"
                     " eprinttype = {jstor}}"):
            with self.subTest(note=note):
                self.assertEqual(self._ids(
                    "@misc{a, eprint = {1706.03762}, archiveprefix = {arXiv},"
                    " note = {" + note + "}}"), ())
        for note in ("{a field such as doi = {...} or isbn = {...}.}",
                     "{title = {...}, doi = {...}, isbn = {ISBN}}",
                     "{the field isbn = 1234567890 in the form}",
                     "{the field\n isbn = 1234567890 in the form}",
                     "{eprint = 3.5 percent}", "{eprint = {2024/123}}",
                     "{the query doi = {10.1234} finds all}",
                     '{code: isbn="0201896835"}',
                     '"code: isbn={0201896835}"',
                     "{https://example.org/#isbn=0201896835}",
                     "{https://example.org/(eprint=2024/123)}"):
            for path in ("a.bib", "a.md"):
                with self.subTest(note=note, path=path):
                    self.assertEqual(
                        self._ids("@misc{a, note = " + note + "}", path), ())

    def test_a_field_that_a_correct_looking_value_swallowed(self):
        for before in ("bad {x}, ", "bad {x},\n", "bad {x}\n", "\n",
                       "bad {x} % c, d\n", "bad {x}, % c\n % d\n ",
                       "bad {x}, isbn = {...}, "):
            with self.subTest(before=before):
                self.assertEqual(self._ids(
                    "@misc{a, note = {" + before + self.BAD + "}}"),
                    ("DOI-015",))

    def test_a_quote_that_opens_the_value_of_a_field(self):
        for before in ('year = "2020,', 'note = "N\'\',', 'note = "N\\",',
                       'note = "N"\n # "x,', 'note = "N'):
            for field in ('doi = "11.1234/abc"', 'isbn = "0-201-89683-5"',
                          'eprint = "1713.00001"', ';doi := "11.1234/abc"',
                          'doi = {11.1234/abc},\n title = "T"'):
                for path in ("a.bib", "a.md"):
                    with self.subTest(before=before, field=field, path=path):
                        self.assertEqual(self._ids(
                            "@misc{a,\n " + before + "\n " + field
                            + ',\n url = "u"\n}\n', path), ("DOI-015",))
        found = scan_string('@misc{a,\n note = "N,\n doi = "11.1/a"\n}\n',
                            path="a.bib")
        self.assertEqual([f.line for f in found], [3])

    def test_a_correct_quoted_value_that_ends_like_a_field(self):
        text = ('@misc{a, note = "doi = " # "10.1234/abc", title = "see doi="'
                ', abstract = "the isbn =" % c\n, url = "https://x.y/?doi="}')
        self.assertEqual(self._ids(text), ())
        self.assertEqual(parse_bibtex(text)[0].fields, {
            "note": "doi = 10.1234/abc", "title": "see doi=",
            "abstract": "the isbn =", "url": "https://x.y/?doi="})

    def test_a_correct_value_that_lists_numbers(self):
        for note in ("(author = 99\\%, doi = 85\\%, isbn = 12\\%)",
                     "issn = 0.1, eprint = 0.25, doi = 0.3."):
            with self.subTest(note=note):
                self.assertEqual(
                    self._ids("@misc{a, note = {" + note + "}}"), ())
        for field in ("doi = 10.1234", "eprint = 1713.00001",
                      "isbn = 0201896835", "doi = {85}"):
            with self.subTest(field=field):
                self.assertEqual(self._ids(
                    "@misc{a, note = {bad {x}, " + field + "}}"),
                    ("DOI-015",))

    def test_a_value_that_took_the_closing_brace_of_the_entry(self):
        text = ("@misc{a,\n title = {T}\n note = {N\n " + self.BAD
                + ",\n year = {2020}\n}\n")
        for path in ("a.bib", "a.md"):
            for behind in ("", "\n@misc{b, note = {N}}\n"):
                with self.subTest(path=path, behind=behind):
                    self.assertEqual(sorted(self._ids(text + behind, path)),
                                     ["DOI-014", "DOI-015"])

    def test_a_placeholder_inside_a_damaged_value(self):
        text = "@misc{a, note = {bad {x} doi = {%s}"
        self.assertNotIn("DOI-015", self._ids(text % "..."))
        self.assertIn("DOI-015", self._ids(text % "TODO"))

    def test_signs_around_the_name_of_a_field(self):
        for field in ("title = {T};doi=", "title = {T}, .doi =",
                      "title = {T}, //doi =", "title = {T}, -doi =",
                      "title = {T}, \u200bdoi =", "title = {T}, \ufeffdoi =",
                      "title = {T}, 'doi' =", "title = {T}, `doi` =",
                      "title = {T}, doi :=", "title = {T}, (doi) =",
                      "title = {T}, {doi} =", "title = {T}, doi, =",
                      "title = {T}, doi) =", "title = x;doi=",
                      "title = x;doi =", "title = 2020doi=", "title = doi ="):
            for value in ("{11.1234/abc}", "11.1234/abc"):
                with self.subTest(field=field, value=value):
                    self.assertIn("DOI-015", self._ids(
                        "@misc{a, " + field + value + "}"))
        self.assertEqual(self._ids("@misc{a;" + self.BAD + "}"), ("DOI-015",))
        for sign in (":", " :", " : ", " - ", ";"):
            with self.subTest(sign=sign):
                self.assertEqual(self._ids(
                    "@misc{a, title = {T}, doi" + sign + "{11.1234/abc}}"),
                    ("DOI-015",))
        for name in ("xdoi", "citeulike:doi", "bdsk-doi"):
            with self.subTest(name=name):
                self.assertEqual(parse_bibtex(
                    "@misc{a, " + name + " = {1}}")[0].fields, {name: "1"})
        self.assertEqual(self._ids(
            "@misc{a, url = https://example.org/?doi=11.1/a}"), ())

    def test_a_hidden_eprint_uses_the_archive_of_the_entry(self):
        text = ("@misc{a, eprinttype = {%s},"
                " note = {bad {x}, eprint = {33301246}},}")
        self.assertEqual(self._ids(text % "arXiv"), ("DOI-015",))
        self.assertEqual(self._ids(text % "pubmed"), ())

    def test_an_entry_that_was_closed_too_early(self):
        for text in ("@misc{a, note = {A}}, BAD\n}", "@misc{a, note = {A}}, BAD",
                     "@misc{a, note = {A}}\n BAD\n}",
                     "@misc(a, note = {x) y}, BAD)",
                     '@misc(a, note = "x) y", BAD)'):
            for path in ("a.bib", "a.md"):
                with self.subTest(text=text, path=path):
                    self.assertIn("DOI-015", self._ids(
                        text.replace("BAD", self.BAD) + "\n", path))
        self.assertEqual(
            self._ids("@misc{a, note = {A}\n}\n" + self.BAD), ("DOI-015",))

    def test_text_behind_a_correct_entry_is_no_field(self):
        code = "@misc{a, note = {A}}\ndoi = \"abc\"\n\nf() { doi = \"abc\"\n"
        self.assertEqual(self._ids(code, "a.md"), ())

    def test_both_of_two_fields_with_one_name_are_checked(self):
        for fields in (self.BAD + ", doi = {10.1234/x}",
                       "doi = {10.1234/x}, " + self.BAD):
            with self.subTest(fields=fields):
                self.assertEqual(self._ids("@misc{a, " + fields + "}"),
                                 ("DOI-015",))

    def test_an_entry_without_an_end_does_not_swallow_the_next(self):
        text = ("@misc{a, note = {bad {x}, title = {T}}\n"
                "@misc{b, " + self.BAD + "}\n@misc{b, note = {N}}\n")
        for path in ("a.bib", "a.md"):
            with self.subTest(path=path):
                found = scan_string(text, path=path)
                self.assertEqual(
                    [(f.rule_id, f.line) for f in found if f.line > 1],
                    [("DOI-013", 3), ("DOI-015", 2)])
                self.assertEqual({f.rule_id for f in found if f.line == 1},
                                 {"DOI-014"})

    def test_an_entry_without_an_end_and_blank_lines_in_a_document(self):
        fields = ("author = {A},\n\n title = {T},\n\n journal = {J},\n"
                  " year = {2020},\n\n" + self.BAD + "\n")
        for before in ("", "abstract = {bad {x},\n\n",
                       "abstract = {one\n\ntwo},\n",
                       'abstract = "one {x}\n\ntwo",\n'):
            for path in ("a.bib", "a.md"):
                with self.subTest(before=before, path=path):
                    ids = self._ids("@article{a,\n" + before + fields, path)
                    self.assertIn("DOI-014", ids)
                    self.assertIn("DOI-015", ids)
                    if "bad" not in before:
                        self.assertNotIn("DOI-010", ids)
        self.assertEqual(self._ids(
            "@misc{a,\n title = {T}\n\nProse.\n\ndoi = \"abc\"\n", "a.md"),
            ("DOI-014",))

    def test_a_blank_line_in_a_value_behind_a_wrong_brace(self):
        for before in ('title = "A {B c",\n abstract = {One.\n\n Two.}',
                       'title = "A {B c",\n abstract = "One.\n\n Two."',
                       "title = {T}, abstract = {One {{x.\n\n Two.}"):
            with self.subTest(before=before):
                ids = self._ids("@misc{a,\n " + before + ",\n " + self.BAD
                                + "\n}\n", "a.md")
                self.assertEqual(sorted(ids), ["DOI-014"] * 2 + ["DOI-015"])
        self.assertEqual(self._ids(
            '@misc{a,\n title = {A {B},\n year = 2020}\n\nProse {x} "y".\n\n'
            'doi = "abc"\n', "a.md"), ("DOI-014",))

    def test_damaged_files_are_read_quickly(self):
        for text, path in (("@misc{a, note = {\n" * 5000, "a.bib"),
                           ("\n\n@misc{" * 5000, "a.md"),
                           ("@misc{a, x={\n@misc{b,c=1}\n"
                            + "@misc{a}\n" * 20000, "a.bib"),
                           ("@misc{a, x={" + "doi={" * 50000, "a.bib")):
            start = time.perf_counter()
            self.assertIn("DOI-014", self._ids(text, path))
            self.assertLess(time.perf_counter() - start, 10)
        start = time.perf_counter()
        self.assertIn("DOI-012", self._ids("@misc{a, " + "doi=" * 50000))
        self.assertLess(time.perf_counter() - start, 10)

    def test_a_field_without_a_value_at_the_end(self):
        self.assertEqual(self._ids("@misc{a, doi = }"), ("DOI-012",))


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
