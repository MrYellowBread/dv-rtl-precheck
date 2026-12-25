# 操作手册与数据契约

在项目根执行。用安装后的绝对路径替换 PC。示例中 PC 代表 `python <skill>/scripts/precheck.py`。可在子命令之前指定 `--root <项目根>`。运行名使用字母、数字、下划线、连字符，建议日期加模块名。

```text
PC selftest
PC catalog
PC catalog basic
PC index --run r1 --top bridge --config WIDTH=8 rtl.f spec.md
PC index --run r2 --top fifo --enhanced --param DEPTH=5 fifo.sv
PC bits 8 0xff
PC status r1
PC validate r1
PC render r1
PC review r1 review.json
PC compare r1 r2
```

## 工作文件

增强模式下用可重复的 --param NAME=VALUE 指定顶层参数。只有 mode 为 pyslang elaborated 才获得展开后的实例、参数和端口位宽。语法诊断和展开诊断分别保存在 syntax_diagnostics、elaboration_diagnostics。遇到预处理指令或展开错误时退回文本索引，不得把 --config 标签视作实际展开结果。

index 接受工程内的 RTL 文件、目录、filelist 以及显式列出的规格和矩阵文件。目录只查设计文件。唯一顶层自动识别，存在多个候选时传 --top。--config 是版本标签，必须包含实际参数与宏值。--enhanced 尝试本机 pyslang 内存解析。基础索引不做完整 elaboration，人工确认连线与条件。宏、参数、生成块、黑盒不明时记录受影响范围。文档摘录只用于导航，PDF 需要可选 pypdf，仅前 20 页；每份文档最多显示 24000 字符。回到原文确认表格、图和公式，缺失信息不得作为判据。

编辑 `.rtl-precheck/evidence/rtl_precheck/<run>/analysis.json`。index.json 保存原始清单，禁止更改 files、run 和已存快照。不要重复调用 index 覆盖同名运行。支持 UTF-8。所有 ID、值、位置与描述用字符串，位置统一为项目相对路径和从 1 开始的行号，中间用冒号分隔。填写以下数组，空数组允许的前提是确实没有相应条目。

| 数组 | 必需内容 |
|---|---|
| instances | path、module、source、ports。每个实例一个完整层次名 |
| links | from、to 引用实例 path，label 写端口映射 |
| contracts | id、rule、source、kind。kind 为 spec、protocol、assertion、reference、invariant 或 assumption。写出适用条件和可定位的文档或契约来源 |
| points | id、feature、category、risk、target、expected、source。复用已有 ID 或使用新的项目内稳定 ID |
| scenarios | id、tp、config、stimulus、status、steps；可比对时填 contract。compare 指向正常对照 ID。记录模板 ID、实际绑定和完整前缀。每个 point 至少一个场景 |
| branches | id、source、condition、status。拆分真实可达的条件取值和实例，不能只统计语句。hit 必须有 scenario 且步骤 hits 包含此 ID；未走为 open 或 blocked |
| gaps | target、reason、next。只写具体阻塞因素与可执行的续查动作 |
| findings | 仅限 A 和 B，按下文填写 |

planned、blocked、traced 要填 reason，分别为待推演、受阻、已推演无独立结论。未开始时 steps 用空数组。matched、mismatch 为有比较记录的一致或分歧。hypothetical 单列假设修复轨迹，禁止计入已验证设计。每个 steps 元素为一条事件，cycle 唯一，多域和多层同拍可使用 C2@src.1 等有序标签。pre 写沿前状态和本拍环境输入，post 写沿后状态。涉及多层时补齐层次信号。code 为 source 对应行原文片段，假设修复才允许使用修改后代码。仅在有效观察点同时提供 expected、observed，二者用相同位宽、进制、字段顺序和采样相位归一化，脚本按字符串相等校验。无效周期不要填这两个字段。

```json
{"cycle":"C2","instance":"bridge.u_q","source":"slot.sv:14","code":"if (in_valid) out_data <= in_data;","pre":{"in_valid":"1","in_ready":"0","in_data":"22","out_data":"11"},"post":{"out_data":"22"},"branch":"满且阻塞，写使能仍成立","hits":["write_blocked"]}
```

## 缺陷与复核

每项填 id、grade、severity、title、root、source、instance、contract、scenario、related（同根因其他场景 ID 数组）、first（首次错误更新的 cycle）、failure（首次可观测偏差的 cycle）、legal（合法可达前缀）、minimal（可复现的缩减条件）、impact、refutation（排除替代解释的证据）、review（复算方式和结论）。scenario 必须指向 mismatch，first 的位置和实例必须与根因相符。没有独立契约时仅允许 B，kind 用 assumption，写出唯一未决 assumption 和成立、相反两种解释。B 的对照可用 traced。

A 的 compare 必须指向同一契约的 matched 正常例。fix 包含 rationale 与非空 checks，每项为 target 和 result。列明其他实例、配置、模式、时间和受影响消费者，填写具体复推场景 ID。能给出建议时附 diff、scenario（同输入同判据的 hypothetical 场景），否则填 blocked 解释哪一项仍缺证。validate 只验证引用和证据一致性，不能替代独立复算。

正常对照应来自同一测试点。若跨测试点复用对照，在原场景的 control_basis 中解释为何仍可隔离触发条件。修复复推须保留相同的有序事件标签、激励和所有检查窗口的预期值，包括首次分歧之后的检查。首页的已比对场景排除基于 assumption 的结果和所有假设修复。

## 交付与续查

render 写出同一 run 的 plan/rtl_precheck 下设计、契约、CSV 和场景，evidence/rtl_precheck 下逐拍、分支、根因和修复 JSONL、版本、断点及快照，reports 下自含 HTML 和摘要。源文档不会整份嵌入页面，但报告包含源码片段和项目数据，应在项目内保管。每批更新工作文件后重新 render，status 查看 pending、branches、changed 和 reviews。只复用来源未变化且相关依赖等价的既有证据。

离线页面导出的 review.json 由 PC review 校验 run、fingerprint、裁决和场景并存入 reviews，不执行备注内容。人工裁决仅作复核输入。按选中场景和补充契约重新调查。设计变化时新建 r2，保留旧版，按实例、契约和文件变化选择重推范围，无法证明独立的路径全部重查。保留相同测试点与场景 ID。重算后轨迹恰好相同时补 rechecked 说明。compare 比较已经完成的两版推演，不执行推演。
