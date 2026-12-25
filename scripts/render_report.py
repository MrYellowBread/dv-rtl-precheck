"""Render only user-facing evidence. No RTL execution or external resources."""
import json
from pathlib import Path

ASSETS = Path(__file__).resolve().parents[1] / "assets"


def html(d):
    data = {k: d[k] for k in ("run top config fingerprint mode instances links contracts "
                              "points scenarios findings gaps branches").split()}
    page = (ASSETS / "report.html").read_text(encoding="utf8")
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    for key, tag in [("STYLE", "<style>" + (ASSETS/"report.css").read_text(encoding="utf8") + "</style>"),
                     ("SCRIPT", "<script>" + (ASSETS/"report.js").read_text(encoding="utf8") + "</script>"),
                     ("DATA", '<script id="data" type="application/json">' + payload + "</script>")]:
        slot = "<!--" + key + "-->"
        if page.count(slot) != 1:
            raise ValueError("bad report template: " + key)
        page = page.replace(slot, tag)
    return page


def summary(d):
    a = [f for f in d["findings"] if f["grade"] == "A"]
    rules = {c["id"] for c in d["contracts"] if c["kind"] != "assumption"}
    count = sum(s["status"] in ("matched", "mismatch") and s.get("contract") in rules for s in d["scenarios"])
    lines = [f'# {d["top"]} · {d["run"]}', "", "AI 源码推演，未经仿真。", "",
             f'已比对 {count} 个场景，高可信根因 {len(a)} 个，范围缺口 {len(d["gaps"])} 项。', ""]
    lines += [f'- {x["id"]} {x["title"]} · {x["source"]} · {x["scenario"]} · {x["first"]} → {x["failure"]}' for x in a]
    if not a:
        lines.append("本次已比对范围内未发现高可信缺陷。" if count else "尚无完成比对的场景。")
    return "\n".join(lines) + "\n"
