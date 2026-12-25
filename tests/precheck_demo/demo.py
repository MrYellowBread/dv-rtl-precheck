"""Manually derived evidence for the documentation example. No DUT execution."""
from pathlib import Path
import sys
import shutil
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
SAMPLES = REPO / "examples/buffer"
sys.path.insert(0, str(REPO/"scripts"))
from rtl_index import build
from precheck import render, stamp


def example():
    d = build(SAMPLES, ["slot.sv","spec.md"], "bridge", "WIDTH=8")
    d["run"] = "demo_slot"
    d["mode"] = "示例 · 同步单时钟 · 逐拍推演"
    d["contracts"] = [dict(id="ORDER",kind="spec",source="spec.md:2–4",
        rule="除复位和 flush 外，每个已接收值按序交付一次。沿前采样，允许同拍出入，阻塞时上游保持原值。")]
    d["points"] = [dict(id="BUF_UT_001",feature="单项缓存保序",category="握手与背压",risk="高",
                   target="bridge.u_q · 满时背压后恢复",expected="先交付 A，再交付 B",source="spec.md:3"),
                   dict(id="BUF_UT_002",feature="清空优先级",category="取消与恢复",risk="高",
                   target="已有在途项时同步 flush",expected="不交付旧项",source="spec.md:2")]
    lines = (SAMPLES/"slot.sv").read_text().splitlines()
    def row(c, line, branch, inputs, after, expected="", observed="", code="", hits=()):
        rst, flush, v, ready, x, take, valid, q = inputs.split()
        return dict(cycle="C"+str(c),instance="bridge.u_q",source=f"slot.sv:{line}",
                    code=code or lines[line-1].strip(),branch=branch,
                    pre=dict(rst=rst,flush=flush,in_valid=v,in_ready=ready,in_data=x,
                             out_ready=take,out_valid=valid,out_data=q),
                    post=dict(out_valid=after[0],out_data=after[1]),
                    expected=expected,observed=observed,hits=list(hits))
    reset = row(0,12,"复位。未复位的数据无效","1 0 0 X 00 0 X XX",("0","XX"),hits=["reset"])
    accept = row(1,14,"入口握手，A=0x11 写入","0 0 1 1 11 0 0 XX",("1","11"))
    err = row(2,14,"满且背压。B=0x22 未握手，写使能仍成立","0 0 1 0 22 0 1 11",("1","22"),hits=["write"])
    fail = row(3,14,"沿前交付 B，误丢 A，同时接收 B","0 0 1 1 22 1 1 22",("1","22"),"0x11","0x22")
    drain = row(4,13,"交付 B，缓存变空","0 0 0 1 00 1 1 22",("0","22"),"0x22","0x22")
    normal = row(2,14,"解除背压，交付 A 并接收 B","0 0 1 1 22 1 1 11",("1","22"),"0x11","0x11")
    done = dict(drain,cycle="C3")
    flush = row(2,12,"flush 清空，无有效输出","0 1 0 0 00 0 1 11",("0","11"),"valid=0（沿后）","valid=0（沿后）",hits=["reset"])
    code = "if (in_valid && in_ready) out_data <= in_data;"
    hold = row(2,14,"B 未被接受，保留 A","0 0 1 0 22 0 1 11",("1","11"),code=code)
    fixed = dict(normal,cycle="C3",code=code)
    def scenario(id, state, stimulus, rows, tp="BUF_UT_001", **kwargs):
        return dict(id=id,status=state,stimulus=stimulus,tp=tp,config=d["config"],
                    steps=rows,contract="ORDER",**kwargs)
    stim = "复位 → A=0x11 → B=0x22 背压一拍 → 保持 B 并恢复 → 排空"
    d["scenarios"] = [
        scenario("STALL","mismatch",stim,[reset,accept,err,fail,drain],compare="STREAM"),
        scenario("STREAM","matched","A 后接 B，C2 不背压",[reset,accept,normal,done]),
        scenario("CANCEL","matched","接收 A 后 flush",[reset,accept,flush],"BUF_UT_002"),
        scenario("PATCH","hypothetical",stim,[reset,dict(accept,code=code),hold,fixed,drain]),
        scenario("PATCH_STREAM","hypothetical","A 后接 B，C2 不背压",
                 [reset,dict(accept,code=code),dict(normal,code=code),done]),
        scenario("PATCH_CANCEL","hypothetical","接收 A 后 flush",
                 [reset,dict(accept,code=code),flush],"BUF_UT_002"),
        scenario("RECOVER","planned","flush 与新事务同时到达，下一拍重新握手",[],
                 "BUF_UT_002",reason="示例保留续查任务")]
    d["branches"] = [dict(id="reset",condition="rst || flush",source="slot.sv:12",status="hit",scenario="CANCEL"),
        dict(id="write",condition="in_valid && !in_ready 时仍写",source="slot.sv:14",status="hit",scenario="STALL"),
        dict(id="recover",condition="flush 与输入竞争后恢复",source="slot.sv:12",status="open")]
    d["gaps"].append(dict(target="RECOVER",reason="未推演 flush 与新请求并发",next="翻转 CANCEL 的 C2.in_valid，C3 重新提交"))
    d["findings"] = [dict(id="BUF-001",grade="A",severity="高",title="背压时未接收的 B 覆盖了缓存中的 A",
        root="数据写使能只看 in_valid，未检查 in_ready。有效位在 C2 保持，数据却更新。",
        source="slot.sv:14",instance="bridge.u_q",contract="ORDER",scenario="STALL",related=[],
        first="C2",failure="C3",impact="顶层交付序列由 11、22 变成 22、22。丢失 A 并重复交付 B。",
        legal="从复位可达。B 自 C2 保持到 C3 握手，期间没有 flush。",
        minimal="仅需 A、B 两个不同值和一拍背压。C3 已可观察，C4 展示重复后果。",
        refutation="STREAM 仅去除阻塞，C2 正常交付 A。顶层直连，无取消、旁路或重排。",
        review="按接受队列复核，C3 沿前唯一在途项是 A。反查 out_data 的最后写点却是 C2 的 B。",
        fix=dict(rationale="沿用现有接收条件，保留同拍出入。不要改成仅在空闲时写，否则会丢失替换项。",
                 diff="--- a/slot.sv\n+++ b/slot.sv\n@@ -14 +14 @@\n-    "+lines[13].strip()+"\n+    "+code,
                 scenario="PATCH",checks=[
                     dict(target="背压恢复 · PATCH",result="C2 保留 11，C3 交付 11 并接收 22，C4 交付 22。"),
                     dict(target="满吞吐 · PATCH_STREAM",result="C2 同拍出入保留，未引入空拍。"),
                     dict(target="清空 · PATCH_CANCEL",result="有效位置零，数据无效。并发新请求仍待查。"),
                     dict(target="跨实例与配置",result="本示例只实例化一次，宽度固定 8 位。输出直连顶层，无其他消费者。")]))]
    d["contracts"].append(dict(id="QUIET",kind="assumption",source="spec.md:2 未规定引脚电平",
        rule="假设系统要求清空期间 in_ready 拉低。当前规范只禁止计入握手。"))
    d["points"].append(dict(id="BUF_UT_003",feature="清空时接口电平",category="模式配置",
        risk="条件性",target="flush 期间 in_ready",expected="若要求钳低则为 0",source="spec.md:2"))
    for sid,ready,flag in [("QUIET_FULL","0","traced"),("QUIET_EMPTY","1","mismatch")]:
        prefix = [reset,accept] if ready=="0" else [reset,row(1,13,"保持空闲","0 0 0 1 00 0 0 XX",("0","XX"))]
        pre = "0 1 0 0 00 0 1 11" if ready=="0" else "0 1 0 1 00 0 0 XX"
        step = row(2,10,"沿前观察 ready。flush 不参与组合译码",pre,
                   ("0","11" if ready=="0" else "XX"),"0",ready)
        d["scenarios"].append(dict(id=sid,config=d["config"],tp="BUF_UT_003",status=flag,
            stimulus=("满" if ready=="0" else "空")+"状态下插入 flush，out_ready=0",
            steps=prefix+[step],contract="QUIET",reason="需确认清空时的电平约束",
            compare="QUIET_FULL" if ready=="1" else ""))
    d["findings"].append(dict(id="ASK-001",grade="B",severity="待确认",title="清空时是否要求入口 ready 拉低",
        root="空缓存时 in_ready 由 !out_valid 拉高，未受 flush 约束。",
        source="slot.sv:10",instance="bridge.u_q",contract="QUIET",scenario="QUIET_EMPTY",related=[],
        first="C2",failure="C2",impact="仅当系统接口有静默要求时存在引脚电平差异。",
        legal="复位后保持空闲，再插入 flush。",minimal="空状态、flush=1、无输入事务即可。",
        refutation="若双方在 flush 屏蔽握手且对电平无要求，该行为合法。",
        assumption="集成方是否要求 flush 时 ready 必须为 0？请核对接口集成约束。",
        review="沿前回查组合译码，满状态对照为 0，空状态为 1。未据此断言丢包。"))
    d["fingerprint"] = stamp(d)
    return d


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        d = example()
        for source in d["files"]:
            shutil.copyfile(SAMPLES/source, root/source)
        result = render(root,d)
        shutil.copyfile(result["report"],REPO/"docs/rtl_precheck_demo.html")
        print(result)
