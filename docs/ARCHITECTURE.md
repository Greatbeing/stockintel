# 架构（v2）

## 分层

```
src/stockintel/
├── core/       纯标准库：errors / metrics（唯一口径）/ schema（数据契约）/ config / audit（核对引擎）/ crosscheck（review 数字自查）/ logging / paths（运行根目录判定）
├── data/       可选，需要 akshare：source（缓存+重试）/ market（市场环境事实）/ position（排雷与行业）/ watch（指数日线）/ history（快照历史累积）
├── analysis/   纯函数：market_state（四维分位分 + 规则化状态标签）/ watch（均线点位）
├── llm/        review：只写文字，数字由 core.metrics 预先算好
├── report/     context（只算）→ sections / market_section / position_section / watch_section（只渲染）→ markdown / html
├── demo.py     开箱示例：把内置合成示例复制到目录并生成配置
├── demo_data/  随包分发的合成示例（与 examples/ 同名文件保持一致）
├── cli.py      stockintel --version | build | review | market | position | watch | doctor | demo
└── __main__.py python -m stockintel 入口
```

依赖方向是单向的：`data` → `analysis` → `report`，各层都依赖 `core`。`core`、`analysis`、`report`、`llm` 不允许 import akshare，CI 会检查。

## 运行根目录

`core.paths.workspace_root()` 决定默认日志、输出与缓存目录：从源码 checkout（含 editable 安装）运行时使用仓库根；wheel 安装后在任意目录运行时使用当前工作目录。`cli.py`、`data/source.py`、`data/history.py` 都通过它取路径，不会把文件写进 `site-packages` 或虚拟环境内部。`python -m market.*` 的市场实验室快照仍写在仓库 `data/` 下，与 `stockintel market` 的 facts 文件（默认 `data/facts/`）分开。

## 数据流

```
你的筛股流程 → verify JSON + buy_signals CSV        （持仓事实源，出错即停）
stockintel market → data/facts/market_YYYYMMDD.json （环境事实源，逐字段 data_date，失败降级；部署脚本可用 --out 改路径）
stockintel position → data/facts/position_YYYYMMDD.json （排雷与行业位置，失败降级）
stockintel watch → data/facts/watch_YYYYMMDD.json   （指数均线，失败降级）
stockintel review → review Markdown                （LLM 只写文字）
stockintel build [--html] → report .md / .html     （纯组装 + 自查 + 待核对）
stockintel demo [--dir DIR] [--force] → 示例目录 + .build/report.md / .html
```

## 市场实验室（market/，与 stockintel 包独立）

```
market/collect.py   采集编排：全A/指数/行业/涨跌停/两融/国债/ETF → data/market_YYYYMMDD.json
market/history.py   data/market_history.jsonl 读写、按日期去重、PE/PB/ERP 历史分位与近 60 样本轨迹
market/backfill.py  旧快照回填进历史样本（默认预览，--apply 才写入）
market/build_site.py 8 面板站点 + 首页开放数据（data/ 快照/历史 JSONL+CSV、sha256 数据说明、schema、feed.xml RSS、sitemap）
.github/workflows/pages.yml  工作日定时采集；从 market-history 分支恢复样本 → 采集 → 构建 → 变化时提交推送
```

- 市场实验室快照与历史样本写在 `data/`；`stockintel` 包的 facts 文件写在 `data/facts/`，互不覆盖。
- 估值分位与状态分中的估值因子只在历史样本 ≥240 个交易日时启用；不足时显式 `available=false`，权重按其余可用因子归一化。
- 线上历史持久化在独立分支 `market-history`（不碰 `main`），推送失败只告警、不阻断 Pages 部署。

## 报告结构

0. 市场环境（仅在配置了 `inputs.market` 时生成）
1. 今日概览
2. 持仓复盘
3. 明日待执行
4. 风险提示
4之二. 持仓排雷与行业位置（仅在配置了 `inputs.position` 时生成）
5. 明日观察（仅在配置了 `inputs.watch` 时生成）
6. 待核对：包括通过项、口径差异、数据时点不一致、取数失败等

## 扩展方式

新增一节报告：在 `report/` 写一个 `attach_xxx(ctx)`，负责计算并登记核对项，再写一个 `xxx(ctx)` 负责渲染，然后加进 `DEFAULT_SECTIONS`。新节不能改动已有节的输出，golden 测试会守护这一点。

## 输入格式

verify JSON、review Markdown、buy_signals CSV 的格式与 v1 相同。必填字段见 `core/schema.py` 的 `VERIFY_REQUIRED`。v2 额外校验类型：code 必须是 6 位，价格必须大于 0，布尔字段必须是布尔值。

口径定义见 [METHODOLOGY.md](METHODOLOGY.md)。

## 信号规则说明

- Buy3、sell1、8% 止损等规则来自作者自有系统，不在本仓库实现。
- 233 趋势 overlay 在 ETF 上回测有效，个股默认关闭。
