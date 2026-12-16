#!/bin/bash
# stockintel 每日运行（Linux / macOS）：市场环境 → 排雷与行业位置 → 明日观察 → LLM 复盘 → 组装 MD+HTML。
#
# 这是作者在免费云机（InstaBox）上的部署示例；路径可用环境变量覆盖：
#   QUANT_DIR      量化工作区根目录（默认 /data/workspace/quant）
#   RESULTS_DIR    每日结果目录（默认 $QUANT_DIR/results/daily；也是生成配置的 quant_root）
#   STOCKINTEL_DIR stockintel 目录（默认 $QUANT_DIR/stockintel）
#   PYTHON         Python 解释器（默认 python3）
#   MODEL          复盘模型（默认 magpie/nvidia/nvidia/nemotron-3-ultra-550b-a55b，NVIDIA NIM 经 Magpie）
#
# 用法：bash deploy/run_daily.sh [YYYYMMDD] [--skip-review]（默认当天，Asia/Shanghai）
# 退出码：0 成功；1 复盘或组装失败（不写报告）；2 当日 verify 缺失（休市或选股任务未产出）。
set -euo pipefail

QUANT_DIR="${QUANT_DIR:-/data/workspace/quant}"
RESULTS_DIR="${RESULTS_DIR:-$QUANT_DIR/results/daily}"
STOCKINTEL_DIR="${STOCKINTEL_DIR:-$QUANT_DIR/stockintel}"
PYTHON="${PYTHON:-python3}"
MODEL="${MODEL:-magpie/nvidia/nvidia/nemotron-3-ultra-550b-a55b}"
DATE="${1:-$(TZ=Asia/Shanghai date +%Y%m%d)}"
SKIP_REVIEW=0
if [ "${2:-}" = "--skip-review" ]; then SKIP_REVIEW=1; fi

cd "$STOCKINTEL_DIR" || exit 1
export PYTHONPATH="$STOCKINTEL_DIR/src${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONIOENCODING=utf-8

VERIFY="$RESULTS_DIR/verify_${DATE}.json"
REVIEW="$RESULTS_DIR/review_${DATE}.md"
FACTS_DIR="$RESULTS_DIR/facts"
MARKET="$FACTS_DIR/market_${DATE}.json"
POSITION="$FACTS_DIR/position_${DATE}.json"
WATCH="$FACTS_DIR/watch_${DATE}.json"
LOG="logs/run_${DATE}.log"
mkdir -p logs "$RESULTS_DIR" "$FACTS_DIR"
exec > >(tee -a "$LOG") 2>&1

echo "stockintel daily start date=$DATE model=$MODEL"
# 1. 等当日 verify（选股任务 16:39 跑，约 17:50 完成；最长等 30 分钟）
for i in $(seq 1 30); do
  if [ -f "$VERIFY" ]; then break; fi
  if [ "$i" -eq 30 ]; then
    echo "ERROR verify 缺失：$VERIFY（休市或选股任务未产出），跳过"
    echo "stockintel daily end: SKIP"
    exit 2
  fi
  sleep 60
done
echo "verify OK：$VERIFY"

# 2. 市场环境（可选，失败只降级，第零节写「数据不足」）
if ! "$PYTHON" -m stockintel market --date "$DATE" --out "$MARKET"; then
  echo "WARN 市场环境采集失败，第零节将写「数据不足」"
fi

# 3. 持仓排雷与行业位置（可选，只取 holding_now 的代码）
CODES="$("$PYTHON" -c 'import json,sys; rows=json.load(open(sys.argv[1],encoding="utf-8")); print(",".join(str(r.get("code")) for r in rows if r.get("holding_now")))' "$VERIFY")"
if [ -n "$CODES" ]; then
  if ! "$PYTHON" -m stockintel position --date "$DATE" --codes "$CODES" --out "$POSITION"; then
    echo "WARN 排雷采集失败，该节将写「数据不足」"
  fi
fi

# 4. 明日观察（可选，失败只降级）
if ! "$PYTHON" -m stockintel watch --date "$DATE" --out "$WATCH"; then
  echo "WARN 指数采集失败，明日观察将写「数据不足」"
fi

# 5. LLM 复盘（免费模型；额度耗尽即停，不静默换模型）
if [ "$SKIP_REVIEW" -ne 1 ]; then
  if ! "$PYTHON" -m stockintel review --verify "$VERIFY" --date "$DATE" --model "$MODEL" --out "$REVIEW"; then
    echo "ERROR review 失败，不写报告"
    echo "stockintel daily end: FAILED"
    exit 1
  fi
  echo "review OK：$REVIEW"
fi

# 6. 生成当日配置并组装（输入路径相对 quant_root=$RESULTS_DIR）
cat > config.yaml << EOF
# stockintel 配置（run_daily.sh 每日生成，勿手改）
project: stockintel
version: v2
date: "$DATE"
quant_root: "$RESULTS_DIR"

inputs:
  verify: verify_${DATE}.json
  review: review_${DATE}.md
  buy_signals: buy_signals_${DATE}.csv
  market: facts/market_${DATE}.json
  position: facts/position_${DATE}.json
  watch: facts/watch_${DATE}.json

output:
  report: report_${DATE}.md
  log: logs/build.log

model:
  name: $MODEL
EOF

echo "build start"
if ! "$PYTHON" -m stockintel build --config config.yaml --html; then
  echo "ERROR build 失败，不写报告"
  echo "stockintel daily end: FAILED"
  exit 1
fi
echo "stockintel daily end: OK report=$RESULTS_DIR/report_${DATE}.md (+ .html)"
