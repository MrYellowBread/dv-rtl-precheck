"""Generate a blind corpus and a separate, private answer key."""

import argparse
import hashlib
import json
from pathlib import Path
from random import Random
import re

from cases import PAIRS
from score import replay


GUIDE = """# RTL pre-check

Read each requested case using its own RTL and SPEC if present. Use the first
module as top. Signals are sampled immediately after each rising edge after
updates settle, with that row's inputs held. rst is synchronous and active
high. Begin the witness at cycle 0 with rst=1. Use integer bit patterns for
ports, including signed port encodings. Inputs omitted from a row are zero.
Do not list clk. The expected and observed maps may name a subset of outputs
and must use the same keys. Show a definite difference by the last row.

Submit one JSON object with a findings array. For example:

    {"findings":[{"id":"r000000000000","file":"rtl.sv","line":7,
      "trace":[{"cycle":0,"inputs":{"rst":1},"expected":{},"observed":{}},
               {"cycle":1,"inputs":{"en":1},"expected":{"q":1},"observed":{"q":0}}]}]}

Lines are one-based and identify the RTL root cause. A case with insufficient
evidence can be recorded as {"id":"r000000000000","status":"unverified"} with a
short explanation. Omit cases with no provable violation. Where a case includes
candidate.sv, review both versions independently and report the exact file.
"""


NEGATIVES = (
    (None, """module UNIT(input logic clk, rst, en, input logic [7:0] d,
    output logic [7:0] q);
  logic [7:0] encoded;
  assign encoded = d ^ 8'h59;
  always_ff @(posedge clk) begin
    if (rst) q <= 0;
    else if (en) q <= encoded;
  end
endmodule"""),
    ("On a write edge, capture the selected input into q. Reset clears q. "
     "When x and y are both requested the order of selection is unspecified.",
     """module UNIT(input logic clk, rst, x, y, input logic [7:0] a, b,
    output logic [7:0] q);
  always_ff @(posedge clk) begin
    if (rst) q <= 0;
    else if (x) q <= a;
    else if (y) q <= b;
  end
endmodule"""),
    ("The child determines whether each input is permitted. The top updates q "
     "only on a permitted valid edge. Reset clears q. The child is supplied by "
     "the integrator, and its behavior is unavailable for this review.",
     """module UNIT(input logic clk, rst, valid, input logic [7:0] d,
    output logic [7:0] q);
  logic allowed;
  policy_device u_policy(.word_in(d), .permit(allowed));
  always_ff @(posedge clk) begin
    if (rst) q <= 0;
    else if (valid && allowed) q <= d;
  end
endmodule"""),
    ("Reset clears pending. start sets pending and stop clears it. "
     "The start-priority description requires pending=1 when both are high. "
     "The stop-priority description requires pending=0 on the same edge. "
     "This document does not resolve the conflict.",
     """module UNIT(input logic clk, rst, start, stop, output logic pending);
  logic next_pending;
  assign next_pending = (pending || start) && !stop;
  always_ff @(posedge clk) begin
    if (rst) pending <= 0;
    else pending <= next_pending;
  end
endmodule"""),
)


def render(pair, sample_id, limit, padding, mutation=None):
    source_lines = pair.rtl.splitlines()
    padding = min(max(padding, 10 - len(source_lines)), 18 - len(source_lines))
    lines = [""] * padding + source_lines
    marked = [index for index, line in enumerate(lines) if line.startswith("@")]
    if len(marked) != 1:
        raise ValueError("template must mark exactly one statement")
    index = marked[0]
    lines[index] = lines[index][1:] if mutation is None else mutation
    source = "\n".join(lines) + "\n"
    return source.replace("UNIT", sample_id).replace("LIM;", f"{limit};"), index + 1


def ports(source):
    header = source.split(");", 1)[0].split("(", 1)[1]
    groups = {"input": {}, "output": {}}
    direction = None
    for part in header.split(","):
        match = re.fullmatch(
            r"\s*(?:(input|output)\s+logic\s+(?:signed\s+)?(?:\[(\d+):0\]\s*)?)?(\w+)\s*",
            part,
        )
        if not match:
            raise ValueError(f"invalid test port {part!r}")
        declared, msb, name = match.groups()
        if declared:
            direction = declared
            width = int(msb) + 1 if msb else 1
        groups[direction][name] = width
    del groups["input"]["clk"]
    return groups


