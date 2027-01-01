import json
import unittest

from roundweft.narrative_changes import (
    CANDIDATE_KINDS,
    MAX_CANDIDATE_TEXT_CHARS,
    MAX_NARRATIVE_CANDIDATES,
    NARRATIVE_CHANGES_VERSION,
    compare_narrative_texts,
)


def kinds(result):
    return [candidate["kind"] for candidate in result["candidates"]]


def cues(result):
    found = []
    for candidate in result["candidates"]:
        found.extend(candidate["cues"])
    return found


class TestPublicContract(unittest.TestCase):
    def test_constants_and_result_shape(self):
        self.assertEqual(NARRATIVE_CHANGES_VERSION, "0.1")
        self.assertEqual(MAX_NARRATIVE_CANDIDATES, 12)
        self.assertEqual(MAX_CANDIDATE_TEXT_CHARS, 500)
        self.assertEqual(
            CANDIDATE_KINDS,
            (
                "conclusion_reversal",
                "result_invalidation_candidate",
                "hypothesis_change_candidate",
                "qualifier_change_candidate",
                "text_changed",
            ),
        )
        result = compare_narrative_texts(
            "The model generalizes well.",
            "The model fails to generalize.",
            path="notes/claim.md",
        )
        self.assertEqual(
            set(result),
            {
                "version",
                "available",
                "candidates",
                "text_changed",
                "high_signal",
                "truncated",
                "notes",
            },
        )
        self.assertEqual(result["version"], "0.1")
        self.assertIs(result["available"], True)
        self.assertIs(result["text_changed"], True)
        self.assertIs(result["high_signal"], True)
        self.assertIs(result["truncated"], False)
        self.assertIsInstance(result["notes"], list)
        self.assertEqual(len(result["candidates"]), 1)
        candidate = result["candidates"][0]
        self.assertEqual(
            set(candidate),
            {
                "kind",
                "path",
                "before",
                "after",
                "before_lines",
                "after_lines",
                "before_locator",
                "after_locator",
                "cues",
                "certainty",
                "note",
            },
        )
        self.assertEqual(candidate["kind"], "conclusion_reversal")
        self.assertEqual(candidate["path"], "notes/claim.md")
        self.assertEqual(candidate["before"], "The model generalizes well.")
        self.assertEqual(candidate["after"], "The model fails to generalize.")
        self.assertEqual(candidate["before_lines"], [1])
        self.assertEqual(candidate["after_lines"], [1])
        self.assertEqual(candidate["before_locator"], "line=1")
        self.assertEqual(candidate["after_locator"], "line=1")
        self.assertIsInstance(candidate["cues"], list)
        self.assertTrue(all(isinstance(cue, str) for cue in candidate["cues"]))
        self.assertEqual(candidate["certainty"], "candidate")
        self.assertIsInstance(candidate["note"], str)
        self.assertIn("candidate", candidate["note"].lower())

    def test_path_defaults_to_empty_string_and_is_recorded(self):
        default_path = compare_narrative_texts(
            "The model generalizes well.", "The model fails to generalize."
        )
        self.assertEqual(default_path["candidates"][0]["path"], "")
        explicit = compare_narrative_texts(
            "The model generalizes well.",
            "The model fails to generalize.",
            path="paper/section.md",
        )
        self.assertEqual(explicit["candidates"][0]["path"], "paper/section.md")

    def test_plain_rewrite_falls_back_to_text_changed(self):
        previous = "The study uses a linear model to fit the data."
        current = "We fit a linear regression to the observations."
        result = compare_narrative_texts(previous, current)
        self.assertEqual(kinds(result), ["text_changed"])
        candidate = result["candidates"][0]
        self.assertEqual(candidate["cues"], [])
        self.assertEqual(candidate["before"], previous)
        self.assertEqual(candidate["after"], current)
        self.assertIs(result["high_signal"], False)
        self.assertIs(result["text_changed"], True)
        self.assertIs(result["truncated"], False)
        self.assertIn("no strong narrative cue", candidate["note"].lower())

    def test_unrelated_negation_does_not_trigger_reversal(self):
        result = compare_narrative_texts(
            "The model generalizes well.", "We did not test this model."
        )
        self.assertEqual(kinds(result), ["text_changed"])
        self.assertEqual(cues(result), [])
        self.assertIs(result["high_signal"], False)

    def test_not_only_is_not_treated_as_negation(self):
        result = compare_narrative_texts(
            "The model generalizes well.",
            "The model not only generalizes but also scales.",
        )
        self.assertEqual(kinds(result), ["text_changed"])
        self.assertNotIn("negation_added", cues(result))
        self.assertIs(result["high_signal"], False)

    def test_may_as_a_month_is_not_treated_as_a_hedge(self):
        result = compare_narrative_texts(
            "In May we collected the survey data.",
            "In June we collected the survey data.",
        )
        self.assertEqual(kinds(result), ["text_changed"])
        self.assertEqual(cues(result), [])
        self.assertIs(result["high_signal"], False)

    def test_robust_standard_errors_are_not_a_robustness_reversal(self):
        result = compare_narrative_texts(
            "We use robust standard errors.", "We use non-robust standard errors."
        )
        self.assertEqual(kinds(result), ["text_changed"])
        self.assertEqual(cues(result), [])
        self.assertIs(result["high_signal"], False)

    def test_formatting_only_changes_are_not_reported(self):
        previous = "# **Title**\n\n- The model generalizes well.\n- Point one.\n"
        current = "Title\n\nThe model generalizes well.\n* Point one.\n"
        result = compare_narrative_texts(previous, current)
        self.assertIs(result["available"], True)
        self.assertIs(result["text_changed"], False)
        self.assertEqual(result["candidates"], [])
        self.assertIs(result["high_signal"], False)
        self.assertIs(result["truncated"], False)
        self.assertTrue(
            any("formatting" in note.lower() for note in result["notes"])
        )

    def test_markdown_heading_level_and_list_renumbering_are_not_reported(self):
        previous = "## Summary\n1. Item one\n2. Item two\n"
        current = "# Summary\n3. Item one\n4. Item two\n"
        result = compare_narrative_texts(previous, current)
        self.assertIs(result["text_changed"], False)
        self.assertEqual(result["candidates"], [])

    def test_available_false_for_none_and_non_strings(self):
        pairs = [
            (None, "The model generalizes."),
            ("The model generalizes.", None),
            (None, None),
            (123, "The model generalizes."),
            ("The model generalizes.", 4.5),
            (b"bytes", "text"),
            (["list"], "text"),
        ]
        for previous, current in pairs:
            with self.subTest(previous=previous, current=current):
                result = compare_narrative_texts(previous, current)
                self.assertEqual(result["version"], "0.1")
                self.assertIs(result["available"], False)
                self.assertEqual(result["candidates"], [])
                self.assertIs(result["text_changed"], False)
                self.assertIs(result["high_signal"], False)
                self.assertIs(result["truncated"], False)
                self.assertTrue(result["notes"])
                self.assertTrue(
                    all(isinstance(note, str) for note in result["notes"])
                )
                self.assertIn("not a string", " ".join(result["notes"]))
                json.dumps(result, ensure_ascii=False)

    def test_empty_strings_are_handled_safely(self):
        both_empty = compare_narrative_texts("", "")
        self.assertIs(both_empty["available"], True)
        self.assertIs(both_empty["text_changed"], False)
        self.assertEqual(both_empty["candidates"], [])
        self.assertEqual(both_empty["notes"], [])

        addition_only = compare_narrative_texts(
            "", "The model generalizes well."
        )
        self.assertIs(addition_only["available"], True)
        self.assertIs(addition_only["text_changed"], True)
        self.assertEqual(addition_only["candidates"], [])
        self.assertIs(addition_only["high_signal"], False)
        self.assertTrue(
            any("Pure additions" in note for note in addition_only["notes"])
        )

        blank_only = compare_narrative_texts("\n\n", "")
        self.assertIs(blank_only["available"], True)
        self.assertIs(blank_only["text_changed"], False)
        self.assertEqual(blank_only["candidates"], [])
        self.assertTrue(
            any("formatting" in note.lower() for note in blank_only["notes"])
        )

    def test_result_is_json_safe_and_inputs_unchanged(self):
        previous = (
            "研究假设：训练会提高就业。\n"
            "保持不变的第一行。\n"
            "The model generalizes well.\n"
            "保持不变的第二行。\n"
            "The effect is significant."
        )
        current = (
            "研究问题改为：训练是否与就业相关。\n"
            "保持不变的第一行。\n"
            "The model fails to generalize. We can no longer rely on it.\n"
            "保持不变的第二行。\n"
            "The effect is not significant."
        )
        previous_snapshot = previous
        current_snapshot = current
        result = compare_narrative_texts(
            previous, current, path="notes/研究报告.md"
        )
        self.assertEqual(previous, previous_snapshot)
        self.assertEqual(current, current_snapshot)
        encoded = json.dumps(result, ensure_ascii=False)
        self.assertEqual(json.loads(encoded), result)
        self.assertGreaterEqual(len(result["candidates"]), 2)
        for candidate in result["candidates"]:
            self.assertIsInstance(candidate["kind"], str)
            self.assertIsInstance(candidate["path"], str)
            self.assertIsInstance(candidate["before"], str)
            self.assertIsInstance(candidate["after"], str)
            self.assertTrue(
                all(isinstance(number, int) for number in candidate["before_lines"])
            )
            self.assertTrue(
                all(isinstance(number, int) for number in candidate["after_lines"])
            )
            self.assertIsInstance(candidate["before_locator"], str)
            self.assertIsInstance(candidate["after_locator"], str)
            self.assertTrue(
                all(isinstance(cue, str) for cue in candidate["cues"])
            )
            self.assertEqual(candidate["certainty"], "candidate")
            self.assertIsInstance(candidate["note"], str)


