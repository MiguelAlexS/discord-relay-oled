#!/usr/bin/env bash
# Usage: sample_relay.sh <label> <samples> <interval_s>  → appends to relay_rss.csv
# Columns: utc, label, gateway, streams, VmRSS_kB, VmHWM_kB, cgroup_mem (docker stats)
out="$(dirname "$0")/relay_rss.csv"
[ -f "$out" ] || echo "utc,label,gateway,streams,vmrss_kb,vmhwm_kb,docker_mem" > "$out"
for ((i = 0; i < $2; i++)); do
  health=$(curl -s -m 5 http://192.168.1.50:8790/healthz)
  gw=$(sed -E 's/.*"gateway": "([A-Za-z]+)".*/\1/' <<<"$health")
  st=$(sed -E 's/.*"streams": ([0-9]+).*/\1/' <<<"$health")
  read -r rss hwm mem < <(ssh minipc 'cd ~/discord-relay-oled && echo $(docker compose exec -T relay awk "/VmRSS|VmHWM/{print \$2}" /proc/1/status) $(docker stats --no-stream --format "{{.MemUsage}}" discord-relay-oled-relay-1 | cut -d/ -f1 | tr -d " ")')
  echo "$(date -u +%FT%TZ),$1,$gw,$st,$rss,$hwm,$mem" | tee -a "$out"
  if ((i < $2 - 1)); then sleep "$3"; fi
done