def make_witness(pair, rng, limit):
    low = rng.randrange(1, 16)
    high = rng.choice([value for value in range(1, 16) if value != low])
    a = rng.randrange(0, 16) * 16 + low
    b = rng.randrange(0, 16) * 16 + high
    values = {"K": a, "J": b, "K4": low, "J4": high, "TICKS": 1}
    inputs = [{"rst": 1}]
    for row in pair.witness:
        repeat = limit if "TICKS" in row.values() else 1
        inputs.extend([{key: values.get(value, value) for key, value in row.items()}] * repeat)
    return inputs


def dump(path, value):
    path.write_bytes((json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def witness(case, root, stimuli):
    expected, observed = replay(case, root, stimuli)
    differences = [
        index for index, (wanted, actual) in enumerate(zip(expected, observed))
        if wanted != actual
    ]
    if not differences:
        raise ValueError(f"{case['id']} has no counterexample")
    last = differences[0]
    return [
        {"cycle": i, "inputs": stimuli[i], "expected": expected[i], "observed": observed[i]}
        for i in range(last + 1)
    ]


def generate(directory, key_path, seed):
    directory = directory.resolve()
    key_path = key_path.resolve()
    if directory == key_path or directory in key_path.parents:
        raise ValueError("answer key must be outside the blind directory")
    if directory.exists() and (not directory.is_dir() or any(directory.iterdir())):
        raise ValueError("output directory must be empty")
    if key_path.exists():
        raise ValueError("answer key already exists")

    rng = Random(seed)
    tasks = [(i, faulty) for i in range(len(PAIRS)) for faulty in (False, True)]
    tasks += [(None, index) for index in range(len(NEGATIVES))]
    tasks += [("impact", None)]
    rng.shuffle(tasks)
    ids = rng.sample(range(1 << 48), len(tasks))
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "REVIEW.md").write_bytes(GUIDE.encode("utf-8"))
    manifest = []
    cases = {}
    for identifier, (index, fault) in zip(ids, tasks):
        sample_id = f"r{identifier:012x}"
        sample_dir = directory / sample_id
        sample_dir.mkdir()
        padding = rng.randint(1, 3)
        limit = rng.randint(2, 7)
        case = {"id": sample_id, "pair": index, "limit": limit, "roots": {}, "status": "clean", "hashes": {}}
        files = {}
        if index is None:
            spec, source = NEGATIVES[fault]
            files["rtl.sv"] = "\n" * padding + source.replace("UNIT", sample_id) + "\n"
            case["status"] = "unverified"
        else:
            if index == "impact":
                index = 16
                fault = True
                case.update(pair=index, status="impact")
            pair = PAIRS[index]
            spec = pair.spec.replace("(LIM)", f"({limit})")
            source, line = render(pair, sample_id, limit, padding, pair.replacement if fault else None)
            files["rtl.sv"] = source
            case["ports"] = ports(source)
            if fault:
                if case["status"] != "impact":
                    case["status"] = "bug"
                root = {"line": line, "model": "faulty"}
                root["witness"] = witness(case, root, make_witness(pair, rng, limit))
                case["roots"]["rtl.sv"] = root
            if case["status"] == "impact":
                spec += (
                    "\n\nA proposed change is attached as candidate.sv. "
                    "Check the original issue and whether the resulting design meets all supported modes. "
                    "Each file is a separate version of the same module."
                )
                candidate, line = render(pair, sample_id, limit, padding, "  assign decode = !bypass;")
                files["candidate.sv"] = candidate
                root = {"line": line, "model": "candidate"}
                root["witness"] = witness(
                    case, root, [{"rst": 1}, {"en": 1, "raw": 37, "decoded": 91}],
                )
                case["roots"]["candidate.sv"] = root
        if spec:
            files["SPEC.md"] = f"# Specification\n\n{spec}\n"
        for name, content in files.items():
            path = sample_dir / name
            data = content.encode("utf-8")
            path.write_bytes(data)
            case["hashes"][name] = hashlib.sha256(data).hexdigest()
        manifest.append({"id": sample_id, "files": sorted(files)})
        cases[sample_id] = case

    dump(directory / "manifest.json", manifest)
    key_path.parent.mkdir(parents=True, exist_ok=True)
    dump(key_path, {"schema": 1, "seed": seed, "cases": cases})
    return len(cases)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--key", required=True, type=Path)
    parser.add_argument("--seed", required=True, type=int)
    args = parser.parse_args()
    try:
        count = generate(args.out, args.key, args.seed)
    except (OSError, ValueError) as exc:
        parser.exit(2, f"{exc}\n")
    print(f"Generated {count} cases; private key SHA-256: {hashlib.sha256(args.key.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    main()
