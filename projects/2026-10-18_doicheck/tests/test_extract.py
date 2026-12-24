"""Identifiers in running text: what is picked up and what is left alone."""

from __future__ import annotations

import unittest

from doicheck.extract import clean_token, find_arxiv_ids, find_dois, find_isbns

from tests.support import rule_ids, scan_string


# Correct text. None of it may give a finding.
_SILENT = (
    "Python 3.9/3.10",
    "192.168.1.0/24",
    "$1.5/2$",
    "/api/1.2/users",
    "v1.2.3/foo",
    "10.0.0.0/8",
    "4.0/legalcode",
    "DOI: n/a",
    "The DOI 2019 report",
    "DOI 2.0 standard",
    "(see doi:10.1016/S0140-6736(05)67176-7).",
    "10.1000.123/456",
    "10.1234/",
    "arXiv:cs.CL",
    "arXiv:YYMM.NNNNN",
    "arXiv:hep-th/9901001",
    "arXiv:math.GT/0309136",
    "https://arxiv.org/list/cs.CL/recent",
    "https://arxiv.org/pdf/1706.03762v2.pdf).",
    "[a paper](https://doi.org/10.1234/abc).",
    "**doi:10.1234/abc**",
    # The slash as links, LaTeX and JSON write it, after every announcement.
    "https://doi.org/10.1016%2Fj.example.2020.01.001",
    "https://example.org/data?persistentId=doi:10.1234%2FABC%2FDEF",
    "https://example.org/?q=doi:10.1234%2fabc&page=2",
    "\\url{https://doi.org/10.1234\\%2Fabc}",
    "\\href{https://doi.org/10.1234\\%2Fabc}{text}",
    "\\doi{10.1234\\%2Fabc}",
    "DOI 10.1234%2Fabc",
    "\"doi: 10.1234\\/abc\"",
    "\"https://doi.org/10.1234\\/abc\"",
    "https://example.org/content/10.1101/2020.01.01.123456v1",
    # Placeholders in instructions and templates.
    "https://doi.org/10.1234/...",
    "doi:10.1234/{suffix}",
    "https://doi.org/10.1234/<suffix>",
    "arXiv:2301.123...",
    "ORCID: XXXX-XXXX-XXXX-XXXX",
    "https://orcid.org/0000-000X-XXXX-XXXX",
    # A date, a range of years and a dash after a correct iD.
    "ORCID 2012-10-16",
    "ORCID 2019-2021",
    "ORCID: 0000-0002-1825-0097--Jo",
)

# Broken identifiers with the one rule that must fire.
_BROKEN = (
    ("DOI 11.1234/suffix", "DOI-001"),
    ("doi: 11.1234/x", "DOI-001"),
    ("doi: https://doi.org/11.1234/x", "DOI-001"),
    ("https://doi.org/11.1234%2Fx", "DOI-001"),
    ("doi:11.1234%2Fx", "DOI-001"),
    ("DOI 11.1234%2Fx", "DOI-001"),
    ("\\url{https://doi.org/11.1234\\%2Fx}", "DOI-001"),
    ("doi: 11.1234\\/x", "DOI-001"),
    ("doi:10.1234%2F", "DOI-002"),
    ("doi:11.1234/...", "DOI-001"),
    ("doi: 10.1234", "DOI-002"),
    ("https://doi.org/10.1234/", "DOI-002"),
    ("https://doi.org/10.1234/</a>", "DOI-002"),
    ("\\doi{10.1234}", "DOI-002"),
    ("arXiv:2301.123456", "DOI-004"),
    ("arXiv:2301.123", "DOI-004"),
    ("arXiv 1713.00001", "DOI-004"),
    ("in arXiv 2301.123456.", "DOI-004"),
    ("https://arxiv.org/abs/2301.123456", "DOI-004"),
    ("arXiv:cond-mat.stat-mech/0601001", "DOI-004"),
    ("ORCID:0000-0002-1825-0098", "DOI-006"),
    ("ORCID: 0000-0002-1825-009", "DOI-007"),
    ("ORCID iD 0000-0002-1825-009", "DOI-007"),
    ("https://orcid.org/0000000218250097", "DOI-007"),
)


class TextSearchTests(unittest.TestCase):
    def test_correct_text_is_silent(self):
        for text in _SILENT:
            with self.subTest(text=text):
                self.assertEqual(rule_ids(scan_string(text)), ())

    def test_broken_identifiers_are_reported_once(self):
        for text, rule_id in _BROKEN:
            with self.subTest(text=text):
                self.assertEqual(rule_ids(scan_string(text)), (rule_id,))

    def test_markers_ignore_letter_case(self):
        for text in ("DOI:11.1234/x", "Doi 11.1234/x",
                     "HTTPS://DX.DOI.ORG/11.1234/x"):
            with self.subTest(text=text):
                self.assertEqual(rule_ids(scan_string(text)), ("DOI-001",))

    def test_announced_doi_is_yielded_once(self):
        for text in ("doi:10.1234/x", "DOI 10.1234/x", "\\doi{10.1234/x}"):
            with self.subTest(text=text):
                tokens = list(find_dois(text))
                self.assertEqual([t.text for t in tokens], ["10.1234/x"])
                self.assertTrue(tokens[0].marked)

    def test_ellipsis_before_closing_punctuation(self):
        for tail, elided in (("...", True), ("...).", True), (".)...,", True),
                             ("..", False), ("...a", False), (".).).", False)):
            with self.subTest(tail=tail):
                doi, = find_dois("doi:10.1234/x" + tail)
                self.assertEqual(doi.elided, elided)
        number, = find_arxiv_ids("arXiv:2301.123...")
        self.assertTrue(number.elided)

    def test_a_long_run_of_dots_takes_linear_time(self):
        # A search that starts anew at every dot needs hours for this line.
        doi, = find_dois("doi:10.1234/" + "." * 1000000 + "a")
        self.assertFalse(doi.elided)


class CleanTokenTests(unittest.TestCase):
    def test_sentence_punctuation_is_removed(self):
        for raw, clean in (
            ("10.1234/x.", "10.1234/x"),
            ("10.1234/x).", "10.1234/x"),
            ("10.1234/x](y)", "10.1234/x](y)"),
            ("10.1234/x`**,", "10.1234/x"),
            ("10.1016/S0140-6736(05)67176-7).", "10.1016/S0140-6736(05)67176-7"),
            ("10.1234/x(1)", "10.1234/x(1)"),
            ("10.1234/x[1]]", "10.1234/x[1]"),
            (")))", ""),
        ):
            with self.subTest(raw=raw):
                self.assertEqual(clean_token(raw), clean)


class IsbnWithoutANumber(unittest.TestCase):
    def test_a_table_header_is_no_isbn(self):
        for line in ("| ISBN             | Title |", "ISBN ------------ x",
                     "ISBN:            unknown"):
            with self.subTest(line=line):
                self.assertEqual(list(find_isbns(line)), [])
        self.assertEqual([t.text for t in find_isbns("ISBN 978-0-306-40615-8")],
                         ["978-0-306-40615-8"])


if __name__ == "__main__":
    unittest.main()
