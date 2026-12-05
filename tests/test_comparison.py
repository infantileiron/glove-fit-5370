from app.domain.contracts import POLICY
from app.errors import Conflict, Forbidden
from tests.support import CatalogCase, EDITOR, PUBLISHER, VIEWER

CANDIDATE = {**POLICY, "max_length_error_mm": 1.5}
COUNTER = VIEWER


def member(customer, hand_cm):
    return {"customer": customer, "query": {"text": "试戴", "palm_cm": 19.8,
                                            "hand_cm": hand_cm, "minute": 480}}


# Under the baseline rule this hand ranks GF-101 first; the candidate swaps in GF-103.
CHANGED = member("c1", 18.3)
UNCHANGED = member("c2", 18.5)


class ComparisonCase(CatalogCase):
    def setUp(self):
        super().setUp()
        self.generation = self.seed()
        self.revision = self.candidate()
        self.counter = COUNTER

    def candidate(self):
        return self.edit("stage", {"policy": CANDIDATE}, "candidate-policy")["revision"]

    def operate(self, command, payload, key, actor=None):
        body = {"command": command, "payload": payload, "expected_generation": None}
        return self.edit("operate", body, key, actor or self.counter)["response"]

    def trial(self, customer, glove, fit, key):
        return self.operate("record_trial", {"customer": customer, "glove": glove, "fit": fit}, key)

    def cohort(self, members):
        return {"base_revision": 1, "candidate_revision": self.revision,
                "members": members, "generation": self.generation}

    def sign(self, members, key, **extra):
        payload = {**self.cohort(members), **extra}
        return self.edit("operate", {"command": "sign_comparison", "payload": payload,
                                     "expected_generation": self.generation}, key, PUBLISHER)["response"]

    def verify(self, identifier, key):
        return self.operate("verify_comparison", {"comparison_id": identifier}, key)


class ComparisonTests(ComparisonCase):
    def test_replay_uses_query_time_and_release_snapshot(self):
        payload = {**self.cohort([CHANGED, UNCHANGED]), "generation": self.generation}
        result = self.operate("compare_rules", payload, "compare")
        self.assertEqual(result["counts"], {"win": 0, "loss": 0, "tie": 1, "unknown": 1})
        self.assertEqual(result["snapshot"], self.catalog.status()["generation"] and result["snapshot"])
        tops = {case["customer"]: (case["base_top"], case["candidate_top"]) for case in result["cases"]}
        self.assertEqual(tops["c1"], ("GF-101", "GF-103"))
        self.assertEqual(tops["c2"], ("GF-101", "GF-101"))

    def test_changed_choice_counts_win_after_both_tryons(self):
        self.trial("c1", "GF-101", False, "t1")
        self.trial("c1", "GF-103", True, "t2")
        result = self.operate("compare_rules", self.cohort([CHANGED]), "compare")
        self.assertEqual(result["counts"], {"win": 1, "loss": 0, "tie": 0, "unknown": 0})
        self.assertEqual(result["cases"][0]["verdict"], "win")

    def test_untried_pair_stays_unknown(self):
        self.trial("c1", "GF-101", False, "t1")
        result = self.operate("compare_rules", self.cohort([CHANGED]), "compare")
        self.assertEqual(result["counts"]["unknown"], 1)
        self.assertEqual(result["cases"][0]["reason"], "not_tried")

    def test_signed_result_replays_exactly_after_unrelated_supplement(self):
        self.trial("c1", "GF-101", False, "t1")
        self.trial("c1", "GF-103", True, "t2")
        signed = self.sign([CHANGED, UNCHANGED], "sign")
        self.assertEqual(signed["counts"], {"win": 1, "loss": 0, "tie": 1, "unknown": 0})
        # A late try-on for a customer outside the cohort does not disturb the signed result.
        self.trial("zz-other", "GF-103", True, "unrelated")
        report = self.verify(signed["comparison_id"], "verify")
        self.assertTrue(report["reproduced"])
        self.assertTrue(report["valid"])
        self.assertEqual(report["counts"], signed["counts"])
        self.assertEqual(report["changed"], [])

    def test_supplement_that_moves_win_or_unknown_invalidates_and_blocks_enabling(self):
        self.trial("c1", "GF-101", False, "t1")
        signed = self.sign([CHANGED], "sign")
        self.assertEqual(signed["counts"]["unknown"], 1)
        late = self.trial("c1", "GF-103", True, "late")
        self.assertEqual(late["invalidated"], [signed["comparison_id"]])
        report = self.verify(signed["comparison_id"], "verify")
        self.assertTrue(report["reproduced"])
        self.assertFalse(report["valid"])
        self.assertEqual(report["counts"]["win"], 1)
        # Enabling the candidate rule is paused until the counts are recomputed and signed again.
        with self.assertRaisesRegex(Conflict, "invalidated"):
            self.edit("publish", {"revision": self.revision, "expected_generation": self.generation},
                      "enable-now")
        # Signing the current counts clears the pause and publishing proceeds.
        new = self.sign([CHANGED], "resign", expected_counts={"win": 1, "loss": 0, "tie": 0, "unknown": 0})
        self.assertNotIn(signed["comparison_id"], [new["comparison_id"]])
        published = self.edit("publish", {"revision": self.revision, "expected_generation": self.generation},
                              "enable-after-resign")
        self.assertEqual(published["revision"], self.revision)

    def test_late_supplement_that_does_not_move_counts_still_passes(self):
        self.trial("c2", "GF-103", True, "t1")
        signed = self.sign([UNCHANGED], "sign")
        self.assertEqual(signed["counts"]["tie"], 1)
        # The same first choice stays a tie no matter what was tried afterwards.
        late = self.trial("c2", "GF-101", True, "late")
        self.assertEqual(late["invalidated"], [])
        self.assertTrue(self.verify(signed["comparison_id"], "verify")["valid"])

    def test_signing_rejects_counts_changed_since_review(self):
        self.trial("c1", "GF-103", True, "t1")
        self.trial("c1", "GF-101", False, "t2")
        with self.assertRaisesRegex(Conflict, "changed after"):
            self.sign([CHANGED], "stale", expected_counts={"win": 0, "loss": 0, "tie": 0, "unknown": 1})

    def test_verify_detects_a_tampered_conclusion(self):
        self.trial("c1", "GF-101", False, "t1")
        self.trial("c1", "GF-103", True, "t2")
        signed = self.sign([CHANGED], "sign")
        with self.catalog.store.transaction(write=True) as db:
            db.execute("UPDATE comparisons SET counts=? WHERE id=?",
                       ('{"win":0,"loss":0,"tie":0,"unknown":1}', signed["comparison_id"]))
        report = self.verify(signed["comparison_id"], "verify")
        self.assertFalse(report["signature_matches"])
        self.assertFalse(report["valid"])

    def test_counter_can_record_and_replay_but_not_sign(self):
        self.operate("compare_rules", self.cohort([UNCHANGED]), "compare", VIEWER)
        with self.assertRaises(Forbidden):
            self.edit("operate", {"command": "sign_comparison", "payload": self.cohort([UNCHANGED]),
                                  "expected_generation": None}, "no-sign", VIEWER)
        # An editor can sign instead, since it holds edit authority.
        self.edit("operate", {"command": "sign_comparison", "payload": self.cohort([UNCHANGED]),
                              "expected_generation": None}, "editor-sign", EDITOR)
