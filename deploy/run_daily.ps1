# stockintel 每日运行（Windows / pwsh）：市场环境 -> 持仓排雷 -> 明日观察 -> LLM 复盘 -> 组装 MD+HTML。
# 用法：pwsh -NoProfile -File deploy/run_daily.ps1 [-Date 20261211] [-SkipReview]
# 退出码：0 成功；1 复盘或组装失败；2 当日 verify 缺失。
param(
  [string]$Date = (Get-Date -Format 'yyyyMMdd'),
  [string]$ResultsDir = "$PSScriptRoot/../data",
  [string]$Model = 'magpie/nvidia/nvidia/nemotron-3-ultra-550b-a55b',
  [switch]$SkipReview
)
$ErrorActionPreference = 'Stop'
$Root = Resolve-Path "$PSScriptRoot/.."
Set-Location $Root
$env:PYTHONPATH = "$Root/src"
$env:PYTHONIOENCODING = 'utf-8'
$Verify = "$ResultsDir/verify_$Date.json"
if (-not (Test-Path $Verify)) { Write-Host "verify 缺失：$Verify（休市或选股未产出）"; exit 2 }

# 事实文件输出到 data/facts/，避免与市场实验室的 data/market_YYYYMMDD.json 快照同名互相覆盖
$FactsDir = "$ResultsDir/facts"
New-Item -ItemType Directory -Force $FactsDir | Out-Null

# 1. 市场环境（可选，失败只降级）
python -m stockintel market --date $Date --out "$FactsDir/market_$Date.json"
if ($LASTEXITCODE -ne 0) { Write-Host 'WARN 市场环境采集失败，第零节将写「数据不足」' }

# 1b. 持仓排雷与行业位置（可选，失败只降级）
$codes = (Get-Content $Verify -Raw -Encoding UTF8 | ConvertFrom-Json | Where-Object { $_.holding_now } | ForEach-Object { $_.code }) -join ','
if ($codes) {
  python -m stockintel position --date $Date --codes $codes --out "$FactsDir/position_$Date.json"
  if ($LASTEXITCODE -ne 0) { Write-Host 'WARN 排雷采集失败，该节将写「数据不足」' }
}

# 1c. 明日观察（可选，失败只降级）
python -m stockintel watch --date $Date --out "$FactsDir/watch_$Date.json"
if ($LASTEXITCODE -ne 0) { Write-Host 'WARN 指数采集失败，明日观察将写「数据不足」' }

# 2. LLM 复盘（免费模型；额度耗尽即停，不静默换模型）
if (-not $SkipReview) {
  python -m stockintel review --verify $Verify --date $Date --model $Model --out "$ResultsDir/review_$Date.md"
  if ($LASTEXITCODE -ne 0) { Write-Host 'ERROR review 失败，不写报告'; exit 1 }
}

# 3. 组装（配置每日生成）
$cfg = @"
project: stockintel
version: v2
date: "$Date"
quant_root: $ResultsDir
inputs:
  verify: verify_$Date.json
  review: review_$Date.md
  buy_signals: buy_signals_$Date.csv
  market: facts/market_$Date.json
  position: facts/position_$Date.json
  watch: facts/watch_$Date.json
output:
  report: report_$Date.md
  log: logs/build.log
model:
  name: $Model
"@
$cfg | Out-File -Encoding utf8 "$Root/config.yaml"
python -m stockintel build --config "$Root/config.yaml" --html
if ($LASTEXITCODE -ne 0) { exit 1 }
Write-Host "OK report=$ResultsDir/report_$Date.md (+ .html)"
