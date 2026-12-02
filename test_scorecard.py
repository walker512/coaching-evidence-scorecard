"""Behavior and command-line integration tests using fictional data."""

from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scorecard import InputError, evaluate

ROOT = Path(__file__).resolve().parent
EXAMPLE = json.loads((ROOT / "example.json").read_text(encoding="utf-8"))


def case(*observations):
    return {"checks": [{"id": "claim", "critical": True}], "observations": list(observations)}


def assertion(state, proofs, turn=1, **extra):
    return {"id": "claim", "kind": "assertion", "verdict": state,
            "evidence": proofs, "turn": turn, **extra}


def run(*args):
    return subprocess.run([sys.executable, "-B", str(ROOT / "scorecard.py"), *args],
                          capture_output=True, text=True, check=False)


class ScorecardTests(unittest.TestCase):
    def test_higher_tone_cannot_override_exact_contradiction(self):
        data = dict(EXAMPLE, through_turn=2)
        result = evaluate(data)
        self.assertEqual(result["gate"], "BLOCK")
        self.assertEqual(result["optional_rubric"]["percent_basis_points"], 9900)
        self.assertEqual([row["state"] for row in result["checks"]],
                         ["contradicted", "supported", "omitted"])

    def test_explicit_correction_changes_gate_but_keeps_history(self):
        result = evaluate(EXAMPLE)
        store = result["checks"][0]
        self.assertEqual((result["gate"], store["state"]), ("PASS", "supported"))
        self.assertEqual(store["current"]["supersedes"], 2)
        self.assertEqual(store["superseded"][0]["state"], "contradicted")

    def test_unknown_contested_abstention_omission_remain_distinct(self):
        abstention = {"id": "claim", "turn": 1, "kind": "abstention", "evidence": []}
        for data, state in (
            (case(assertion("unknown", [])), "unknown"),
            (case(assertion("contested", ["store/a", "store/b"])), "contested"),
            (case(abstention), "abstained"),
            (case(), "omitted"),
        ):
            with self.subTest(state=state):
                result = evaluate(data)
                self.assertEqual(result["gate"], "REVIEW")
                self.assertEqual(result["checks"][0]["state"], state)

    def test_optional_fact_disagreement_is_advisory_not_suppressed(self):
        payload = deepcopy(EXAMPLE)
        payload["observations"][-1] = dict(assertion("contradicted", ["x"], turn=4), id="next-step")
        result = evaluate(payload)
        self.assertEqual(result["gate"], "PASS")
        self.assertEqual(result["checks"][-1]["action"], "ADVISORY")
        self.assertEqual(result["checks"][-1]["state"], "contradicted")

    def test_unordered_observations_and_exact_cutoff(self):
        data = dict(EXAMPLE, observations=EXAMPLE["observations"][::-1])
        self.assertEqual(evaluate(data), evaluate(EXAMPLE))
        for turn, gate in [(0, "REVIEW"), (1, "REVIEW"), (2, "BLOCK"),
                           (3, "BLOCK"), (4, "PASS"), (5, "PASS")]:
            with self.subTest(turn=turn):
                self.assertEqual(evaluate(dict(data, through_turn=turn))["gate"], gate)

    def test_unlinked_or_forked_corrections_rejected(self):
        original = assertion("contradicted", ["x"])
        correction = assertion("supported", ["x"], turn=2, supersedes=1)
        for bad in [case(original, assertion("supported", ["x"], turn=2)),
                    case(original, correction, assertion("supported", ["x"], turn=3, supersedes=1)),
                    case(correction), case(original, original)]:
            with self.subTest(bad=bad), self.assertRaises(InputError):
                evaluate(bad)

    def test_validated_whole_document_even_on_earlier_snapshot(self):
        bad = case(assertion("supported", ["x"]),
                   assertion("supported", [], turn=2, supersedes=1))
        with self.assertRaises(InputError):
            evaluate(dict(bad, through_turn=1))

    def test_evidence_required_and_unique(self):
        for state, refs in [("supported", []), ("contradicted", []), ("contested", ["x"]),
                            ("contested", ["x", "x"]), ("supported", ["line break\n"])]:
            with self.subTest(state=state, refs=refs), self.assertRaises(InputError):
                evaluate(case(assertion(state, refs)))

    def test_abstention_has_no_verdict(self):
        with self.assertRaises(InputError):
            evaluate(case({"id": "claim", "turn": 1, "kind": "abstention",
                           "verdict": "supported", "evidence": []}))

    def test_unknown_field_and_id_are_rejected(self):
        for bad in [dict(case(), rubirc=[]), case(dict(assertion("unknown", []), id="typo"))]:
            with self.subTest(bad=bad), self.assertRaises(InputError):
                evaluate(bad)

    def test_empty_or_advisory_only_contract_rejected(self):
        for checks in [[], [{"id": "claim", "critical": False}], [{"id": "claim", "critical": 1}]]:
            with self.subTest(checks=checks), self.assertRaises(InputError):
                evaluate(dict(case(), checks=checks))

    def test_exact_rubric_rounding_and_missing_feedback(self):
        rows = [{"id": "clarity", "weight": 1, "score": 100},
                {"id": "warmth", "weight": 5, "score": 99}]
        self.assertEqual(evaluate(dict(case(), rubric=rows))["optional_rubric"]["percent_basis_points"], 9917)
        self.assertIsNone(evaluate(case())["optional_rubric"])

    def test_strict_integers_for_turns_and_rubric(self):
        for value in [-1, 101, 100.0, True]:
            with self.subTest(value=value), self.assertRaises(InputError):
                evaluate(dict(case(), rubric=[{"id": "warmth", "weight": 1, "score": value}]))
        with self.assertRaises(InputError):
            evaluate(case(assertion("unknown", [], turn=True)))

    def test_cli_exit_matrix(self):
        for turn, exitcode, gate in [(0, 3, "REVIEW"), (2, 2, "BLOCK"), (4, 0, "PASS")]:
            with self.subTest(turn=turn):
                result = run("evaluate", str(ROOT / "example.json"), "--through-turn", str(turn))
                self.assertEqual(result.returncode, exitcode, result.stderr)
                self.assertEqual(json.loads(result.stdout)["gate"], gate)

    def test_cli_bad_input_is_not_a_business_decision(self):
        for contents in [b'{"checks":[],"checks":[]}', b'{"x":NaN}', b'\xff', b'{' + b' ' * 2_000_000]:
            with self.subTest(sample=contents[:20]), tempfile.TemporaryDirectory() as folder:
                data = Path(folder) / "bad.json"
                data.write_bytes(contents)
                result = run("evaluate", str(data))
                self.assertEqual(result.returncode, 4)
                self.assertEqual(result.stdout, "")
                self.assertTrue(result.stderr.startswith("scorecard:"))

    def test_literal_baseline_cannot_distinguish_two_channels(self):
        phrase = "You have 30 days to return it."
        for decision in ["supported", "contradicted", "unknown"]:
            with self.subTest(decision=decision):
                old = run("baseline", phrase, phrase)
                self.assertTrue(json.loads(old.stdout)["literal_match"])
                actual = evaluate(case(assertion(decision, ["test/source"])))
                self.assertEqual(actual["gate"], {"supported": "PASS", "contradicted": "BLOCK",
                                                   "unknown": "REVIEW"}[decision])


if __name__ == "__main__":
    unittest.main()
