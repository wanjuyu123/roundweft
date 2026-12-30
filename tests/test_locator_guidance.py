"""Tests for evidence-locator guidance in the auditor TASK prompts."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from roundweft.handoff import LOCATOR_GUIDANCE, build_brief
from roundweft.incremental import build_incremental_brief
from roundweft.locators import (
    FAILED,
    UNPARSED,
    VERIFIED,
    WHOLE_FILE,
    verify_reference,
)
from roundweft.pack import pack_project
from tests.test_handoff import make_draft as make_fresh_draft
from tests.test_handoff import make_research as make_fresh_research
from tests.test_incremental import (
    make_draft as make_incremental_draft,
    make_project as make_incremental_project,
    sourced_previous_audit,
)
from tests.test_locators import write_xlsx


def _flat(text: str) -> str:
    return " ".join(text.split())


class PromptGuidanceTests(unittest.TestCase):
    def assert_locator_guidance(self, task: str) -> None:
        flat = _flat(task)
        self.assertIn("Locator formats", task)
        self.assertIn(LOCATOR_GUIDANCE, task)

        # Shared contract.
        for needle in (
            "Every locator must be independently resolvable against the cited file",
            "matching is case-sensitive",
            "Do not write prose descriptions of sections, panels, steps, "
            "or table parts",
            "Never invent line numbers, line ranges, or rows",
            "cite only lines or rows that exist in the cited file",
            "use `whole file` honestly",
            "(coarse, not verified)",
            "reported as failed or unparsed, not verified",
            "may make the audit report fail",
            "The same formats apply to `value_checks` locators",
        ):
            self.assertIn(needle, flat, needle)

        # CSV/TSV forms and the table-prose failure from the public audit.
        for needle in (
            "CSV/TSV",
            "`field=value`",
            "`row=N`",
            "`rows=N-M`",
            "`columns=a,b`",
            "`text=exact substring`",
            "`whole file`",
            'such as "lines 5-7, rv_mu and rva_mu"',
        ):
            self.assertIn(needle, flat, needle)

        # Code/text/TeX/Markdown forms and prose-locator failures.
        for needle in (
            "Code/text/TeX/Markdown",
            "`line=N`",
            "`lines=N-M`",
            ".tex",
            "caption",
            'such as "Panel A, Panel B and tablenotes" or "steps 1, 2 and 2b"',
        ):
            self.assertIn(needle, flat, needle)

        # XLSX forms.
        for needle in (
            "XLSX",
            "`sheet=Sheet name`",
            "`cell=Sheet!A1`",
            "`cell=A1`",
            "`range=Sheet!A1:B2`",
        ):
            self.assertIn(needle, flat, needle)

    def test_fresh_task_has_locator_formats_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot = root / "snapshot"
            pack_project(make_fresh_research(root), snapshot)
            packet = root / "packet"
            build_brief(make_fresh_draft(), snapshot, packet)
            task = (packet / "TASK.md").read_text(encoding="utf-8")

            self.assert_locator_guidance(task)
            self.assertLess(
                task.index("## Evidence citations"),
                task.index("### Locator formats"),
            )
            self.assertLess(
                task.index("### Locator formats"),
                task.index("## Required record shape"),
            )
            self.assertIn(
                '`{"path": "<manifest path>", "locator": "<locator syntax below>"}`',
                task,
            )
            self.assertNotIn("row, line, cell, model, or section", task)

    def test_incremental_task_has_locator_formats_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot = root / "snapshot"
            pack_project(make_incremental_project(root), snapshot)
            previous = sourced_previous_audit()
            draft = make_incremental_draft(previous=previous)
            packet = root / "packet"
            build_incremental_brief(previous, draft, ["03", "04"], snapshot, packet)
            task = (packet / "TASK.md").read_text(encoding="utf-8")

            self.assert_locator_guidance(task)
            self.assertLess(
                task.index("## Locator formats"),
                task.index("## What the operator does with your delta"),
            )
            self.assertIn("locator` in one of the formats below", _flat(task))
            self.assertNotIn("(for example `line=1`", task)


class LocatorEngineGuidanceTests(unittest.TestCase):
    """The documented examples and warnings match actual L2 behavior."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        (self.root / "results.csv").write_text(
            "spec,estimate\nmain,0.42\n", encoding="utf-8"
        )
        (self.root / "results.tsv").write_text(
            "spec\testimate\nmain\t0.42\n", encoding="utf-8"
        )
        (self.root / "notes.tex").write_text(
            "\\begin{table}\n\\caption{Sensitivity confidence interval}\n"
            "0.42 & main \\\\\n\\end{table}\n",
            encoding="utf-8",
        )
        write_xlsx(self.root / "book.xlsx")

    def check(self, path: str, locator: str) -> dict:
        return verify_reference({"path": path, "locator": locator}, self.root)

    def test_documented_locator_forms_verify(self):
        verified = (
            ("results.csv", "spec=main"),
            ("results.csv", "row=2"),
            ("results.csv", "rows=2-2"),
            ("results.csv", "columns=spec,estimate"),
            ("results.csv", "text=0.42"),
            ("results.tsv", "spec=main"),
            ("notes.tex", "line=2"),
            ("notes.tex", "lines=2-3"),
            ("notes.tex", "text=Sensitivity confidence interval"),
            ("book.xlsx", "sheet=Data"),
            ("book.xlsx", "cell=Data!A2"),
            ("book.xlsx", "cell=A2"),
            ("book.xlsx", "range=Data!A1:C2"),
            ("book.xlsx", "range=A1:C2"),
        )
        for path, locator in verified:
            with self.subTest(path=path, locator=locator):
                result = self.check(path, locator)
                self.assertEqual(result["status"], VERIFIED, result.get("reason"))
        for path, locator in (
            ("results.csv", "whole file"),
            ("notes.tex", "whole file"),
            ("book.xlsx", "whole file"),
        ):
            with self.subTest(path=path, locator=locator):
                self.assertEqual(self.check(path, locator)["status"], WHOLE_FILE)

    def test_public_prose_locators_are_not_verified(self):
        cases = (
            ("notes.tex", "Panel A, Panel B and tablenotes"),
            (
                "notes.tex",
                "lines 1-10, caption and sensitivity confidence interval header",
            ),
            ("results.csv", "lines 1 and 5-7"),
            ("results.csv", "lines 5-7, rv_mu and rva_mu"),
            ("notes.tex", "Instructions to replicators, steps 1, 2 and 2b"),
            (
                "results.csv",
                "Step 1: HRS_long.csv and Step 2: HRS_long_never_hosp.csv",
            ),
        )
        for path, locator in cases:
            with self.subTest(path=path, locator=locator):
                result = self.check(path, locator)
                self.assertIn(result["status"], (FAILED, UNPARSED), locator)
                self.assertNotEqual(result["status"], VERIFIED, locator)

    def test_invented_line_and_row_locators_fail(self):
        line = self.check("notes.tex", "lines=99-120")
        self.assertEqual(line["status"], FAILED, line.get("reason"))
        row = self.check("results.csv", "rows=90-99")
        self.assertEqual(row["status"], FAILED, row.get("reason"))


if __name__ == "__main__":
    unittest.main()
