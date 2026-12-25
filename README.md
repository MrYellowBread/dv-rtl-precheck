# dv-rtl-precheck

**UVM 仿真前的 RTL 功能预检查库。** 由宿主 LLM 读取 RTL、构造激励并逐层逐拍推演，在规定的观察窗口与独立判据比对。Python 只负责静态索引、证据一致性校验和离线报告，不执行 DUT、不运行仿真器，也不改动原始 RTL。

项目源码、脚本与参考资料均包含在本仓库中，可独立使用。

> **利用 AI 推理能力对业务流进行纯逻辑推理，目标是达成类似仅依靠 AI 推理实现逻辑 formal 的效果。**

## 它做什么

- **纯源码推演**：沿输入、状态、握手、分支、赋值和输出逐拍计算，记录沿前值、沿后值、实例层次和源码行号。
- **支持有 SPEC 或无 SPEC**：SPEC 可缺省。独立判据可以来自规格、协议、断言或不变量。仅有代码习惯或命名依据时，不报高可信缺陷。
- **广覆盖激励**：内置 26 类、156 个激励模板，覆盖边界、背压、竞争、异常恢复、配置交叉和反证场景。Agent 根据 RTL 生成具体激励值。
- **高可信优先**：A 级缺陷要求合法可达反例、独立预期、正常对照、首次错误赋值、对外影响和复算证据。B 级条件假设默认折叠，证据不足的 C 级和关闭项 D 级不进入缺陷列表。
- **修复影响检查**：对建议修改复推原始反例和相邻场景，区分“已定位”“建议修复”和“仍缺证据”。
- **离线交互报告**：查看缺陷证据、逐拍时间线、分支覆盖、激励、修复 diff 和版本对比，导出复核结果供下一轮续查。

[查看测试流程图](docs/rtl_precheck_flow.md) · [打开离线交互示例](docs/rtl_precheck_demo.html)

## 环境要求

- Python 3.11 或更新版本。运行分析不需要第三方 Python 包。
- 可选：`pyslang` 用于 `--enhanced` 内存语法解析和静态展开。不可用时保留基础索引并记录缺口。
- 可选：`pypdf` 用于读取 PDF 的文本摘录，只处理前 20 页。没有它时请提供 Markdown、文本或表格导出。
- 不依赖 UVM、仿真器或在线服务。报告生成后完全离线可用。

## 安装为 Agent Skill

把仓库克隆到宿主的 skill 目录，目录名使用 `dv-rtl-precheck`。把下面的 `<repository-url>` 换成你发布后的仓库地址。

```powershell
# Codex，用户级
git clone <repository-url> "$HOME\.codex\skills\dv-rtl-precheck"

# Codex 或其他支持 .agents 的宿主，项目级
git clone <repository-url> .agents\skills\dv-rtl-precheck

# Claude Code，项目级
git clone <repository-url> .claude\skills\dv-rtl-precheck
```

也可以在任意目录克隆后，由宿主直接阅读根目录的 [SKILL.md](SKILL.md)。不需要执行安装脚本。

## 使用方式

在 Agent 对话中直接提出：

> 用 dv-rtl-precheck 检查 `rtl.f` 中的顶层 `bridge`，按 `spec.md` 构造事务，重点看背压、flush 和同拍出入，生成离线报告。只报告高可信缺陷。

只给 RTL、不给 SPEC 也能开始。证据不足时 Agent 应保留待查项，而不是编造缺陷。大模块可以分批推进，每批保存证据断点。只要求分析时，不修改 RTL，也不生成 UVM 代码。

### 命令行辅助工具

Agent 和人工都可以调用离线工具。在待分析项目根目录执行，将 `<skill>` 换成本仓库路径。

```powershell
$skill = "C:\path\to\dv-rtl-precheck"
python "$skill\scripts\precheck.py" selftest
python "$skill\scripts\precheck.py" index --run r1 --top bridge --config WIDTH=8 rtl.f spec.md
```

