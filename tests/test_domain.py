from unittest import TestCase

from app.domain.contracts import DEMOS, OTHER_POLICY, POLICY, QUERY, RECORDS
from app.domain.comparison import replay
from app.domain.engine import evaluate
from app.domain.workflow import apply


NATIVE = {"text": "试戴", "palm_mm": 198, "hand_mm": 185, "minute": 480}
FIXTURES = [{"query": QUERY, "expected_id": "GF-101"},
            {"query": {**NATIVE, "liner_mm": 0}, "expected_id": "GF-103"}]


class GloveTests(TestCase):
    def test_demos(self):
        for query, expected in DEMOS:
            items = evaluate(query, RECORDS, POLICY, {})["items"]
            self.assertEqual(items[0]["id"] if items else None, expected)

    def test_millimeter_schema_preserves_legacy_default(self):
        native = evaluate(NATIVE, RECORDS, OTHER_POLICY, {})
        legacy = evaluate(QUERY, RECORDS, OTHER_POLICY, {})
        self.assertEqual(native["items"], legacy["items"])
        self.assertEqual(native["metadata"]["normalization"]["palm_mm"], "palm_mm")
        self.assertEqual(legacy["metadata"]["normalization"]["palm_mm"], "palm_cm")
        self.assertEqual(legacy["metadata"]["normalization"]["liner_mm"], "default")

    def test_explicit_liner_and_cuff_change_fit(self):
        result = evaluate({**NATIVE, "liner_mm": 0}, RECORDS, OTHER_POLICY, {})
        self.assertEqual(result["items"][0]["id"], "GF-103")
        result = evaluate({**NATIVE, "liner_mm": 0, "min_cuff_mm": 198}, RECORDS, OTHER_POLICY, {})
        self.assertEqual(result["items"][0]["id"], "GF-101")

    def test_stale_and_future_samples_suppressed(self):
        result = evaluate(NATIVE, RECORDS, OTHER_POLICY, {})
        self.assertEqual(result["metadata"]["rejected_source"]["stale"], 1)
        self.assertNotIn("GF-104", [row["id"] for row in result["items"]])
        future = evaluate({**NATIVE, "minute": 448}, RECORDS, OTHER_POLICY, {})
        self.assertEqual(future["metadata"]["rejected_source"]["future"], 3)

    def test_rollout_requires_fixture_coverage_and_exact_proof(self):
        target = {"feature_schema": "mm-v2", "fixtures": FIXTURES}
        flattened = apply("preview_schema", {**target, "fixtures": [{"query": QUERY, "expected_id": "GF-101"}] * 2},
                          RECORDS, POLICY, {})["response"]
        self.assertIn("native", flattened["missing_coverage"])
        preview = apply("preview_schema", target, RECORDS, POLICY, {})["response"]
        self.assertTrue(preview["passed"])
        with self.assertRaises(ValueError):
            apply("activate_schema", {**target, "proof": "wrong"}, RECORDS, POLICY, {})
        active = apply("activate_schema", {**target, "proof": preview["proof"]}, RECORDS, POLICY, {})["policy"]
        self.assertEqual(active["feature_schema"], "mm-v2")

    def test_sources_only_move_forward_and_require_real_inspection(self):
        update = {**{key: value for key, value in RECORDS[0].items() if key not in ("line",)},
                  "minute": 480}
        old = apply("stock_observation", {**update, "observed_minute": 444}, RECORDS, POLICY, {})
        self.assertEqual(old["response"]["status"], "older_source_ignored")
        with self.assertRaises(ValueError):
            apply("stock_observation", {**update, "stock": 0}, RECORDS, POLICY, {})
        new = apply("stock_observation", {**update, "observed_minute": 479, "stock": 0}, RECORDS, POLICY, {})
        results = evaluate(QUERY, [new["changes"][0], *RECORDS[1:]], POLICY, {})["items"]
        self.assertNotIn("GF-101", [item["id"] for item in results])
        self.assertEqual({row["action"] for row in results}, {"compare_in_person"})

    def test_conflicting_features_and_incompatible_inputs_raise(self):
        with self.assertRaises(ValueError):
            evaluate({**NATIVE, "palm_cm": 20.8}, RECORDS, OTHER_POLICY, {})
        with self.assertRaises(ValueError):
            evaluate(NATIVE, RECORDS, POLICY, {})
        with self.assertRaises(ValueError):
            evaluate({**QUERY, "liner_mm": 0}, RECORDS, POLICY, {})


