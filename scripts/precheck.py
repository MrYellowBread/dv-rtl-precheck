"""Offline evidence operations for dv-rtl-precheck. Never executes an RTL design."""
import argparse
import csv
import io
import json
import hashlib
import re
from pathlib import Path

from evidence_check import validate, feedback, require
from render_report import ASSETS, html, summary


def encode(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True, allow_nan=False)


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".part")
    temp.write_text(data if isinstance(data, str) else encode(data)+"\n", encoding="utf8")
    temp.replace(path)


def locations(root, run):
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}", run), "invalid run")
    paths = [root/".rtl-precheck"/part/"rtl_precheck"/run for part in ("plan","evidence")]
    paths.append(root/".rtl-precheck"/"reports"/(run+"_rtl_precheck.html"))
    for p in paths:
        require(p.resolve() == p, "linked output directory")
    return paths


def stamp(d):
    return sha(encode({k:v for k,v in d.items() if k != "fingerprint"}).encode())


def stale(root, d):
    changed = []
    for file, digest in d["files"].items():
        path = (root/file).resolve()
        require(root in path.parents, "source outside project")
        if not path.is_file() or sha(path.read_bytes()) != digest:
            changed.append(file)
    return changed


def status(d):
    left = [s["id"] for s in d["scenarios"] if s["status"] in ("planned","blocked","traced")]
    return dict(run=d["run"], fingerprint=d["fingerprint"], pending=left,
                branches=[b["id"] for b in d["branches"] if b["status"] != "hit"],
                gaps=d["gaps"], high=sum(f["grade"] == "A" for f in d["findings"]))


def render(root, d):
    plan, ev, page = locations(root, d["run"])
    require(not stale(root,d), "inputs changed, re-index into a new run")
    validate(d, root)
    d["fingerprint"] = stamp(d)
    result = html(d)
    design = {k:d[k] for k in ("top","config","mode","instances","links")}
    write(plan/"design.json",design)
    write(plan/"contracts.json",d["contracts"])
    buf = io.StringIO(newline="")
    fields = ["id","feature","category","risk","target","expected","source"]
    writer = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    for point in d["points"]:
        writer.writerow({k:("'" if point[k].lstrip().startswith(("=","+","-","@")) else "")+point[k] for k in fields})
    write(plan/"testpoints.csv",buf.getvalue().replace("\r\n","\n"))
    for path, rows in [(plan/"scenarios",[{k:v for k,v in s.items() if k!="steps"} for s in d["scenarios"]]),
                       (ev/"traces",[dict(id=s["id"],steps=s["steps"]) for s in d["scenarios"]]),
                       (ev/"findings",d["findings"]),(ev/"branches",d["branches"]),
                       (ev/"fixes",[dict(id=f["id"],**f["fix"]) for f in d["findings"] if f.get("fix")])]:
        write(path.with_suffix(".jsonl"), "".join(encode(r)+"\n" for r in rows))
    write(ev/"manifest.json",{k:d[k] for k in ("run","fingerprint","files","config","top")})
    write(ev/"checkpoint.json", status(d))
    write(ev/"snapshots"/(d["fingerprint"]+".json"),d)
    write(page.with_name(page.stem+"_summary.md"),summary(d))
    write(page,result)
    write(ev/"analysis.json",d)
    return dict(report=str(page),**status(d))