class TestKindClassification(unittest.TestCase):
    def test_user_example_generalizes_to_fails_is_high_signal(self):
        result = compare_narrative_texts(
            "The model generalizes well to the new dataset.",
            "The model fails to generalize. We can no longer rely on it.",
            path="notes/claim.md",
        )
        self.assertIs(result["available"], True)
        self.assertIs(result["text_changed"], True)
        self.assertIs(result["high_signal"], True)
        self.assertEqual(len(result["candidates"]), 1)
        candidate = result["candidates"][0]
        self.assertIn(
            candidate["kind"],
            {"conclusion_reversal", "result_invalidation_candidate"},
        )
        self.assertEqual(candidate["kind"], "conclusion_reversal")
        self.assertEqual(candidate["certainty"], "candidate")
        self.assertIn("antonym:generalizes→fails", candidate["cues"])
        self.assertIn("negation_added", candidate["cues"])
        self.assertTrue(
            any(
                cue.startswith("invalidation_marker")
                for cue in candidate["cues"]
            )
        )

    def test_supports_to_no_longer_supports_is_reversal(self):
        result = compare_narrative_texts(
            "The results support the hypothesis.",
            "The results no longer support the hypothesis.",
        )
        self.assertIs(result["high_signal"], True)
        self.assertEqual(kinds(result), ["conclusion_reversal"])
        found = cues(result)
        self.assertTrue(any(cue.startswith("antonym:") for cue in found))
        self.assertIn("negation_added", found)
        self.assertTrue(
            any("no longer" in cue for cue in found if cue.startswith("invalidation"))
        )

    def test_antonym_pairs_are_detected_without_a_fixed_keyword_list(self):
        pairs = [
            (
                "The results support the finding.",
                "The results refute the finding.",
            ),
            ("The model works well.", "The model fails."),
            ("The coefficient is positive.", "The coefficient is negative."),
            ("The finding is reliable.", "The finding is unreliable."),
            ("The model can generalize.", "The model cannot generalize."),
        ]
        for previous, current in pairs:
            with self.subTest(previous=previous, current=current):
                result = compare_narrative_texts(previous, current)
                self.assertIs(result["high_signal"], True)
                self.assertEqual(kinds(result), ["conclusion_reversal"])
                self.assertTrue(
                    any(cue.startswith("antonym:") for cue in cues(result))
                )

    def test_increase_to_decrease_is_reversal(self):
        result = compare_narrative_texts(
            "The treatment increases recovery rates.",
            "The treatment decreases recovery rates.",
        )
        self.assertEqual(kinds(result), ["conclusion_reversal"])
        self.assertIs(result["high_signal"], True)
        self.assertIn("antonym:increases→decreases", cues(result))

    def test_robust_and_significance_reversals(self):
        cases = [
            (
                "The finding is robust across specifications.",
                "The finding is fragile across specifications.",
                "antonym:robust→fragile",
            ),
            (
                "The effect is significant.",
                "The effect is not significant.",
                "antonym:significant→not significant",
            ),
        ]
        for previous, current, expected_cue in cases:
            with self.subTest(expected_cue=expected_cue):
                result = compare_narrative_texts(previous, current)
                self.assertEqual(kinds(result), ["conclusion_reversal"])
                self.assertIs(result["high_signal"], True)
                self.assertIn(expected_cue, cues(result))

    def test_result_invalidation_without_a_positive_counterpart(self):
        result = compare_narrative_texts(
            "We ran the sensitivity analysis.",
            "The sensitivity analysis failed; the estimate is unreliable.",
        )
        self.assertEqual(kinds(result), ["result_invalidation_candidate"])
        self.assertIs(result["high_signal"], True)
        found = cues(result)
        self.assertIn("invalidation_marker", found)
        self.assertTrue(
            any(cue.startswith("invalidation_marker:") for cue in found)
        )

    def test_neutral_to_does_not_generalize_is_invalidation(self):
        result = compare_narrative_texts(
            "The model is trained on survey data.",
            "The model does not generalize.",
        )
        self.assertEqual(kinds(result), ["result_invalidation_candidate"])
        self.assertIs(result["high_signal"], True)
        self.assertTrue(
            any("does not generalize" in cue for cue in cues(result))
        )

    def test_removed_invalidation_is_reported_explicitly(self):
        result = compare_narrative_texts(
            "The analysis failed.", "The analysis ran."
        )
        self.assertEqual(kinds(result), ["result_invalidation_candidate"])
        self.assertIs(result["high_signal"], True)
        found = cues(result)
        self.assertIn("invalidation_removed", found)
        self.assertIn("invalidation_removed:failed", found)

    def test_generic_negation_added_and_removed(self):
        added = compare_narrative_texts(
            "The treatment improves recovery.",
            "The treatment does not improve recovery.",
        )
        self.assertEqual(kinds(added), ["conclusion_reversal"])
        self.assertIn("negation_added", cues(added))
        self.assertIs(added["high_signal"], True)

        removed = compare_narrative_texts(
            "The treatment does not improve recovery.",
            "The treatment improves recovery.",
        )
        self.assertEqual(kinds(removed), ["conclusion_reversal"])
        self.assertIn("negation_removed", cues(removed))
        self.assertIs(removed["high_signal"], True)

    def test_qualifier_all_to_only(self):
        result = compare_narrative_texts(
            "All participants improved after treatment.",
            "Only some participants improved after treatment.",
        )
        self.assertEqual(kinds(result), ["qualifier_change_candidate"])
        self.assertIs(result["high_signal"], True)
        found = cues(result)
        self.assertIn("scope:all→only", found)
        self.assertIn("scope:all→some", found)

    def test_qualifier_hedge_added_and_removed(self):
        added = compare_narrative_texts(
            "The treatment improves outcomes.",
            "The treatment may improve outcomes.",
        )
        self.assertEqual(kinds(added), ["qualifier_change_candidate"])
        self.assertIn("hedge_added:may", cues(added))
        self.assertIs(added["high_signal"], True)

        removed = compare_narrative_texts(
            "The treatment may improve outcomes.",
            "The treatment improves outcomes.",
        )
        self.assertEqual(kinds(removed), ["qualifier_change_candidate"])
        self.assertIn("hedge_removed:may", cues(removed))
        self.assertIs(removed["high_signal"], True)

    def test_scope_restriction_added(self):
        result = compare_narrative_texts(
            "The treatment works.",
            "The treatment works only in patients with mild disease.",
        )
        self.assertEqual(kinds(result), ["qualifier_change_candidate"])
        self.assertIs(result["high_signal"], True)
        self.assertTrue(
            any(cue.startswith("scope_added:only") for cue in cues(result))
        )

    def test_causal_to_correlational_is_a_qualifier_change(self):
        result = compare_narrative_texts(
            "The policy causes higher employment.",
            "The policy is associated with higher employment.",
        )
        self.assertEqual(kinds(result), ["qualifier_change_candidate"])
        self.assertIs(result["high_signal"], True)
        self.assertIn("causal→correlational", cues(result))

    def test_threshold_and_percentage_flips_are_qualifier_changes(self):
        threshold = compare_narrative_texts(
            "We reject when p < 0.05.", "We reject when p > 0.05."
        )
        self.assertEqual(kinds(threshold), ["qualifier_change_candidate"])
        self.assertIn("threshold:<→>", cues(threshold))
        self.assertIs(threshold["high_signal"], True)

        percentage = compare_narrative_texts(
            "The response rate was 20% in the treated group.",
            "The response rate was 35% in the treated group.",
        )
        self.assertEqual(kinds(percentage), ["qualifier_change_candidate"])
        self.assertIn("numeric_change:20%→35%", cues(percentage))
        self.assertIs(percentage["high_signal"], True)

    def test_numeric_change_and_numeric_sign_flip(self):
        numeric = compare_narrative_texts(
            "The AUC rose from 0.70 to 0.94.",
            "The AUC rose from 0.70 to 0.41.",
        )
        self.assertEqual(kinds(numeric), ["qualifier_change_candidate"])
        self.assertIn("numeric_change:0.94→0.41", cues(numeric))
        self.assertIs(numeric["high_signal"], True)

        sign_flip = compare_narrative_texts(
            "The coefficient was 0.42.", "The coefficient was -0.42."
        )
        self.assertEqual(kinds(sign_flip), ["conclusion_reversal"])
        self.assertIn("numeric_sign_flip:0.42→-0.42", cues(sign_flip))
        self.assertIs(sign_flip["high_signal"], True)

    def test_hypothesis_research_question_change(self):
        result = compare_narrative_texts(
            "Research question: does X affect Y?",
            "The research question is now: how does X affect Y?",
        )
        self.assertEqual(kinds(result), ["hypothesis_change_candidate"])
        self.assertIs(result["high_signal"], True)
        self.assertIn("hypothesis_marker", cues(result))

    def test_hypothesis_we_now_ask(self):
        result = compare_narrative_texts(
            "We ask whether training increases wages.",
            "We now ask whether training changes wage growth instead.",
        )
        self.assertEqual(kinds(result), ["hypothesis_change_candidate"])
        self.assertIs(result["high_signal"], True)
        self.assertIn("hypothesis_marker", cues(result))

    def test_aim_of_study_change_is_a_hypothesis_change(self):
        result = compare_narrative_texts(
            "The aim of this study is to estimate the effect of X on Y.",
            "The aim of this study is to estimate the association between X and Y.",
        )
        self.assertEqual(kinds(result), ["hypothesis_change_candidate"])
        self.assertIs(result["high_signal"], True)
        self.assertIn("hypothesis_marker", cues(result))
        self.assertIn("causal→correlational", cues(result))

    def test_no_longer_test_is_hypothesis_change_not_invalidation(self):
        result = compare_narrative_texts(
            "We test hypothesis H1: X increases Y.",
            "We no longer test H1; the research question is now whether X predicts Y.",
        )
        self.assertEqual(kinds(result), ["hypothesis_change_candidate"])
        self.assertIs(result["high_signal"], True)
        found = cues(result)
        self.assertIn("hypothesis_marker", found)
        self.assertFalse(
            any(cue.startswith("invalidation_marker") for cue in found),
            "Removing a test should not be reported as a result invalidation",
        )

    def test_revise_with_hypothesis_frame_is_hypothesis_change(self):
        result = compare_narrative_texts(
            "We revise the analysis.", "We revise our hypothesis."
        )
        self.assertEqual(kinds(result), ["hypothesis_change_candidate"])
        self.assertIn("hypothesis_marker", cues(result))

    def test_revise_without_hypothesis_frame_stays_text_changed(self):
        result = compare_narrative_texts(
            "We revise the analysis.", "We revise the model."
        )
        self.assertEqual(kinds(result), ["text_changed"])
        self.assertEqual(cues(result), [])
        self.assertIs(result["high_signal"], False)

    def test_chinese_withdrawal_is_high_signal(self):
        result = compare_narrative_texts(
            "该模型可以泛化到新数据。",
            "该模型无法泛化到新数据，我们不能再依赖它。",
        )
        self.assertIs(result["available"], True)
        self.assertIs(result["text_changed"], True)
        self.assertIs(result["high_signal"], True)
        self.assertIn(
            kinds(result)[0],
            {"conclusion_reversal", "result_invalidation_candidate"},
        )
        found = cues(result)
        self.assertTrue(any(cue.startswith("antonym:") for cue in found))
        self.assertIn("negation_added", found)
        self.assertTrue(
            any(cue.startswith("invalidation_marker") for cue in found)
        )

    def test_chinese_qualifier_scope(self):
        result = compare_narrative_texts(
            "所有参与者都出现了改善。", "仅部分参与者出现了改善。"
        )
        self.assertEqual(kinds(result), ["qualifier_change_candidate"])
        self.assertIs(result["high_signal"], True)
        found = cues(result)
        self.assertIn("scope:所有→仅", found)
        self.assertIn("scope:所有→部分", found)

    def test_chinese_hypothesis_change(self):
        result = compare_narrative_texts(
            "研究假设是X影响Y。", "研究问题改为X是否与Y相关。"
        )
        self.assertEqual(kinds(result), ["hypothesis_change_candidate"])
        self.assertIs(result["high_signal"], True)
        self.assertIn("hypothesis_marker", cues(result))

    def test_chinese_causal_to_correlational(self):
        result = compare_narrative_texts(
            "该政策导致就业上升。", "该政策与就业上升相关。"
        )
        self.assertEqual(kinds(result), ["qualifier_change_candidate"])
        self.assertIs(result["high_signal"], True)
        self.assertIn("causal→correlational", cues(result))


