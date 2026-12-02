"""Deterministic review of structured coaching evidence."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

MAX_BYTES = 2_000_000
MAX_ROWS = 10_000
VERDICTS = {"supported", "contradicted", "unknown", "contested"}
SEVERITY = {"PASS": 0, "REVIEW": 1, "BLOCK": 2}


class InputError(ValueError):
    """The input does not satisfy the scorecard contract."""


def fields(value: Any, required: set[str], optional: set[str], where: str) -> None:
    if type(value) is not dict:
        raise InputError(f"{where}: expected an object")
    if not required <= value.keys():
        raise InputError(f"{where}: missing required fields {sorted(required - value.keys())}")
    if unexpected := value.keys() - required - optional:
        raise InputError(f"{where}: unexpected fields {sorted(unexpected, key=repr)}")


def natural(value: Any, minimum: int, maximum: int, where: str) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise InputError(f"{where}: expected an integer from {minimum} to {maximum}")
    return value


def identifier(value: Any, where: str) -> str:
    if type(value) is not str or not value or len(value) > 200 or any(
        ch.isspace() or not ch.isprintable() for ch in value
    ):
        raise InputError(f"{where}: expected a nonempty token of at most 200 characters")
    return value


def rows(value: Any, where: str) -> list[Any]:
    if type(value) is not list or len(value) > MAX_ROWS:
        raise InputError(f"{where}: expected an array of at most {MAX_ROWS} rows")
    return value


def _read_checks(raw: Any) -> dict[str, bool]:
    checks = {}
    for i, row in enumerate(rows(raw, "checks")):
        where = f"checks[{i}]"
        fields(row, {"id", "critical"}, set(), where)
        check = identifier(row["id"], where + ".id")
        if check in checks or type(row["critical"]) is not bool:
            raise InputError(f"{where}: id must be unique and critical must be boolean")
        checks[check] = row["critical"]
    if not any(checks.values()):
        raise InputError("checks: at least one critical check is required")
    return checks


def _read_observations(
    raw: Any, checks: dict[str, bool],
) -> dict[str, list[dict[str, Any]]]:
    histories: dict[str, list[dict[str, Any]]] = {check: [] for check in checks}
    for i, row in enumerate(rows(raw, "observations")):
        where = f"observations[{i}]"
        fields(row, {"id", "turn", "kind", "evidence"}, {"verdict", "supersedes"}, where)
        check = identifier(row["id"], where + ".id")
        if check not in histories:
            raise InputError(f"{where}: unknown check id")
        turn = natural(row["turn"], 1, 1_000_000_000, where + ".turn")
        proofs = [identifier(ref, where + ".evidence") for ref in rows(row["evidence"], where)]
        if len(set(proofs)) != len(proofs):
            raise InputError(f"{where}: evidence references must be distinct")
        kind = row["kind"]
        if kind == "assertion":
            state = row.get("verdict")
            if type(state) is not str or state not in VERDICTS:
                raise InputError(f"{where}: assertion needs a valid verdict")
            needed = {"supported": 1, "contradicted": 1, "contested": 2, "unknown": 0}[state]
            if len(proofs) < needed:
                raise InputError(f"{where}: {state} requires at least {needed} evidence references")
        elif kind == "abstention" and "verdict" not in row:
            state = "abstained"
        else:
            raise InputError(f"{where}: expected an assertion or an abstention without verdict")
        supersedes = None
        if "supersedes" in row:
            supersedes = natural(row["supersedes"], 1, turn - 1, where + ".supersedes")
        histories[check].append({"turn": turn, "state": state, "evidence": proofs,
                                 "supersedes": supersedes})
    for check, history in histories.items():
        history.sort(key=lambda row: row["turn"])
        previous = None
        for row in history:
            if row["supersedes"] != previous:
                raise InputError(f"{check}: each later observation must supersede the immediately preceding turn")
            previous = row["turn"]
    return histories


def _rubric(raw: Any) -> dict[str, Any] | None:
    criteria = []
    seen = set()
    points = weight = 0
    for i, row in enumerate(rows(raw, "rubric")):
        where = f"rubric[{i}]"
        fields(row, {"id", "weight", "score"}, set(), where)
        criterion = identifier(row["id"], where + ".id")
        if criterion in seen:
            raise InputError(f"{where}: duplicate rubric criterion")
        seen.add(criterion)
        w = natural(row["weight"], 1, 10_000, where + ".weight")
        s = natural(row["score"], 0, 100, where + ".score")
        weight += w
        points += w * s
        criteria.append({"id": criterion, "weight": w, "score": s})
    if not weight:
        return None
    return {"criteria": criteria, "weighted_points": points, "total_weight": weight,
            "percent_basis_points": (points * 200 + weight) // (2 * weight)}


def evaluate(payload: Any) -> dict[str, Any]:
    """Return current gate, evidence history and non-gating feedback."""
    fields(payload, {"checks", "observations"}, {"rubric", "through_turn"}, "input")
    checks = _read_checks(payload["checks"])
    histories = _read_observations(payload["observations"], checks)
    cutoff = None
    if "through_turn" in payload:
        cutoff = natural(payload["through_turn"], 0, 1_000_000_000, "through_turn")
    report = []
    for check, critical in checks.items():
        history = [row for row in histories[check] if cutoff is None or row["turn"] <= cutoff]
        current = history[-1] if history else None
        state = current["state"] if current else "omitted"
        if not critical:
            action = "ADVISORY"
        elif state == "supported":
            action = "PASS"
        elif state == "contradicted":
            action = "BLOCK"
        else:
            action = "REVIEW"
        report.append({"id": check, "critical": critical, "state": state, "action": action,
                       "current": current, "superseded": history[:-1]})
    return {"gate": max((row["action"] for row in report if row["critical"]), key=SEVERITY.__getitem__),
            "through_turn": cutoff, "checks": report,
            "optional_rubric": _rubric(payload.get("rubric", []))}


def _pairs(entries: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = {}
    for key, value in entries:
        if key in obj:
            raise InputError("JSON contains a duplicate object member")
        obj[key] = value
    return obj


def _nonfinite(token: str) -> None:
    raise InputError(f"not valid JSON: {token}")


def load_document(path: Path) -> Any:
    with path.open("rb") as handle:
        data = handle.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise InputError("JSON file exceeds 2 MB")
    return json.loads(data.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=_nonfinite)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    judge = commands.add_parser("evaluate", help="evaluate a scorecard document")
    judge.add_argument("document", type=Path)
    judge.add_argument("--through-turn", type=int, help="override the report snapshot")
    baseline = commands.add_parser("baseline", help="literal equality teaching baseline")
    baseline.add_argument("expected")
    baseline.add_argument("actual")
    args = parser.parse_args(argv)
    if args.command == "baseline":
        print(json.dumps({"literal_match": args.expected == args.actual}))
        return 0 if args.expected == args.actual else 1
    try:
        payload = load_document(args.document)
        if args.through_turn is not None and type(payload) is dict:
            payload["through_turn"] = args.through_turn
        result = evaluate(payload)
    except (OSError, ValueError, RecursionError) as error:
        print(f"scorecard: {error}", file=sys.stderr)
        return 4
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return {"PASS": 0, "BLOCK": 2, "REVIEW": 3}[result["gate"]]


if __name__ == "__main__":
    raise SystemExit(main())
