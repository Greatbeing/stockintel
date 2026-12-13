# stockintel — 完全免费的 A 股智能分析系统

[![CI](https://github.com/Greatbeing/stockintel/actions/workflows/ci.yml/badge.svg)](https://github.com/Greatbeing/stockintel/actions/workflows/ci.yml) ![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue) ![License: MIT](https://img.shields.io/badge/license-MIT-yellow) ![core: stdlib only](https://img.shields.io/badge/core-stdlib%20only-brightgreen)

每天一份 A 股日报，包括市场环境、持仓复盘、待执行、风险提示和待核对五部分。数字全部由确定性代码算出并自查，LLM 只写文字。全程零付费。

> 非投资建议。本系统只做复盘与提醒；LLM 的文字永远不作为交易信号；分数是历史分位，不是概率。

## 免费清单

| 环节 | 用什么 | 花费 |
|---|---|---|
| 行情与环境数据 | AkShare（可选 extra `[data]`） | 0 |
| LLM 点评 | NVIDIA Nemotron 3 Ultra 免费渠道（经 Magpie） | 0 |
| 核心代码 | Python 3.10+ 标准库 | 0 |

免费额度耗尽时脚本报错停止，绝不静默扣费，也绝不静默换模型。详见 [docs/FREE.md](docs/FREE.md)。

## 快速开始

```bash
git clone https://github.com/Greatbeing/stockintel.git && cd stockintel
pip install -e .            # 只装核心，零依赖
pip install -e .[data]      # 需要市场环境数据时再装

stockintel doctor                                        # 环境自检
stockintel build --config examples/config.yaml --html    # 用示例数据生成 MD 和 HTML 日报
stockintel market --date 20261211                        # 采集市场环境事实
stockintel review --verify data/verify_20261211.json --date 20261211
```

Windows 一键运行：`pwsh -NoProfile -File deploy/run_daily.ps1 -Date 20261211`；Linux 用 `deploy/run_daily.sh`。

旧的调用方式 `python report/build_report.py` 和 `python llm/review_lean.py` 仍然可用。

## 报告包含什么

0. **市场环境**：热度、宽度、估值、杠杆四个维度的 0–100 历史分位分，加上 ERP 和规则化状态标签。每个字段都带数据日期，和报告日期不一致的进「待核对」。
1. **今日概览**：持仓数、MA233 上方和下方的分布、单日涨跌分布。
2. **持仓复盘**：LLM 文字点评，原文全文引用。
3. **明日待执行**：pending 信号清单。
4. **风险提示**：止损待触发、贴近 MA233、单日大跌、深度浮亏。阈值可以在配置里改。
5. **待核对**：列出自动核对的通过项、口径差异、数据时点不一致和取数失败。

## 市场实验室（新增）

按研究框架组织的六个面板：市场状态与宽度 / 行业轮动 / 估值与股债性价比 / 利率与流动性 / 跨资产与商品 / 策略验证。
每个面板回答「现在什么状态、由哪几个因子决定、什么条件下会变」，并标注口径与局限。

```bash
python -m market.collect                      # 采集当日快照（约 20 秒）
python -m market.build_site data/market_*.json # 生成 8 个静态页面
python -m market.serve --port 8791            # 本地预览 → http://127.0.0.1:8791/
```

- 数据源：新浪（主）+ 东财（备），全部免费接口，零第三方 Python 依赖。
- 缺失就是缺失：没有历史样本不给分位，北向停止披露就留白，不用 0 或旧值顶替。
- 回测：成本内建、样本内外分段、随机基准、参数网格全列。
- 详见 [docs/MARKET.md](docs/MARKET.md)。

## 诚信边界

- LLM 不给买卖建议，不写目标价，不打分。
- 每个数字都有出处和数据日期；对不上的写进「待核对」，不猜。
- 打分只用历史分位或公开的阈值，口径见 [docs/METHODOLOGY.md](docs/METHODOLOGY.md)。
- 核心层零依赖；可选模块失败只降级，不会拖垮主流程。

## 在线版（GitHub Pages）

市场实验室站点：<https://greatbeing.github.io/stockintel/>（数据源为当日采集的公开行情快照，工作日收盘后自动刷新）。持仓日报的合成示例见站点内 `examples/report.html`。

## 文档

[架构](docs/ARCHITECTURE.md) · [口径手册](docs/METHODOLOGY.md) · [为什么免费](docs/FREE.md) · [故障排查](docs/TROUBLESHOOTING.md) · [贡献](CONTRIBUTING.md)

## 致谢

复盘结构的思路借鉴了 [ZhuLinsen/daily_stock_analysis](https://github.com/ZhuLinsen/daily_stock_analysis)；行情数据来自 [AkShare](https://github.com/akfamily/akshare)。

## License

MIT
