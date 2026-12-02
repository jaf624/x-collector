# tools/

## intel_pulse.sh —— 采集外部定时触发器

**为什么需要**：GitHub 自带 `schedule` 触发率实测极低。2026-12-02 复查 `intel.yml`（cron `*/30`）当天 run 记录：只有 09:15 一次是 `schedule` 触发，其余全是手动 dispatch；09:15 之后 4 小时零自动轮。交付中心 20:40 出稿因此常拿到几小时前的旧 brief。

**做法**：找一台常驻机器（阿里云 ECS 即可）挂 cron，每 30 分钟调一次 dispatch API；脚本会先查有没有轮次正在跑，有就跳过，避免叠加。

```bash
# 1) 放脚本
install -m 755 tools/intel_pulse.sh /usr/local/bin/intel_pulse.sh

# 2) crontab -e 加一行（GH_TOKEN 用 repo 权限 PAT）
0,30 * * * * GH_TOKEN=github_pat_xxx /usr/local/bin/intel_pulse.sh >> /var/log/intel_pulse.log 2>&1
```

验证：`tail -f /var/log/intel_pulse.log` 应每半小时出现「已触发 intel-watch」或「已有轮次在跑，跳过」。

**注意**：不要在同一分钟同时挂 intel 与 rss-watch 两个触发器，容易撞额度和 git 提交；优先保 intel。
