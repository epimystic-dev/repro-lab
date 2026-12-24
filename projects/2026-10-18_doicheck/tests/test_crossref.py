"""Entries that inherit fields through ``crossref``."""

from __future__ import annotations

import os
import unittest
from unittest import mock

from doicheck.types import Options

from tests.support import rule_ids, run_cli, scan_string, write_temp


_CHILD = "@inproceedings{smith, author={S}, title={T}, crossref={Conf}}\n"
_PARENT = "@proceedings{conf, title={P}, year={2020}}\n"
_ALL = Options(include_info=True)


class CrossrefTests(unittest.TestCase):
    def test_child_before_parent_is_silent(self):
        self.assertEqual(scan_string(_CHILD + _PARENT, _ALL), [])

    def test_parent_before_child_is_doi_018(self):
        found = scan_string(_PARENT + _CHILD, _ALL)
        self.assertEqual(rule_ids(found), ("DOI-018",))
        self.assertEqual(found[0].line, 2)
        # INFO: hidden unless asked for.
        self.assertEqual(scan_string(_PARENT + _CHILD), [])

    def test_missing_parent_is_doi_016(self):
        ids = rule_ids(scan_string(_CHILD))
        self.assertEqual(ids.count("DOI-016"), 1)
        self.assertEqual(
            rule_ids(scan_string("@misc{a, crossref={none}}")), ("DOI-016",))

    def test_field_that_the_parent_lacks_is_still_missing(self):
        found = scan_string(_CHILD + "@proceedings{conf, title={P}}\n")
        self.assertEqual(rule_ids(found), ("DOI-010", "DOI-010"))
        self.assertEqual([f.subject for f in found], ["smith", "conf"])

    def test_title_counts_as_booktitle_only_for_parts(self):
        book = "@book{b, editor={E}, title={P}, publisher={Q}, year={2020}}\n"
        part = "@incollection{a, author={S}, title={T}, crossref={b}}\n"
        self.assertEqual(scan_string(part + book), [])
        # An article does not get its journal from a title.
        article = "@article{a, author={S}, title={T}, crossref={b}}\n"
        found = scan_string(article + book)
        self.assertEqual(rule_ids(found), ("DOI-010",))
        self.assertIn("journal", found[0].message)

    def test_inheritance_is_one_level_deep(self):
        found = scan_string(
            "@inproceedings{a, author={S}, title={T}, crossref={b}}\n"
            "@proceedings{b, title={P}, crossref={c}}\n"
            "@proceedings{c, title={Q}, year={2020}}\n")
        self.assertEqual([(f.rule_id, f.subject) for f in found],
                         [("DOI-010", "a")])

    def test_entry_that_names_itself_inherits_nothing(self):
        found = scan_string(
            "@inproceedings{a, author={S}, title={T}, year={2020},"
            " crossref={a}}\n")
        self.assertEqual(rule_ids(found), ("DOI-010",))

    def test_empty_crossref_is_only_an_empty_value(self):
        self.assertEqual(
            rule_ids(scan_string("@misc{a, crossref={}}")), ("DOI-012",))


class SeveralFilesTests(unittest.TestCase):
    def setUp(self):
        self.folder, self.child = write_temp(_CHILD, "a.bib")
        self.parent = os.path.join(self.folder, "b.bib")
        with open(self.parent, "w", encoding="utf-8") as f:
            f.write(_PARENT)

    def test_parent_in_another_file(self):
        for paths in ([self.folder], [self.child, self.parent],
                      [self.parent, self.child]):
            rc, out, _err = run_cli(["--include-info", *paths])
            self.assertEqual(rc, 0, out)
            self.assertIn("findings=0", out)

    def test_parent_in_a_file_that_was_not_passed(self):
        rc, out, _err = run_cli([self.child])
        self.assertEqual(rc, 1, out)
        self.assertIn("DOI-016", out)

    def test_folder_order_does_not_matter(self):
        # Two files offer the parent, and only one of them has the year.
        with open(os.path.join(self.folder, "c.bib"), "w",
                  encoding="utf-8") as f:
            f.write("@proceedings{conf, title={P}, note={no year}}\n")
        outputs = set()
        for names in (["a.bib", "b.bib", "c.bib"],
                      ["c.bib", "b.bib", "a.bib"]):
            with mock.patch("doicheck.scanner.os.walk",
                            return_value=[(self.folder, [], names)]):
                outputs.add(run_cli([self.folder]))
        self.assertEqual(len(outputs), 1, outputs)


if __name__ == "__main__":
    unittest.main()