def compare(old,new):
    validate(old)
    validate(new)
    changed = sorted(p for p in old["files"].keys() | new["files"].keys()
                     if old["files"].get(p) != new["files"].get(p))
    same = all(old.get(k) == new.get(k) for k in ("top","config","contracts","overrides"))
    after = {s["id"]:s for s in new["scenarios"]}
    results = {}
    for s in old["scenarios"]:
        t = after.get(s["id"])
        result = "未复核"
        if t:
            if not same or any(t.get(k) != s.get(k) for k in ("tp","stimulus","config","contract")):
                result = "条件变化"
            elif t["status"] in ("matched","mismatch"):
                obs = lambda row: [(u["cycle"],u["expected"]) for u in row["steps"] if u.get("expected")]
                if obs(s) != obs(t):
                    result = "检查窗口变化"
                elif changed and s["steps"] == t["steps"] and not t.get("rechecked"):
                    result = "未复核"
                elif s["status"] == "mismatch":
                    result = "复推未再现" if t["status"] == "matched" else "仍有分歧"
                else:
                    result = "一致" if t["status"] == "matched" else "出现分歧"
        results[s["id"]] = result
    return dict(changed=changed, scenarios=results)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root",type=Path,default=Path.cwd())
    sub = ap.add_subparsers(dest="cmd",required=True)
    ix = sub.add_parser("index")
    ix.add_argument("paths",nargs="+")
    ix.add_argument("--run",required=True)
    ix.add_argument("--top",default="")
    ix.add_argument("--config",default="default")
    ix.add_argument("--enhanced",action="store_true")
    ix.add_argument("--param", action="append", default=[], metavar="NAME=VALUE")
    for cmd in ("validate","render","status","review"):
        p = sub.add_parser(cmd)
        p.add_argument("run")
        if cmd == "review":
            p.add_argument("answer",type=Path)
    cp = sub.add_parser("compare")
    cp.add_argument("old")
    cp.add_argument("new")
    sub.add_parser("selftest")
    b = sub.add_parser("bits")
    b.add_argument("width",type=int)
    b.add_argument("value",type=lambda s:int(s,0))
    cat = sub.add_parser("catalog")
    cat.add_argument("category",nargs="?")
    a = ap.parse_args()
    root = a.root.resolve(strict=True)
    if a.cmd == "bits":
        require(0 < a.width <= 4096,"invalid width")
        v = a.value % (1 << a.width)
        return dict(unsigned=v,hex=hex(v),signed=v-(1<<a.width) if v>>(a.width-1) else v)
    if a.cmd in ("catalog","selftest"):
        cats = load(ASSETS/"stimulus_catalog.json")["categories"]
        ids = set()
        for c in cats:
            require(len(c["templates"]) >= 6,c["id"])
            for t in c["templates"]:
                require(t["id"] not in ids and all(t.get(k) for k in
                        "title bindings requires stimulus observe expect defect counterexample".split()),t["id"])
                ids.add(t["id"])
        require(len(cats)>=26 and len({c["id"] for c in cats})==len(cats),"catalog")
        if a.cmd == "catalog":
            return [c if a.category else [c["id"],c["title"]] for c in cats if not a.category or c["id"]==a.category]
        for file in ("report.html","report.js","report.css"):
            require((ASSETS/file).stat().st_size > 0,file)
        return dict(categories=len(cats),templates=len(ids))
    def read(run):
        data = load(locations(root,run)[1]/"analysis.json")
        require(data["run"] == run,"wrong run")
        return data
    if a.cmd == "compare":
        before, after = read(a.old), read(a.new)
        for snapshot in (before, after):
            require(snapshot["fingerprint"] == stamp(snapshot), "unrendered edits")
        require(not stale(root,after), "new run is stale")
        return compare(before,after)
    plan, ev, page = locations(root,a.run)
    if a.cmd == "index":
        from rtl_index import build
        path = ev/"analysis.json"
        require(not path.exists(), "run exists, use status or choose new run")
        require(not a.param or a.enhanced,"--param requires --enhanced")
        d = build(root,a.paths,a.top,a.config,a.enhanced,a.param)
        if a.param:
            d["config"] += " " + " ".join(a.param)
        d.update(run=a.run,points=[],scenarios=[],contracts=[],findings=[])
        d["fingerprint"] = stamp(d)
        write(path,d)
        write(ev/"index.json",d)
        return dict(edit=str(path),top=d["top"],files=len(d["files"]),gaps=d["gaps"])
    d = read(a.run)
    if a.cmd == "status":
        return dict(**status(d),changed=stale(root,d),unrendered=stamp(d)!=d["fingerprint"] or not page.exists(),
                    reviews=[p.name for p in (ev/"reviews").glob("*.json")])
    if (ev/"index.json").exists():
        require(load(ev/"index.json")["files"] == d["files"],"file inventory changed")
    if a.cmd == "render":
        return render(root,d)
    require(not stale(root,d),"source changed")
    validate(d,root)
    if a.cmd == "validate":
        return status(d)
    require(page.exists() and stamp(d)==d["fingerprint"],"render first")
    review = feedback(d,load(a.answer))
    path = ev/"reviews"/(sha(encode(review).encode())+".json")
    write(path,review)
    return dict(saved=str(path),requested=review["scenarios"])


if __name__=="__main__":
    try:
        print(encode(main()))
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        raise SystemExit(f"precheck: {exc}")
