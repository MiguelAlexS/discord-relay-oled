#!/usr/bin/env bash
# M6 phone measurement. Usage: bash run_phone_test.sh <duration_s> <interval_s>
#   15 s dry run:  bash run_phone_test.sh 15 5
#   the real hour: bash run_phone_test.sh 3600 60
# Writes run-<utc>-<duration>s/: run.log, samples.csv, start/end snapshots, batterystats.txt, summary.txt
set -u
here=$(cd "$(dirname "$0")" && pwd)
SERIAL=${ADB_SERIAL:-192.168.1.237:41325}
RELAY=http://192.168.1.50:8790
A="adb -s $SERIAL"
dur=$1; step=$2
run="$here/run-$(date -u +%Y%m%dT%H%M%SZ)-${dur}s"; mkdir -p "$run"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$run/run.log"; }
fail() { log "ABORT: $*"; exit 1; }
relay_rss() { ssh minipc 'cd ~/discord-relay-oled && docker compose exec -T relay awk "/VmRSS/{print \$2}" /proc/1/status' | tr -d '\r'; }
page() { $A forward tcp:9222 localabstract:chrome_devtools_remote >/dev/null 2>&1
  node "$here/cdp.mjs" '({state: document.querySelector("#view").dataset.state, wakeLock: document.documentElement.dataset.wakeLock, fullscreen: !!document.fullscreenElement, visible: document.visibilityState})' 2>/dev/null; }