class TestLineAlignmentAndPureBlocks(unittest.TestCase):
    def test_multiline_replace_is_one_candidate_with_line_locators(self):
        previous = (
            "Intro.\n"
            "The model generalizes well.\n"
            "We trust the conclusion.\n"
            "End."
        )
        current = (
            "Intro.\n"
            "The model fails to generalize.\n"
            "We can no longer rely on the conclusion.\n"
            "End."
        )
        result = compare_narrative_texts(previous, current, path="paper.md")
        self.assertEqual(len(result["candidates"]), 1)
        candidate = result["candidates"][0]
        self.assertEqual(candidate["kind"], "conclusion_reversal")
        self.assertIs(result["high_signal"], True)
        self.assertEqual(candidate["before_lines"], [2, 3])
        self.assertEqual(candidate["after_lines"], [2, 3])
        self.assertEqual(candidate["before_locator"], "lines=2-3")
        self.assertEqual(candidate["after_locator"], "lines=2-3")
        self.assertIn("The model generalizes well.", candidate["before"])
        self.assertIn("We trust the conclusion.", candidate["before"])
        self.assertIn("The model fails to generalize.", candidate["after"])
        self.assertIn(
            "We can no longer rely on the conclusion.", candidate["after"]
        )

    def test_multiple_replace_blocks_get_separate_locators(self):
        previous = (
            "We ran the baseline analysis.\n"
            "The model generalizes well.\n"
            "We reviewed the protocol.\n"
            "The effect is significant.\n"
        )
        current = (
            "We ran the baseline analysis.\n"
            "The model fails to generalize.\n"
            "We reviewed the protocol.\n"
            "The effect is not significant.\n"
        )
        result = compare_narrative_texts(previous, current)
        self.assertEqual(len(result["candidates"]), 2)
        self.assertEqual(
            [candidate["before_lines"] for candidate in result["candidates"]],
            [[2], [4]],
        )
        self.assertEqual(
            [candidate["after_lines"] for candidate in result["candidates"]],
            [[2], [4]],
        )
        self.assertEqual(
            [candidate["before_locator"] for candidate in result["candidates"]],
            ["line=2", "line=4"],
        )
        self.assertEqual(kinds(result), ["conclusion_reversal"] * 2)

    def test_formatting_inside_a_changed_line_preserves_raw_text(self):
        previous = (
            "# **Title**\n"
            "- The model generalizes well.\n"
            "- Point one.\n"
        )
        current = (
            "Title\n"
            "The model fails to generalize.\n"
            "* Point one.\n"
        )
        result = compare_narrative_texts(previous, current)
        self.assertEqual(len(result["candidates"]), 1)
        candidate = result["candidates"][0]
        self.assertEqual(candidate["kind"], "conclusion_reversal")
        self.assertEqual(candidate["before_lines"], [2])
        self.assertEqual(candidate["after_lines"], [2])
        self.assertEqual(candidate["before"], "- The model generalizes well.")
        self.assertEqual(candidate["after"], "The model fails to generalize.")
        self.assertEqual(candidate["before_locator"], "line=2")
        self.assertEqual(candidate["after_locator"], "line=2")

    def test_pure_addition_ordinary_reports_text_changed_only(self):
        result = compare_narrative_texts(
            "Line one.\nLine two.", "Line one.\nLine two.\nLine three."
        )
        self.assertIs(result["available"], True)
        self.assertIs(result["text_changed"], True)
        self.assertEqual(result["candidates"], [])
        self.assertIs(result["high_signal"], False)
        self.assertTrue(
            any("Pure additions" in note for note in result["notes"])
        )

    def test_pure_deletion_ordinary_reports_text_changed_only(self):
        result = compare_narrative_texts(
            "Line one.\nOld line.\nLine two.", "Line one.\nLine two."
        )
        self.assertIs(result["available"], True)
        self.assertIs(result["text_changed"], True)
        self.assertEqual(result["candidates"], [])
        self.assertIs(result["high_signal"], False)
        self.assertTrue(
            any("Pure additions" in note for note in result["notes"])
        )

    def test_pure_insertion_with_retraction_is_reported_with_direction(self):
        result = compare_narrative_texts(
            "The model generalizes well.",
            "The model generalizes well.\nWe can no longer rely on the model.",
        )
        self.assertIs(result["text_changed"], True)
        self.assertIs(result["high_signal"], True)
        self.assertEqual(kinds(result), ["result_invalidation_candidate"])
        candidate = result["candidates"][0]
        self.assertEqual(candidate["before"], "")
        self.assertEqual(candidate["before_lines"], [])
        self.assertEqual(candidate["before_locator"], "")
        self.assertEqual(candidate["after_lines"], [2])
        self.assertEqual(candidate["after_locator"], "line=2")
        self.assertIn("inserted_only", candidate["cues"])
        self.assertIn("invalidation_marker:no longer", candidate["cues"])
        self.assertIn("inserted_only", candidate["note"])

    def test_pure_deletion_with_invalidation_is_reported_with_direction(self):
        result = compare_narrative_texts(
            "Line one.\nThe analysis failed.\nLine two.",
            "Line one.\nLine two.",
        )
        self.assertIs(result["text_changed"], True)
        self.assertIs(result["high_signal"], True)
        self.assertEqual(kinds(result), ["result_invalidation_candidate"])
        candidate = result["candidates"][0]
        self.assertEqual(candidate["before"], "The analysis failed.")
        self.assertEqual(candidate["before_lines"], [2])
        self.assertEqual(candidate["after"], "")
        self.assertEqual(candidate["after_lines"], [])
        self.assertEqual(candidate["after_locator"], "")
        self.assertIn("deleted_only", candidate["cues"])
        self.assertIn("invalidation_removed", candidate["cues"])
        self.assertTrue(
            any(
                cue.startswith("invalidation_removed:")
                for cue in candidate["cues"]
            )
        )
        self.assertIn("deleted_only", candidate["note"])

    def test_pure_insertion_with_qualifier_is_reported_with_direction(self):
        result = compare_narrative_texts(
            "The model generalizes well.",
            "The model generalizes well.\nOnly some patients improved.",
        )
        self.assertEqual(kinds(result), ["qualifier_change_candidate"])
        self.assertIs(result["high_signal"], True)
        candidate = result["candidates"][0]
        self.assertIn("inserted_only", candidate["cues"])
        self.assertTrue(
            any(cue.startswith("scope_added:only") for cue in candidate["cues"])
        )