`index` 只建立索引并生成待填写的分析文件，不会自动完成 RTL 推演。宿主 LLM 阅读源码后按 [证据契约](references/report_contract.md) 完成 `.rtl-precheck/evidence/rtl_precheck/r1/analysis.json`，再执行：

```powershell
python <skill>/scripts/precheck.py validate r1
python <skill>/scripts/precheck.py render r1
python <skill>/scripts/precheck.py status r1
```

生成的报告位于项目内 `.rtl-precheck/reports/r1_rtl_precheck.html`，同时写出测试点 CSV、场景、逐拍证据 JSONL、分支、修复、摘要、快照和待确认断点。审核人可以在报告中导出 `review.json`，再由 Agent 执行 `review` 导入裁决。设计变化后新建一轮 `index`，用 `compare` 找出需要重查的场景。

可选增强索引：

```powershell
python <skill>/scripts/precheck.py index --run r2 --top fifo --enhanced --param DEPTH=5 fifo.sv
```

只有 `mode` 显示 `pyslang elaborated` 时，才采用解析器展开出的实例、参数和端口位宽。遇到未展开宏、缺失子模块或展开失败时，以索引中的 `gaps` 为准。

## 证据等级

| 等级 | 含义 | 报告行为 |
|---|---|---|
| A | 独立判据、可达反例、正常对照、根因位置和复算完整 | 首页展示；可附修复影响与建议 diff |
| B | 行为差异有依据，但依赖一条尚未确认的业务假设 | 默认折叠，只问能改变结论的具体问题 |
| C | 证据仍不足，需要补查 | 内部续查，不作为缺陷发布 |
| D | 反例或假设被排除 | 关闭，不作为缺陷发布 |

修复推演使用 `hypothetical` 场景，不修改项目中的 RTL，也不计为已验证设计。报告始终代表 AI 源码推演，不代替编译、仿真或形式签核。

## 仓库结构

```text
SKILL.md                 Agent 入口、工作流程、完成判据
references/              规格判据、事务规划、SV 推演、反证、修复、报告契约
assets/                  HTML/CSS/JS 报告模板和 156 个激励模板
scripts/                 precheck 命令、RTL 索引、证据校验、报告渲染、测试入口
examples/buffer/         一个包含背压覆盖缺陷的最小示例
docs/                    示例报告与 Mermaid 测试流程图
tests/                   端到端测试、浏览器测试、合成盲测与首次提交
tdd/                     5 个行为用例及回放器
LICENSE                  MIT
```

## 自检与测试

在仓库根目录执行，核心测试不需要第三方包：

```powershell
python -B scripts/precheck.py selftest
python -B scripts/run_tests.py
python -B tdd/run.py
python -B tests/rtl_precheck_bench/rescore.py
```

重新生成示例报告：

```powershell
python -B tests/precheck_demo/demo.py
python -B tests/precheck_browser.py docs/rtl_precheck_demo.html --log .tmp/browser.log
```

浏览器检查需要本机有 Chrome、Edge 或 Chromium。首次合成盲测中，两名最高推理档 Sol 复核者对 20 个预埋缺陷全部定位并给出通过复算的反例，对 20 个符合规格样本和 4 个证据不足样本未报误报，并分别找出候选修复在原模式和另一模式的问题。该题集是固定模板、单轮且已经公开，不能作为真实 IP 检出率或零误报保证。详见 [评测记录与限制](tests/rtl_precheck_bench/results/evaluation.md)。

## 已知边界

- 基础索引是文本级结构提取，不等同于完整 SystemVerilog elaboration。参数、宏、生成块、数组实例、跨时钟域、黑盒和厂商原语可能需要人工结合配置核实。
- LLM 推演仍可能漏判或误判。证据校验能发现引用、字段、窗口和一致性问题，不能证明语义推理一定正确。
- 本工具定位为仿真前的源码走查。已有仿真失败需要波形分析时，应使用专门的波形调试流程。
- 报告包含源码片段和项目分析结果，请按项目数据管理要求保存。不要将真实客户 RTL、机密规格或私有报告提交到公共仓库。

## 许可证

[MIT](LICENSE)
