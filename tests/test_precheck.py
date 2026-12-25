"""Exercise the real offline precheck CLI and evidence gates."""
import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

from precheck_demo import demo
from evidence_check import validate
from precheck import compare
from render_report import html, summary

CLI = demo.REPO / "scripts/precheck.py"


class PrecheckTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.d = demo.example()
        for file in self.d["files"]:
            shutil.copyfile(demo.SAMPLES/file, self.root/file)

    def cli(self, *args, reject=False):
        proc = subprocess.run([sys.executable, "-B", str(CLI), "--root", str(self.root), *map(str,args)],
                              capture_output=True, encoding="utf8", errors="replace",
                              env={**os.environ, "PYTHONUTF8":"1"})
        if reject:
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("precheck:", proc.stderr)
            return
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_roundtrip(self):
        run = self.d["run"]
        args = ("index","--run",run,"--config","WIDTH=8","slot.sv","spec.md")
        path = Path(self.cli(*args)["edit"])
        self.assertEqual(json.loads(path.read_text("utf8"))["top"], "bridge")
        self.assertIn(".rtl-precheck", path.as_posix())
        self.assertFalse((self.root / ".dv-agent").exists())
        self.cli(*args, reject=True)
        path.write_text(json.dumps(self.d), encoding="utf8")
        self.assertEqual(self.cli("validate",run)["high"], 1)
        result = self.cli("render",run)
        self.assertTrue(Path(result["report"]).is_file())
        self.assertFalse(self.cli("status",run)["unrendered"])
        self.assertEqual(self.cli("compare",run,run)["scenarios"]["STALL"], "仍有分歧")
        review = self.root/"review.json"
        answer = dict(run=run,fingerprint=result["fingerprint"],scenarios=["RECOVER"],
                      decisions=[dict(id="BUF-001",decision="confirmed")])
        review.write_text(json.dumps(answer), encoding="utf8")
        self.assertTrue(Path(self.cli("review",run,review)["saved"]).exists())
        for bad in (dict(fingerprint="old"), dict(scenarios=["other"]), dict(decisions=[dict(id="BUF-001",decision="unknown")])):
            review.write_text(json.dumps({**answer,**bad}),encoding="utf8")
            self.cli("review",run,review,reject=True)
        rtl = self.root/"slot.sv"
        self.assertEqual(rtl.read_bytes(), (demo.SAMPLES/"slot.sv").read_bytes())
        rtl.write_bytes(rtl.read_bytes()+b"\n")
        self.assertEqual(self.cli("status",run)["changed"],["slot.sv"])
        self.cli("render",run,reject=True)

    def test_rejections(self):
        for change in [
            lambda d: d["contracts"][0].update(kind="assumption"),
            lambda d: d["scenarios"][0]["steps"][3].update(observed="0x11"),
            lambda d: d["scenarios"][0]["steps"][2].update(code="made up"),
            lambda d: d["scenarios"][0].update(compare="CANCEL"),
            lambda d: d["branches"][1].update(scenario="QUIET_FULL"),
            lambda d: d["findings"][1].update(grade="A"),
            lambda d: d["findings"].append(dict(d["findings"][0],id="again")),
            lambda d: d["findings"][0].update(failure="C2"),
            lambda d: d["scenarios"][3].update(stimulus="other"),
            lambda d: d["scenarios"][3]["steps"].pop(),
        ]:
            d = copy.deepcopy(self.d)
            change(d)
            with self.subTest(line=change.__code__.co_firstlineno), self.assertRaises(ValueError):
                validate(d,self.root)

    def test_output_and_versions(self):
        validate(self.d,self.root)
        self.assertIn("已比对 3 个场景", summary(self.d))
        self.assertNotIn("ASK-001",summary(self.d))
        self.d["findings"][0]["title"] = "</script><img onerror=fail>"
        self.assertNotIn("</script><img", html(self.d))
        new = copy.deepcopy(self.d)
        new["files"]["slot.sv"] = "different"
        self.assertEqual(compare(self.d,new)["scenarios"]["STALL"],"未复核")
        new["config"] = "other"
        self.assertEqual(compare(self.d,new)["scenarios"]["STALL"],"条件变化")

    def test_filelist_documents(self):
        (self.root/"sources.f").write_text("slot.sv\n", encoding="utf8")
        with ZipFile(self.root/"spec.docx","w") as z:
            z.writestr("word/document.xml",'<doc xmlns="test"><p><r><t>保持稳定</t></r></p></doc>')
        with ZipFile(self.root/"test.xlsx","w") as z:
            z.writestr("xl/sharedStrings.xml",'<sst xmlns="test"><si><t>握手</t></si></sst>')
            z.writestr("xl/worksheets/sheet1.xml",'<sheet xmlns="test"><row><c r="A2" t="s"><v>0</v></c></row></sheet>')
        data = demo.build(self.root,["sources.f","spec.docx","test.xlsx"],"","default")
        self.assertEqual([i["path"] for i in data["instances"]], ["bridge","bridge.u_q"])
        self.assertEqual(data["documents"][0]["text"],"保持稳定")
        self.assertIn("A2=握手",data["documents"][1]["text"])
        self.assertEqual(self.cli("selftest")["templates"],156)
        self.assertEqual(self.cli("bits",8,"0xff")["signed"],-1)

    def test_planned_only(self):
        d = self.d
        d.update(findings=[],contracts=[],branches=[],points=[d["points"][1]],scenarios=[d["scenarios"][6]])
        d["scenarios"][0].pop("contract")
        validate(d,self.root)
        self.assertIn("尚无完成比对",summary(d))