CANDIDATE = {**POLICY, "max_length_error_mm": 1.5}
COHORT_QUERY = {"text": "试戴", "palm_cm": 19.8, "hand_cm": 18.3, "minute": 480}


class ComparisonTests(TestCase):
    def case(self, fit_base, fit_candidate, tried_base=True, tried_candidate=True, query=COHORT_QUERY):
        trials = []
        if tried_base:
            trials.append({"event": 1, "customer": "c1", "glove": "GF-101", "fit": fit_base})
        if tried_candidate:
            trials.append({"event": 2, "customer": "c1", "glove": "GF-103", "fit": fit_candidate})
        result = replay([{"customer": "c1", "query": query}], trials, RECORDS, POLICY, CANDIDATE)
        return result["cases"][0]

    def test_changed_choice_needs_both_tryons_and_prefers_fit(self):
        # Base picks GF-101, candidate picks GF-103 for this hand length.
        winner = self.case(False, True)
        self.assertEqual((winner["base_top"], winner["candidate_top"]), ("GF-101", "GF-103"))
        self.assertEqual(winner["verdict"], "win")
        loser = self.case(True, False)
        self.assertEqual(loser["verdict"], "loss")
        equal = self.case(True, True)
        self.assertEqual(equal["verdict"], "tie")

    def test_untried_or_unconcluded_pairs_are_unknown(self):
        self.assertEqual(self.case(False, True, tried_candidate=False)["reason"], "not_tried")
        self.assertEqual(self.case(False, None)["reason"], "no_conclusion")
        self.assertEqual(self.case(None, True)["reason"], "no_conclusion")

    def test_same_first_choice_is_a_tie_without_trial_facts(self):
        same = {"text": "试戴", "palm_cm": 19.8, "hand_cm": 18.5, "minute": 480}
        result = replay([{"customer": "c1", "query": same}], [], RECORDS, POLICY, CANDIDATE)
        self.assertEqual(result["cases"][0]["verdict"], "tie")
        self.assertEqual(result["counts"], {"win": 0, "loss": 0, "tie": 1, "unknown": 0})

    def test_missing_measurements_or_no_recommendation_is_unknown(self):
        missing = {"text": "试戴", "hand_cm": 18.3, "minute": 480}
        result = replay([{"customer": "c1", "query": missing}], [], RECORDS, POLICY, CANDIDATE)
        self.assertEqual(result["cases"][0]["reason"], "missing_measurement")
        # A hand length that the candidate policy rejects leaves only one side ranked.
        rejected = {"text": "试戴", "palm_cm": 19.8, "hand_cm": 19.0, "minute": 480}
        result = replay([{"customer": "c1", "query": rejected}], [], RECORDS, POLICY, CANDIDATE)
        self.assertEqual(result["cases"][0]["reason"], "no_recommendation")

    def test_cutoff_ignores_late_trial_records(self):
        trials = [{"event": 1, "customer": "c1", "glove": "GF-101", "fit": False},
                  {"event": 2, "customer": "c1", "glove": "GF-103", "fit": True}]
        signed = replay([{"customer": "c1", "query": COHORT_QUERY}], trials[:1], RECORDS, POLICY, CANDIDATE, 1)
        self.assertEqual(signed["counts"]["unknown"], 1)
        later = replay([{"customer": "c1", "query": COHORT_QUERY}], trials, RECORDS, POLICY, CANDIDATE)
        self.assertEqual(later["counts"]["win"], 1)
