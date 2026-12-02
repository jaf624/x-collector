#!/usr/bin/env bash
# intel 采集外部定时触发器
# 背景：GitHub 自带 schedule 触发率极低（实测 intel 的 */30 一天只跑 1—2 次），
#       交付中心 20:40 出稿常拿到几小时前的旧料。用一台常驻机器 cron 兜底 dispatch。
# 用法：GH_TOKEN=github_pat_xxx ./tools/intel_pulse.sh
# crontab（每 30 分钟，避开整点拥堵）：
#   0,30 * * * * GH_TOKEN=xxx /path/to/intel_pulse.sh >> /var/log/intel_pulse.log 2>&1
set -u
REPO="${GH_REPO:-jaf624/x-collector}"
: "${GH_TOKEN:?需要 GH_TOKEN（repo 权限的 PAT）}"
API="https://api.github.com/repos/$REPO/actions/workflows"
LOG_TAG="[$(date -u +'%F %T UTC')]"

running=$(curl -s -H "Authorization: token $GH_TOKEN" \
  "$API/intel.yml/runs?status=in_progress&per_page=1" \
  | python3 -c "import json,sys;print(len(json.load(sys.stdin).get('workflow_runs') or []))" 2>/dev/null || echo 0)
if [ "${running:-0}" -gt 0 ]; then
  echo "$LOG_TAG 已有轮次在跑，跳过"; exit 0
fi

code=$(curl -s -o /tmp/intel_pulse_body -w "%{http_code}" -X POST \
  -H "Authorization: token $GH_TOKEN" -H "Accept: application/vnd.github+json" \
  "$API/intel.yml/dispatches" -d '{"ref":"main","inputs":{"rss_only":"false"}}')
if [ "$code" = "204" ]; then
  echo "$LOG_TAG 已触发 intel-watch"
else
  echo "$LOG_TAG 触发失败 HTTP=$code $(head -c 200 /tmp/intel_pulse_body)"
  sleep 5
  code2=$(curl -s -o /dev/null -w "%{http_code}" -X POST \
    -H "Authorization: token $GH_TOKEN" -H "Accept: application/vnd.github+json" \
    "$API/intel.yml/dispatches" -d '{"ref":"main","inputs":{"rss_only":"false"}}')
  echo "$LOG_TAG 重试 HTTP=$code2"
fi
