import json
from pathlib import Path
from evaluator import evaluate

if __name__ == '__main__':
    root = Path(__file__).parent
    cases = list((root / "cases").glob("*.json"))
    failed = []
    for path in cases:
        case = json.loads(path.read_text(encoding="utf8"))
        pair = json.loads((root / "fixtures" / path.name).read_text(encoding="utf8"))
        if evaluate(case, pair["good"]) or not evaluate(case, pair["bad"]):
            failed.append(path.name)
    print(json.dumps(dict(agent="dv-rtl-precheck", cases=len(cases), failed=failed)))
    raise SystemExit(int(len(cases) < 5 or bool(failed)))
