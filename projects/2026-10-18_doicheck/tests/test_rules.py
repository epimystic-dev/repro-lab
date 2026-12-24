"""Tests for every rule in doicheck.rules.REGISTRY.

Each test exercises a specific rule by crafting an input that should
trigger exactly that rule. A separate test asserts that the healthy
fixture produces zero findings.
"""

from __future__ import annotations

import os
import re
import unittest

from doicheck.rules import REGISTRY
from doicheck.types import Options

from tests.support import rule_ids, scan_string


EXAMPLES = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "examples")


class RuleFiringTests(unittest.TestCase):
    def test_registry_has_eighteen_rules(self):
        self.assertEqual(len(REGISTRY), 18)

    def test_every_rule_has_id_prefix_and_citation(self):
        for r in REGISTRY:
            self.assertTrue(r.id.startswith("DOI-"), r.id)
            self.assertTrue(r.citation.strip(), r.id)

    # ------------------------------------------------------------------
    # Identifier rules (line-based)
    # ------------------------------------------------------------------
    def test_doi_001_bad_prefix(self):
        ids = rule_ids(scan_string("See DOI 11.1234/suffix for details."))
        self.assertIn("DOI-001", ids)

    def test_doi_002_empty_suffix(self):
        ids = rule_ids(scan_string(
            "See DOI 10.1234/x then DOI 10.1234/\nfor details."))
        self.assertEqual(ids, ("DOI-002",))
        ids2 = rule_ids(scan_string(
            "@article{a, doi = {10.1234/}, title = {t}, author = {A},"
            " journal = {j}, year = {2020}}"))
        self.assertIn("DOI-015", ids2)

    def test_doi_003_forbidden_char(self):
        # U+0085 is a control character, not the end of a line.
        for text in ("10.1234/with\x01control", "10.1234/with\x85control",
                     "See doi:10.1234/with\x7fcontrol."):
            self.assertEqual(
                rule_ids(scan_string(text)), ("DOI-003",), ascii(text))
        # In running text whitespace ends a DOI; a field can contain it.
        ids2 = rule_ids(scan_string(
            "@article{a, doi = {10.1234/with space}, title = {t},"
            " author = {A}, journal = {j}, year = {2020}}"))
        self.assertIn("DOI-015", ids2)

    def test_doi_004_malformed_arxiv_in_bibtex(self):
        ids = rule_ids(scan_string(
            "@article{a, eprint = {not-an-arxiv-id},"
            " archiveprefix = {arXiv}, title = {t}, author = {A},"
            " journal = {j}, year = {2020}}"))
        self.assertIn("DOI-015", ids)

    def test_doi_005_future_arxiv(self):
        ids = rule_ids(scan_string(
            "See arXiv:9912.03762 for details.",
            options=Options(current_year=2026),
        ))
        self.assertIn("DOI-005", ids)

    def test_doi_006_orcid_bad_checksum(self):
        ids = rule_ids(scan_string(
            "ORCID: 0000-0002-1825-0098"))
        self.assertIn("DOI-006", ids)

    def test_doi_007_orcid_bad_shape(self):
        ids = rule_ids(scan_string("ORCID: 0000-0002-1825-009"))
        self.assertEqual(ids, ("DOI-007",))
        from doicheck.identifiers import validate_orcid
        self.assertEqual(
            validate_orcid("0000:0002:1825:0097").reason, "bad-shape")

    def test_doi_008_isbn10_bad(self):
        ids = rule_ids(scan_string(
            "ISBN 0-201-89683-5 is wrong."))
        self.assertIn("DOI-008", ids)

    def test_doi_009_isbn13_bad(self):
        ids = rule_ids(scan_string(
            "ISBN-13 978-0-13-468599-0 is wrong."))
        self.assertIn("DOI-009", ids)

    # ------------------------------------------------------------------
    # BibTeX hygiene rules
    # ------------------------------------------------------------------
    def test_doi_010_required_fields_missing(self):
        ids = rule_ids(scan_string(
            "@article{a, title = {t}}\n"))
        self.assertIn("DOI-010", ids)

    def test_doi_011_future_year(self):
        ids = rule_ids(scan_string(
            "@article{a, author = {A}, title = {t}, journal = {j},"
            " year = {2199}}",
            options=Options(current_year=2026),
        ))
        self.assertIn("DOI-011", ids)

    def test_doi_012_empty_value(self):
        ids = rule_ids(scan_string(
            "@article{a, author = {}, title = {t}, journal = {j},"
            " year = {2020}}"))
        self.assertIn("DOI-012", ids)

    def test_doi_013_duplicate_keys(self):
        ids = rule_ids(scan_string(
            "@article{dup, author = {A}, title = {t}, journal = {j},"
            " year = {2020}}\n"
            "@article{dup, author = {B}, title = {t}, journal = {j},"
            " year = {2020}}\n"))
        self.assertIn("DOI-013", ids)

    def test_doi_013_does_not_fire_on_repeated_string_pseudo_entries(self):
        # Two @string macros defining the same abbreviation name are a
        # BibTeX redefinition - not a duplicate cite key. The parser
        # now skips @string / @preamble / @comment pseudo-entries, so
        # DOI-013 must not fire here even though the quoted macro
        # bodies are identical.
        ids = rule_ids(scan_string(
            '@string{jcacm = "Communications of the ACM"}\n'
            '@string{jcacm = "Communications of the ACM"}\n'
            "@article{smith2020, author = {Smith}, title = {t},"
            " journal = {j}, year = {2020}}\n"
        ))
        self.assertNotIn("DOI-013", ids)

    def test_doi_010_not_fired_on_hash_concatenation(self):
        # Before the concatenation fix, a quoted value followed by '#'
        # left author / journal / year unread and DOI-010 fired three
        # times on a well-formed BibTeX entry. Assert the regression:
        # all four required fields are now visible so DOI-010 is silent.
        ids = rule_ids(scan_string(
            '@string{iet = "IEEE Trans."}\n'
            "@article{foo,\n"
            '  title = "Hello" # " World",\n'
            '  author = "Smith, J.",\n'
            "  journal = iet,\n"
            "  year = 2024\n"
            "}\n"
        ))
        self.assertNotIn("DOI-010", ids)

    def test_bibtex_rules_ignore_preamble_and_comment(self):
        # A @preamble with an empty quoted body and a @comment block
        # must not surface as DOI-010 (missing required field),
        # DOI-012 (empty field), or DOI-013 (duplicate key) findings.
        ids = rule_ids(scan_string(
            '@preamble{""}\n'
            "@comment{free-form notes, with commas inside}\n"
            "@article{only, author = {A}, title = {t}, journal = {j},"
            " year = {2020}}\n"
        ))
        for unwanted in ("DOI-010", "DOI-012", "DOI-013", "DOI-014"):
            self.assertNotIn(unwanted, ids)

    def test_doi_014_unbalanced_braces(self):
        # An entry whose outer braces never close triggers DOI-014 - the
        # common BibTeX failure where a stray open-brace swallows every
        # following field.
        ids = rule_ids(scan_string(
            "@article{a,\n"
            "  author = {A},\n"
            "  title = {A paper with {unbalanced\n"
            "  journal = {j},\n"
            "  year = {2020}\n"))
        self.assertIn("DOI-014", ids)

    def test_doi_015_bibtex_doi_field(self):
        ids = rule_ids(scan_string(
            "@article{a, author = {A}, title = {t}, journal = {j},"
            " year = {2020}, doi = {not-a-doi}}"))
        self.assertIn("DOI-015", ids)

    def test_doi_015_reports_a_field_once(self):
        head = ("@article{\n  a,\n  author = {A}, title = {t},"
                " journal = {j}, year = {2020},\n")
        for field in ("doi = {11.1234/x}",
                      "doi = {https://doi.org/11.1234/x}",
                      "doi =\n    {https://doi.org/10.1234%2F}",
                      "eprint = {arXiv:2301.123456}",
                      "eprint = {arXiv:2301.123456}, eprinttype = {arxiv}",
                      "isbn = {ISBN 0-201-89683-5}"):
            found = scan_string(head + "  " + field + "\n}\n")
            self.assertEqual(rule_ids(found), ("DOI-015",), field)
            self.assertEqual(found[0].line, 4, field)

    def test_the_line_rules_take_over_when_doi_015_is_off(self):
        head = "@misc{a,\n title = {t},\n "
        without = Options(disabled=("DOI-015",))
        for field, rule_id in (
            ("doi = {11.1234/abc}", "DOI-001"),
            ("doi = {{11.1234/abc}}", "DOI-001"),
            ("doi = {https://doi.org/11.1234/abc}", "DOI-001"),
            ("doi = {10.1234/}", "DOI-002"),
            ("eprint = {arXiv:1713.00001}", "DOI-004"),
            ("eprint = {arXiv:9912.00001}", "DOI-005"),
            ("isbn = {ISBN 0-201-89683-5}", "DOI-008"),
        ):
            for options in (without, Options(only=(rule_id,))):
                with self.subTest(field=field, options=options):
                    found = scan_string(head + field + "}", options=options)
                    self.assertEqual(
                        [(f.rule_id, f.line) for f in found], [(rule_id, 3)])
        for field in ("doi = {10.1234/x}", "doi = {10.1234/{}}",
                      "eprint = {arXiv:1706.03762}", "isbn = {0201896835}"):
            with self.subTest(field=field):
                self.assertEqual(rule_ids(scan_string(
                    head + field + "}", options=without)), ())

    def test_field_that_is_not_judged_leaves_the_text_finding(self):
        # Two ISBNs in one field fit no ISBN, so DOI-015 is silent.
        ids = rule_ids(scan_string(
            "@misc{a, isbn = {ISBN 0-201-89683-5, ISBN 0-201-89683-4}}"))
        self.assertEqual(ids, ("DOI-008",))

    def test_eprint_of_another_archive_is_not_an_arxiv_number(self):
        entry = "@misc{a, title = {t}, %s}"
        for fields in ("eprint = {33301246}, eprinttype = {pubmed}",
                       "eprint = {10.2307/4486062}, eprinttype = {jstor}",
                       "eprint = {4486062}, archiveprefix = {JSTOR}",
                       "eprint = {33301246}",
                       "eprint = {https://example.org/a/b.pdf}",
                       "eprint = {1706.03762}, eprinttype = {ArXiv}",
                       "eprint = {1706.03762}"):
            self.assertEqual(
                rule_ids(scan_string(entry % fields)), (), fields)
        for fields in ("eprint = {33301246}, eprinttype = {arXiv}",
                       "eprint = {33301246}, archiveprefix = {ARXIV}",
                       "eprint = {1713.03762}",
                       "eprint = {hep-th/991301}"):
            self.assertEqual(
                rule_ids(scan_string(entry % fields)), ("DOI-015",), fields)

    def test_braces_around_the_whole_value_are_ignored(self):
        entry = "@misc{a, title = {t}, %s}"
        for fields in ("eprint = {1706.03762}, archiveprefix = {{arXiv}}",
                       "eprint = {{1706.03762}}, archiveprefix = {{arXiv}}",
                       "eprint = {{1706.03762}}",
                       "eprint = {{33301246}}, eprinttype = {{pubmed}}",
                       "doi = {{10.1234/x}}",
                       "doi = {10.1234/{}}",
                       "isbn = {{0-201-89683-4}}"):
            self.assertEqual(
                rule_ids(scan_string(entry % fields)), (), fields)
        for fields in ("eprint = {1713.03762}, archiveprefix = {{arXiv}}",
                       "eprint = {33301246}, eprinttype = \"{arXiv}\"",
                       "eprint = {{1713.03762}}",
                       "doi = {{11.1234/x}}",
                       "doi = {{}}",
                       "isbn = {{0-201-89683-5}}"):
            self.assertEqual(
                rule_ids(scan_string(entry % fields)), ("DOI-015",), fields)

    def test_a_link_with_an_escaped_slash_beside_a_doi_field(self):
        self.assertEqual(rule_ids(scan_string(
            "@misc{a, title = {t}, doi = {10.1234/x},"
            " url = {https://doi.org/10.1234\\%2Fx}}")), ())

    def test_biblatex_field_names(self):
        ids = rule_ids(scan_string(
            "@article{a, author = {L}, title = {T}, journaltitle = {J},"
            " date = {2020-01-03}}\n"
            "@phdthesis{b, author = {L}, title = {T}, institution = {I},"
            " date = {2020}}\n"))
        self.assertEqual(ids, ())

    def test_doi_011_future_date(self):
        for value in ("2199", "2199-01-01", "2199/2200"):
            found = scan_string("@misc{a, date = {" + value + "}}")
            self.assertEqual(rule_ids(found), ("DOI-011",), value)
        both = "@misc{a, date = {2199-01}, year = {2199}}"
        self.assertEqual(rule_ids(scan_string(both)), ("DOI-011",))
        for value in ("", "in press", "{\\noopsort{x}}2020", "2020/2199"):
            found = scan_string("@misc{a, date = {" + value + "}}")
            self.assertNotIn("DOI-011", rule_ids(found), value)

    def test_doi_011_year_with_too_many_digits_for_int(self):
        for value, ids in (
            ("9" * 5000, ("DOI-011",)),
            ("+" + "9" * 5000, ("DOI-011",)),
            ("9" + "_9" * 5000, ("DOI-011",)),
            ("0" * 5000 + "2199", ("DOI-011",)),
            ("0" * 5000 + "2020", ()),
            ("0" * 5000, ()),
            ("-" + "9" * 5000, ()),
            ("9" * 5000 + "x", ()),
        ):
            with self.subTest(value[:3] + ".." + value[-4:]):
                found = scan_string("@misc{a, year = {" + value + "}}",
                                    options=Options(current_year=2026))
                self.assertEqual(rule_ids(found), ids)

    def test_doi_013_hint_names_the_entry_that_bibtex_keeps(self):
        found = scan_string("@misc{k, title = {T}}\n@misc{k, title = {U}}\n")
        self.assertEqual(rule_ids(found), ("DOI-013",))
        self.assertIn("keeps the first", found[0].hint)

    def test_doi_017_keys_that_differ_in_letter_case(self):
        found = scan_string(
            "@misc{Key1, title = {T}}\n@misc{key1, title = {U}}\n")
        self.assertEqual(rule_ids(found), ("DOI-017",))
        self.assertEqual(found[0].line, 2)
        # BibTeX folds A to Z only: these two are different keys for it.
        found = scan_string("@misc{\u00c9a, title = {T}}\n"
                            "@misc{\u00e9a, title = {U}}\n")
        self.assertEqual(rule_ids(found), ())

    def test_every_finding_has_the_severity_of_its_rule(self):
        path = os.path.join(EXAMPLES, "dirty.bib")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        severity = {r.id: r.severity for r in REGISTRY}
        found = scan_string(text, options=Options(include_info=True))
        for f in found:
            self.assertIs(f.severity, severity[f.rule_id], f.rule_id)
        # The header of the example names exactly the rules it shows.
        header = text[:text.index("% DOI-003")]
        self.assertEqual(set(rule_ids(found)),
                         set(re.findall(r"DOI-\d{3}", header)))
        self.assertEqual(set(severity) - set(rule_ids(found)), {"DOI-003"})

    # ------------------------------------------------------------------
    # Negative: healthy input must be silent on all rules.
    # ------------------------------------------------------------------
    def test_healthy_input_is_silent(self):
        content = (
            "@article{knuth1984, author = {Knuth, D.},"
            " title = {Literate Programming}, journal = {CJ},"
            " year = {1984}, doi = {10.1093/comjnl/27.2.97}}\n"
            "ORCID: 0000-0002-1825-0097\n"
            "See arXiv:1706.03762 for Attention Is All You Need.\n"
            "The ISBN for TAOCP v1 is 0-201-89683-4.\n"
        )
        findings = scan_string(content, options=Options(current_year=2026))
        self.assertEqual(
            [f.rule_id for f in findings], [],
            "healthy input produced findings: "
            + repr([(f.rule_id, f.message) for f in findings])
        )

    def test_future_year_names_its_source(self):
        found = scan_string("@misc{a, title = {T}, year = {2031}}",
                            options=Options(current_year=2026))
        self.assertEqual(rule_ids(found), ("DOI-011",))
        self.assertIn("2607.18360", found[0].citation)


if __name__ == "__main__":
    unittest.main()
