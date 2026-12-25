"""Validate precheck evidence, never infer functional correctness."""
from pathlib import Path
import re


def require(ok, why):
    if not ok:
        raise ValueError(why)


def words(row, names, label):
    require(isinstance(row, dict), label)
    for k in names.split():
        require(isinstance(row.get(k), str) and row[k].strip(), f"{label}: missing {k}")


def table(rows, fields, key="id"):
    index = {}
    require(isinstance(rows, list), fields)
    for r in rows:
        words(r, key + " " + fields, fields)
        require(r[key] not in index, "duplicate " + r[key])
        index[r[key]] = r
    return index


def validate(d, root=None):
    words(d, "run top config fingerprint mode", "design")
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}", d["run"]), "invalid run")
    instances = table(d["instances"], "module source", "path")
    require(d["top"] in instances, "unresolved top")
    for edge in d["links"]:
        words(edge, "from to label", "link")
        require(edge["from"] in instances and edge["to"] in instances, "unknown endpoint")
    ct = table(d["contracts"], "rule source kind")
    pts = table(d["points"], "feature category risk target expected source")
    sc = table(d["scenarios"], "tp config stimulus status")
    require(pts and sc, "no planned checks")
    sources = {}

    def check_line(ref, code=""):
        path, sep, line = ref.rpartition(":")
        require(sep and path and line.isdecimal() and int(line) > 0, f"invalid location {ref}")
        if root is None:
            return
        require(path in d["files"], f"source not indexed: {path}")
        if path not in sources:
            sources[path] = (Path(root) / path).read_text(encoding="utf-8-sig", errors="replace").splitlines()
        rows = sources[path]
        require(int(line) <= len(rows) and rows[int(line)-1].strip(), "unresolved " + ref)
        if code:
            require(code.strip() in rows[int(line)-1], "snippet disagrees with source " + ref)

    for c in ct.values():
        require(c["kind"] in ("spec", "assertion", "protocol", "reference", "invariant", "assumption"),
                "unsupported oracle")
    for gap in d["gaps"]:
        words(gap, "target reason next", "gap")
    for name, s in sc.items():
        status = s["status"]
        require(s["tp"] in pts and status in ("planned", "blocked", "traced", "matched", "mismatch", "hypothetical"), name)
        require(isinstance(s.get("steps"), list), name + " steps")
        if s.get("compare"):
            require(s["compare"] in sc and s["compare"] != name, name + " control")
        if status in ("blocked", "planned", "traced"):
            words(s, "reason", name)
        if status not in ("planned", "blocked"):
            require(s["steps"], name + " missing trace")
        if status in ("matched", "mismatch", "hypothetical"):
            require(s.get("contract") in ct, name + " oracle")
            if status == "matched":
                require(ct[s["contract"]]["kind"] != "assumption", name + " assumed match")
        cycles = set()
        observations = []
        for t in s["steps"]:
            words(t, "cycle instance source code branch", name)
            require(t["cycle"] not in cycles and t["instance"] in instances, name + " cycle or instance")
            cycles.add(t["cycle"])
            for phase in ("pre", "post"):
                require(isinstance(t.get(phase), dict) and t[phase], name + " " + phase)
            check_line(t["source"], t["code"] if status != "hypothetical" else "")
            if t.get("expected") or t.get("observed"):
                words(t, "expected observed", name)
                observations.append(t["expected"] != t["observed"])
        if status in ("matched", "mismatch", "hypothetical"):
            require(observations and (status == "hypothetical" or any(observations) == (status == "mismatch")),
                    name + " outcome disagrees with observations")
    require(set(pts) == {s["tp"] for s in sc.values()}, "unbound test point")
    for b in table(d["branches"], "condition source status").values():
        require(b["status"] in ("hit", "open", "blocked"), b["id"])
        check_line(b["source"])
        if b["status"] == "hit":
            require(any(b["id"] in t.get("hits", []) and t["source"] == b["source"]
                        for t in sc[b["scenario"]]["steps"]) and sc[b["scenario"]]["status"]
                    not in ("planned", "hypothetical"), "no branch witness " + b["id"])
    roots = set()
    fs = table(d["findings"], "grade severity title root source instance contract scenario first failure legal minimal impact refutation review")
    for name, f in fs.items():
        require(f["grade"] in ("A", "B") and f["instance"] in instances, name)
        key = (f["source"], f["root"].strip())
        require(key not in roots, "group same root " + name)
        roots.add(key)
        s, c = sc[f["scenario"]], ct[f["contract"]]
        require(s["status"] == "mismatch" and s["contract"] == c["id"], name + " missing mismatch")
        control = sc[s["compare"]]
        require(control["status"] in ("matched", "traced") and control["stimulus"] != s["stimulus"]
                and control["steps"] != s["steps"], name + " control")
        for other in f.get("related", []):
            require(sc[other]["status"] == "mismatch", name + " related")
        first = next((i for i,t in enumerate(s["steps"]) if t["cycle"] == f["first"]), None)
        fail = next(i for i,t in enumerate(s["steps"]) if t.get("expected") and t["expected"] != t["observed"])
        require(first is not None and first <= fail and s["steps"][fail]["cycle"] == f["failure"],
                name + " wrong divergence")
        t = s["steps"][first]
        require(t["source"] == f["source"] and t["instance"] == f["instance"], name + " wrong root")
        if f["grade"] == "B":
            words(f, "assumption", name)
            require(c["kind"] == "assumption" and not f.get("fix"), name + " conditional")
            continue
        require(c["kind"] != "assumption" and not f.get("assumption") and control["status"] == "matched"
                and control["contract"] == c["id"], name + " missing independent rule/control")
        if control["tp"] != s["tp"]:
            words(s, "control_basis", name + " cross-point control")
        fix = f["fix"]
        words(fix, "rationale", name)
        require(isinstance(fix["checks"], list) and fix["checks"], name + " impact")
        for check in fix["checks"]:
            words(check, "target result", name)
        if fix.get("diff"):
            h = sc[fix["scenario"]]
            require(h["status"] == "hypothetical" and all(h[k] == s[k] for k in ("config","stimulus","tp","contract")),
                    name + " inconsistent fix replay")
            def window(row):
                return [(step["cycle"], step.get("expected") or "") for step in row["steps"]]
            require(window(h) == window(s), name + " changed fix observation window")
            require(any(t["cycle"] == f["failure"] and t.get("expected") == t.get("observed") ==
                        s["steps"][fail]["expected"] for t in h["steps"]) and
                    all(t.get("expected") == t.get("observed") for t in h["steps"]), name + " ineffective fix")
        else:
            words(fix, "blocked", name)
    return d


def feedback(d, answer):
    require(all(answer[k] == d[k] for k in ("run","fingerprint")), "stale review")
    choices = table(answer["decisions"], "decision")
    require(set(choices) <= {f["id"] for f in d["findings"]}, "unknown finding")
    for r in choices.values():
        require(r["decision"] in ("pending","confirmed","intent","false_positive","spec")
                and isinstance(r.get("note",""), str), "invalid decision")
    require(isinstance(answer["scenarios"], list) and set(answer["scenarios"]) <=
            {s["id"] for s in d["scenarios"]}, "unknown scenario")
    return answer
