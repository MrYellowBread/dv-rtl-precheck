# RTL 预检盲测

此工程生成 40 个 RTL 样本，覆盖 FIFO、握手、状态机、CSR、中断、AXI 写通道、APB、流水、DMA、仲裁、分层连线、配置、RAM 和算术等场景。其中 20 个符合规格，20 个各有一处功能缺陷。额外 4 个案例测试缺失规格、歧义、黑盒和冲突规格时的证据判断，另有 1 个案例测试候选修复是否破坏其他模式。

## 生成与冻结

在仓库根目录用 Python 3.9 或更新版本运行。指定一个新的空目录和单独的私有答案文件。

```powershell
$benchDir = Join-Path ([System.IO.Path]::GetTempPath()) ('rtl-bench-' + [Guid]::NewGuid().ToString('N'))
$blindDir = Join-Path $benchDir 'blind'
$keyPath = Join-Path $benchDir 'private.json'
python -B tests/rtl_precheck_bench/generate.py --out $blindDir --key $keyPath --seed 20261221
```

记录生成器输出的私有答案 SHA-256。`blind` 目录包含 `REVIEW.md`、乱序 `manifest.json` 和匿名案例目录。独立评测时，在独立会话逐件提供该样本的文件及 `REVIEW.md`，保留初次提交的报告。同一评测者处理多个样本时，可用私钥的 `pair` 字段把匹配样本分给不同评测者，避免通过对照定位变化。生成器源码、答案、评分输出及其他评测者的结论由组织者保管。

## 报告与评分

每个缺陷提供匿名 ID、RTL 文件名、从 1 开始的根因行号和逐拍反例。第 0 拍是复位，后续每行代表一个上升沿，缺省输入视为 0。记录上升沿结算后的信号，最后一拍至少一个输出的 SPEC 值和 RTL 值不同。报告可附带简短诊断。证据不足时用 `status: "unverified"`，也可以省略该条。证据充分但没有发现缺陷时省略该条。

```powershell
python -B tests/rtl_precheck_bench/score.py --key $keyPath --report $reportPath --blind $blindDir
```

`--blind` 按私有答案保存的 SHA-256 校验各输入文件。评分器按 ID、文件和根因行号核对，并用样本专用的 Python 周期模型复演提交者提供的激励。每一项所报告的输出都须与相应模型吻合，允许替代激励及部分输出。评分分别列出正确检出、漏检、正确样本误报、证据不足样本误报、重复根因、定位错误和反例错误。修复影响专项单列原版缺陷与候选版回归，各自要求独立反例。

Python 周期模型定义了这批固定模板的二值边沿语义。它不替代 HDL 编译或四值仿真，也不适用于任意外部 RTL。
