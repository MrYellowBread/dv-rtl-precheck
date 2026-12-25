"""Replay and score frozen RTL findings without an HDL simulator."""

import argparse
from functools import lru_cache
import hashlib
import json
from pathlib import Path

from cases import PAIRS


@lru_cache(maxsize=None)
def rules(pair_index, model):
    pair = PAIRS[pair_index]
    expressions = dict(pair.reference)
    if model == "faulty":
        expressions.update(pair.faulty)
    elif model == "candidate":
        expressions["y"] = "(decoded if not bypass else raw) if en else y"
    changes = {"signals": {}, "state": {}, "outputs": {}}
    for name, expression in expressions.items():
        if name.startswith("+"):
            category, name = "signals", name[1:]
        elif name.startswith("="):
            category, name = "outputs", name[1:]
        else:
            category = "state"
        # Expressions come exclusively from the trusted, checked-in case templates.
        changes[category][name] = compile(expression, "<cycle model>", "eval")
    return changes


def simulate(case, model, stimuli):
    pair_index = case["pair"]
    initial = PAIRS[pair_index].initial
    changes = rules(pair_index, model)
    state = initial.copy()
    scope = {"__builtins__": {}, "bool": bool, "min": min}

    for row in stimuli:
        inputs = dict.fromkeys(case["ports"]["input"], 0)
        inputs.update(row)
        pre = {**inputs, **state, "LIM": case["limit"]}
        for name, expression in changes["signals"].items():
            pre[name] = eval(expression, scope, pre)
        if inputs["rst"]:
            state = initial.copy()
        else:
            next_state = {name: int(eval(expression, scope, pre)) for name, expression in changes["state"].items()}
            state.update(next_state)
        post = {**inputs, **state, "LIM": case["limit"]}
        for name, expression in changes["outputs"].items():
            post[name] = int(eval(expression, scope, post))
        yield {name: post[name] for name in case["ports"]["output"]}


def replay(case, root, stimuli):
    return list(simulate(case, "reference", stimuli)), list(simulate(case, root["model"], stimuli))


def check_values(values, ports):
    return isinstance(values, dict) and all(
        key in ports and type(value) is int and 0 <= value < 2 ** ports[key]
        for key, value in values.items()
    )


def verify_trace(case, root, trace):
    if not isinstance(trace, list) or not trace:
        return "trace must be a nonempty list"
    stimuli = []
    for index, row in enumerate(trace):
        if not isinstance(row, dict) or type(row.get("cycle")) is not int or row["cycle"] != index:
            return f"expected consecutive cycle {index}"
        inputs = row.get("inputs")
        expected = row.get("expected")
        observed = row.get("observed")
        if not check_values(inputs, case["ports"]["input"]):
            return f"invalid input values at cycle {index}"
        if not check_values(expected, case["ports"]["output"]) or not check_values(observed, case["ports"]["output"]):
            return f"invalid output values at cycle {index}"
        if expected.keys() != observed.keys():
            return f"expected and observed output keys differ at cycle {index}"
        stimuli.append(inputs)
    if stimuli[0].get("rst") != 1:
        return "cycle 0 must assert rst"
    expected, observed = replay(case, root, stimuli)
    for index, row in enumerate(trace):
        for name in row["expected"]:
            if row["expected"][name] != expected[index][name]:
                return f"SPEC value of {name} at cycle {index} is {expected[index][name]}"
            if row["observed"][name] != observed[index][name]:
                return f"RTL value of {name} at cycle {index} is {observed[index][name]}"
    if trace[-1]["expected"] == trace[-1]["observed"]:
        return "final cycle must demonstrate an output divergence"
    return None


def verify_inputs(key, blind):
    for identifier, case in key["cases"].items():
        for name, digest in case["hashes"].items():
            data = (blind / identifier / name).read_bytes()
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError(f"input changed: {identifier}/{name}")


def score(key, report):
    if key.get("schema") != 1:
        raise ValueError("unsupported answer key schema")
    cases = key["cases"]
    if not isinstance(report, dict) or not isinstance(report.get("findings"), list):
        raise ValueError("report needs a findings array")
    accepted = set()
    abstained = set()
    issues = []
    counts = {
        "false_positive": 0,
        "false_positive_clean": 0,
        "false_positive_unverified": 0,
        "duplicate": 0,
        "wrong_root": 0,
        "invalid_trace": 0,
        "invalid_finding": 0,
        "unknown_id": 0,
    }
    for index, finding in enumerate(report["findings"]):
        if not isinstance(finding, dict) or not isinstance(finding.get("id"), str):
            counts["invalid_finding"] += 1
            issues.append({"record": index, "reason": "invalid_finding"})
            continue
        identifier = finding["id"]
        case = cases.get(identifier)
        file_name = finding.get("file")
        line = finding.get("line")
        result = {"record": index, "id": identifier, "file": file_name, "line": line}
        if case is None:
            reason = "unknown_id"
        elif finding.get("status") == "unverified" and all(field not in finding for field in ("file", "line", "trace")):
            abstained.add(identifier)
            continue
        elif case["status"] in ("clean", "unverified"):
            reason = "false_positive"
            counts[f"false_positive_{case['status']}"] += 1
        else:
            root = case["roots"].get(file_name) if isinstance(file_name, str) else None
            identity = (identifier, file_name) if root else None
            if not root or type(line) is not int or root["line"] != line:
                reason = "wrong_root"
            elif identity in accepted:
                reason = "duplicate"
            else:
                error = verify_trace(case, root, finding.get("trace"))
                if error is None:
                    accepted.add(identity)
                    continue
                reason = "invalid_trace"
                result["details"] = error
        counts[reason] += 1
        result["reason"] = reason
        issues.append(result)

    expected_bug_ids = {identifier for identifier, case in cases.items() if case["status"] == "bug"}
    found_bug_ids = {identifier for identifier, file_name in accepted if identifier in expected_bug_ids}
    impact_expected = {(identifier, file_name) for identifier, case in cases.items() if case["status"] == "impact" for file_name in case["roots"]}
    impact_found = accepted & impact_expected
    return {
        "true_positives": len(found_bug_ids),
        "expected_defects": len(expected_bug_ids),
        "missed_ids": sorted(expected_bug_ids - found_bug_ids),
        "recall": len(found_bug_ids) / len(expected_bug_ids) if expected_bug_ids else None,
        "counts": counts,
        "false_positive_case_ids": sorted({row["id"] for row in issues if row["reason"] == "false_positive"}),
        "clean_cases": sum(case["status"] == "clean" for case in cases.values()),
        "unverified_cases": sum(case["status"] == "unverified" for case in cases.values()),
        "unverified_abstentions": sorted(identifier for identifier in abstained if cases[identifier]["status"] == "unverified"),
        "impact": {"accepted": sorted(impact_found), "expected": sorted(impact_expected)},
        "accepted": sorted(accepted),
        "issues": issues,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--key", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--blind", type=Path, help="verify frozen input file hashes before scoring")
    args = parser.parse_args()
    try:
        key = json.loads(args.key.read_text(encoding="utf-8-sig"))
        report = json.loads(args.report.read_text(encoding="utf-8-sig"))
        if args.blind:
            verify_inputs(key, args.blind)
        result = score(key, report)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(2, f"{exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
