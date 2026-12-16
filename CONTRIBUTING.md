# 贡献指南

欢迎改进 stockintel。先读懂它的定位：**完全免费、零第三方依赖、诚信优先的 A 股日报组装器**。贡献请强化这些特质，而不是稀释它们。

## 不可动摇的边界

这些是项目立场，不是待优化的缺点。请不要提交违背它们的改动：

- **LLM 只写文字点评，永远不做交易信号。** 不给买/卖/持有/加仓/减仓建议，不写目标价，不打分，不输出「买入/观望/卖出」决策。这是本仓库与多数「AI 荐股」项目的根本区别。
- **每个数字都有出处。** 持仓数字的唯一事实源是 verify JSON；市场环境数字来自 `stockintel market` 产出的 facts JSON，逐字段带 `data_date`。和报告日期不一致的，一律写进「待核对」。
- **打分只用历史分位或公开的规则阈值，不输出「概率」。** 口径见 [docs/METHODOLOGY.md](docs/METHODOLOGY.md)。
- **市场实验室的文案只描述状态与阈值，不给交易、仓位、配置建议。** 面板标题与因子框架和 `market/config.py`、`docs/MARKET.md` 保持一致。
- **对不上就写「待核对」，不猜测、不绕过、不改写原文。**
- **免费额度耗尽即报错停止。** 不静默扣费，不静默换模型。
- **核心层零第三方依赖。** `core/`、`analysis/`、`report/`、`llm/` 只用 Python 3.10+ 标准库。akshare 只能出现在 `src/stockintel/data/`（extra `[data]`），必须惰性 import，缺失时明确报错。
- **可选模块失败只降级，不拖垮主流程。** 持仓主流程仍然是出错即停。

如果你想要「LLM 给买卖建议 / 打分 / 实时行情 / 新闻推送」，那是另一类系统（例如致谢里的 daily_stock_analysis），不是本仓库的方向。

## 开发循环

```bash
# 跑全部测试（零依赖）
python -m unittest discover -s tests -v

# 代码检查
pip install -e .[dev]       # 或 pip install ruff
ruff check src tests market contrib report llm

# 跑开箱示例（写到临时目录，不碰仓库 data/）
stockintel demo --dir stockintel-demo

# 跑示例（输出到 gitignored 的 examples/.build/，不覆盖静态样本）
pip install -e .            # 或设置 PYTHONPATH=src
python -m stockintel build --config examples/config.yaml --html
```

- 改了组装器的口径或结构：`tests/test_example_golden.py` 会失败。这是有意的回归守护——请同步更新 `examples/report_example.md`，并在 PR 里说明口径变化。
- 改了 review 自查正则：补一条能抓住该写法的测试（参考 `tests/test_build_report.py` 的 `ReviewFactsTest`）。
- 改了市场实验室文案或数据源：同步更新 `docs/MARKET.md` 和相关测试；测试会检查八个面板标题、因子框架与禁用措辞。
- 改了 `examples/` 中 demo 用到的示例文件：同步更新 `src/stockintel/demo_data/`（测试会检查两份副本一致）。
- 新增配置项：照 `config.example.yaml` 补注释，缺省值保持向后兼容。

## 提交

- 一个 PR 做一件事；提交信息说清「为什么」。
- 不提交真实行情、持仓、密钥。`data/`、`config.yaml`、`.env` 已在 `.gitignore`。
- 文档与代码同步：改了行为就改 `docs/ARCHITECTURE.md` / README，别让文档说谎。

## 报告问题

请附：运行命令、`logs/build.log` 相关行、输入数据的**脱敏**片段（可改用 examples 里的 synthetic 数据复现）。见 [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md)。