class TestCapsAndTruncation(unittest.TestCase):
    @staticmethod
    def mixed_blocks():
        previous = "\nSep.\n".join(
            [
                "The study uses a linear model.",
                "We ran the analysis.",
                "Research question: does X affect Y?",
                "All participants improved.",
            ]
        )
        current = "\nSep.\n".join(
            [
                "We fit a linear regression.",
                "The analysis failed.",
                "The research question is now: how does X affect Y?",
                "Only some participants improved.",
            ]
        )
        return previous, current

    def test_max_candidates_truncates_and_prioritizes(self):
        previous, current = self.mixed_blocks()
        result = compare_narrative_texts(
            previous, current, max_candidates=2
        )
        self.assertEqual(len(result["candidates"]), 2)
        self.assertIs(result["truncated"], True)
        self.assertIs(result["high_signal"], True)
        self.assertIs(result["text_changed"], True)
        self.assertEqual(
            kinds(result),
            ["result_invalidation_candidate", "hypothesis_change_candidate"],
        )
        self.assertEqual(
            [candidate["before_lines"] for candidate in result["candidates"]],
            [[3], [5]],
        )
        self.assertEqual(
            [candidate["after_lines"] for candidate in result["candidates"]],
            [[3], [5]],
        )
        self.assertTrue(
            any("Only 2 of 4 candidates" in note for note in result["notes"])
        )
        self.assertTrue(
            any("max_candidates=2" in note for note in result["notes"])
        )

    def test_zero_and_negative_max_candidates(self):
        previous, current = self.mixed_blocks()
        zero = compare_narrative_texts(previous, current, max_candidates=0)
        self.assertEqual(zero["candidates"], [])
        self.assertIs(zero["truncated"], True)
        self.assertIs(zero["high_signal"], False)
        self.assertIs(zero["text_changed"], True)
        self.assertTrue(
            any("max_candidates=0" in note for note in zero["notes"])
        )

        negative = compare_narrative_texts(
            previous, current, max_candidates=-1
        )
        self.assertEqual(negative["candidates"], [])
        self.assertIs(negative["truncated"], True)
        self.assertIs(negative["high_signal"], False)
        self.assertTrue(
            any("negative" in note for note in negative["notes"])
        )

    def test_invalid_max_candidates_falls_back_to_default(self):
        previous, current = self.mixed_blocks()
        result = compare_narrative_texts(
            previous, current, max_candidates="two"
        )
        self.assertEqual(len(result["candidates"]), 4)
        self.assertIs(result["truncated"], False)
        self.assertTrue(
            any("max_candidates" in note for note in result["notes"])
        )
        self.assertIs(result["high_signal"], True)

    def test_default_cap_keeps_twelve_candidates(self):
        names = [
            "alpha",
            "beta",
            "gamma",
            "delta",
            "epsilon",
            "zeta",
            "eta",
            "theta",
            "iota",
            "kappa",
            "lambda",
            "mu",
            "nu",
            "xi",
        ]
        previous_lines = []
        current_lines = []
        for name in names:
            previous_lines.append(f"The {name} study uses a linear model.")
            previous_lines.append(f"Separator {name}.")
            current_lines.append(
                f"We fit a linear regression for the {name} study."
            )
            current_lines.append(f"Separator {name}.")
        result = compare_narrative_texts(
            "\n".join(previous_lines), "\n".join(current_lines)
        )
        self.assertEqual(len(result["candidates"]), MAX_NARRATIVE_CANDIDATES)
        self.assertEqual(len(result["candidates"]), 12)
        self.assertIs(result["truncated"], True)
        self.assertIs(result["text_changed"], True)
        self.assertIs(result["high_signal"], False)
        self.assertTrue(
            any("Only 12 of 14 candidates" in note for note in result["notes"])
        )
        self.assertTrue(
            all(kind == "text_changed" for kind in kinds(result))
        )

    def test_long_excerpts_are_truncated_around_the_change(self):
        prefix = "A" * 300
        suffix = "B" * 300
        previous = prefix + " the model generalizes well " + suffix
        current = prefix + " the model fails to generalize " + suffix
        result = compare_narrative_texts(previous, current)
        self.assertEqual(kinds(result), ["conclusion_reversal"])
        self.assertIs(result["high_signal"], True)
        self.assertIs(result["truncated"], True)
        candidate = result["candidates"][0]
        self.assertLessEqual(len(candidate["before"]), MAX_CANDIDATE_TEXT_CHARS)
        self.assertLessEqual(len(candidate["after"]), MAX_CANDIDATE_TEXT_CHARS)
        self.assertIn("generalizes", candidate["before"])
        self.assertIn("fails", candidate["after"])
        self.assertTrue(candidate["before"].startswith("…"))
        self.assertTrue(candidate["after"].endswith("…"))
        self.assertTrue(
            any(
                "shortened" in note and "500" in note
                for note in result["notes"]
            )
        )


if __name__ == "__main__":
    unittest.main()
