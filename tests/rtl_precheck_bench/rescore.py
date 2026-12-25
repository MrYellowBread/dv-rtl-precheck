"""Rebuild the public exercise, check its identity and score the first responses."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from generate import generate
from score import score, verify_inputs


def main():
    with TemporaryDirectory() as name:
        root = Path(name)
        blind, keyfile = root/"inputs", root/"key.json"
        generate(blind, keyfile, 524729)
        # The originally frozen Windows key used CRLF. The generator now emits LF.
        digest = hashlib.sha256(keyfile.read_text("utf8").replace("\n", "\r\n").encode()).hexdigest()
        if digest != "5b9e0918af4c96c0c0df9f440b5d081cda39d9a91176efd4d7c102c661f30e0c":
            raise SystemExit("Corpus changed. Check generator and Python version.")
        key = json.loads(keyfile.read_text("utf8"))
        verify_inputs(key,blind)
        rows = []
        for filename in ("pc_a.json","pc_b.json"):
            path = Path(__file__).resolve().parent/"results"/filename
            rows.extend(json.loads(path.read_text("utf-8-sig"))["findings"])
        result = score(key,{"findings":rows})
        print(json.dumps(result,indent=2))
        if result["issues"] or result["missed_ids"] or result["impact"]["accepted"] != result["impact"]["expected"]:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