sample() {  # → battery_pct,charge_counter,plugged,wakefulness,brightness,chrome_pss_kb,chrome_procs,chrome_screen_wakelocks
  $A shell '
    b=$(dumpsys battery)
    lvl=$(echo "$b" | sed -n "s/^  level: //p"); cc=$(echo "$b" | sed -n "s/^  Charge counter: //p")
    pl=$(echo "$b" | grep -cE "(AC|USB|Wireless) powered: true")
    p=$(dumpsys power); scr=$(echo "$p" | sed -n "s/.*mWakefulness=//p" | head -1)
    wl=$(echo "$p" | grep -E "SCREEN_(BRIGHT|DIM)_WAKE_LOCK" | grep -c com.android.chrome)
    br=$(dumpsys display | sed -n "s/.*mCurrentScreenBrightnessSetting=//p" | head -1)
    pss=$(dumpsys meminfo | sed -n "/^Total PSS by process:/,/^\$/p" | grep -E "K: com\.android\.chrome" | sed -E "s/^ *([0-9,]+)K.*/\1/; s/,//g")
    tot=0; n=0; for k in $pss; do tot=$((tot+k)); n=$((n+1)); done
    echo "$lvl,$cc,$pl,$scr,$br,$tot,$n,$wl"' 2>/dev/null | tr -d '\r'; }
snapshot() {  # $1 = start|end
  $A shell dumpsys battery > "$run/$1-battery.txt" 2>&1
  $A shell dumpsys power > "$run/$1-power.txt" 2>&1
  $A shell dumpsys meminfo com.android.chrome > "$run/$1-meminfo-chrome.txt" 2>&1
  $A shell 'dumpsys meminfo | sed -n "/^Total PSS by process:/,/^\$/p"' > "$run/$1-meminfo-pss.txt" 2>&1
  page > "$run/$1-page.json"
  { curl -s -m 5 $RELAY/healthz; echo; ssh minipc 'cd ~/discord-relay-oled && docker compose exec -T relay grep -E "VmRSS|VmHWM" /proc/1/status'; } > "$run/$1-relay.txt" 2>&1
}

# --- preflight: abort rather than measure the wrong thing
adb connect "$SERIAL" >/dev/null 2>&1
$A get-state >/dev/null 2>&1 || fail "phone $SERIAL not connected over adb"
s=$(sample); log "preflight phone: $s"
[ "$(cut -d, -f3 <<<"$s")" = 0 ] || fail "phone is charging; unplug it"
[ "$(cut -d, -f8 <<<"$s")" -ge 1 ] || fail "no Chrome screen wake lock; is the relay page Watching and in front?"
h=$(curl -s -m 5 $RELAY/healthz); log "preflight relay: $h"
grep -q '"Live", "streams": 1' <<<"$h" || fail "relay not Live with exactly one stream"
log "preflight page: $(page)"

# --- fixed conditions: manual brightness at 50 % of the backlight range
[ "$($A shell settings get system screen_brightness_mode | tr -d '')" = 0 ] || fail "auto-brightness is on; turn it off"
$A shell cmd display set-brightness 0.5
sleep 2
log "brightness now $($A shell dumpsys display | tr -d '\r' | sed -n 's/.*mCurrentScreenBrightnessSetting=//p' | head -1)"

snapshot start
$A shell dumpsys batterystats --reset >> "$run/run.log" 2>&1
log "batterystats reset; sampling every ${step}s for ${dur}s"

echo "utc,elapsed_s,battery_pct,charge_counter,plugged,wakefulness,brightness,chrome_pss_kb,chrome_procs,chrome_screen_wakelocks,relay_gateway,relay_streams,relay_vmrss_kb" > "$run/samples.csv"
t_start=$(date +%s); k=0
while :; do
  t=$(date +%s); el=$((t - t_start))
  s=$(sample); [ -n "$s" ] || { adb connect "$SERIAL" >/dev/null 2>&1; s=$(sample); }
  [ -n "$s" ] || s=",,,,adb-lost,,,"
  h=$(curl -s -m 5 $RELAY/healthz)
  gw=$(sed -nE 's/.*"gateway": "([A-Za-z]+)".*/\1/p' <<<"$h"); st=$(sed -nE 's/.*"streams": ([0-9]+).*/\1/p' <<<"$h")
  echo "$(date -u +%FT%TZ),$el,$s,$gw,$st,$(relay_rss)" | tee -a "$run/samples.csv"
  [ "$el" -ge "$dur" ] && break
  k=$((k + 1)); wait_s=$((t_start + k * step - $(date +%s)))  # fixed grid: t_start + k*step
  if [ "$wait_s" -gt 0 ]; then sleep "$wait_s"; fi
done

snapshot end
$A shell dumpsys batterystats > "$run/batterystats.txt" 2>&1
grep -A40 -m1 "Estimated power use" "$run/batterystats.txt" > "$run/batterystats-power.txt"
grep -iE "u0a$(( $($A shell 'pm list packages -U com.android.chrome' | tr -d '\r' | grep -oE 'uid:[0-9]+' | head -1 | cut -d: -f2) - 10000 ))[: ]" "$run/batterystats-power.txt" > "$run/batterystats-chrome.txt"

# --- summary
awk -F, -v dur="$dur" 'NR == 2 { b0 = $3; c0 = $4; t0 = $2 }
  NR > 1 && $3 != "" { b1 = $3; c1 = $4; t1 = $2; n++
    pss[n] = $8; if (!pmin || $8 < pmin) pmin = $8; if ($8 > pmax) pmax = $8
    if (!rmin || $13 < rmin) rmin = $13; if ($13 > rmax) rmax = $13
    held += ($10 >= 1); awake += ($6 == "Awake"); plugged += ($5 != 0); live += ($11 == "Live" && $12 == 1) }
  END { h = (t1 - t0) / 3600
    printf "samples %d over %d s\n", n, t1 - t0
    printf "battery %s%% -> %s%%, charge counter %s -> %s (drop %d", b0, b1, c0, c1, c0 - c1
    if (h > 0) printf ", %.0f per hour", (c0 - c1) / h; printf ")\n"
    printf "chrome PSS kB: first %d, last %d, min %d, max %d\n", pss[1], pss[n], pmin, pmax
    printf "relay VmRSS kB: min %d, max %d\n", rmin, rmax
    printf "screen wake lock held in %d/%d samples, Awake %d/%d, plugged %d/%d, relay Live+1 %d/%d\n", held, n, awake, n, plugged, n, live, n }' \
  "$run/samples.csv" | tee "$run/summary.txt"
log "done: $run"
