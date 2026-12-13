# 架构（v2）

## 分层

```
src/stockintel/
├── core/       纯标准库：errors / metrics（唯一口径）/ schema（数据契约）/ config / audit（核对引擎）/ crosscheck（review 数字自查）/ logging
├── data/       可选，需要 akshare：source（缓存+重试）/ market（市场环境事实）/ history（快照历史累积）
├── analysis/   纯函数：market_state（四维分位分 + 规则化状态标签）
├── llm/        review：只写文字，数字由 core.metrics 预先算好
├── report/     context（只算）→ sections / market_section（只渲染）→ markdown / html
└── cli.py      stockintel build | review | market | position | watch | doctor
```

依赖方向是单向的：`data` → `analysis` → `report`，各层都依赖 `core`。`core`、`analysis`、`report`、`llm` 不允许 import akshare，CI 会检查。

## 数据流

```
你的筛股流程 → verify JSON + buy_signals CSV        （持仓事实源，出错即停）
stockintel market → market_YYYYMMDD.json           （环境事实源，逐字段 data_date，失败降级）
stockintel review → review Markdown                （LLM 只写文字）
stockintel build [--html] → report .md / .html     （纯组装 + 自查 + 待核对）
```

## 报告结构

0. 市场环境（仅在配置了 `inputs.market` 时生成）
1. 今日概览
2. 持仓复盘
3. 明日待执行
4. 风险提示
4之二. 持仓排雷与行业位置（仅在配置了 `inputs.position` 时生成）
5. 明日观察（仅在配置了 `inputs.watch` 时生成）
6. 待核对：包括通过项、口径差异、数据时点不一致、取数失败

## 扩展方式

新增一节报告：在 `report/` 写一个 `attach_xxx(ctx)`，负责计算并登记核对项，再写一个 `xxx(ctx)` 负责渲染，然后加进 `DEFAULT_SECTIONS`。新节不能改动已有节的输出，golden 测试会守护这一点。

## 输入格式

verify JSON、review Markdown、buy_signals CSV 的格式与 v1 相同。必填字段见 `core/schema.py` 的 `VERIFY_REQUIRED`。v2 额外校验类型：code 必须是 6 位，价格必须大于 0，布尔字段必须是布尔值。

口径定义见 [METHODOLOGY.md](METHODOLOGY.md)。

## 信号规则说明

- Buy3、sell1、8% 止损等规则来自作者自有系统，不在本仓库实现。
- 233 趋势 overlay 在 ETF 上回测有效，个股默认关闭。
