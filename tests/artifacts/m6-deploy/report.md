# M6 deploy: relay RSS, image, phone battery and memory

- Run: `run-20261203T213354Z-3600s/`, 2026-12-03 21:34:09–22:34:09 UTC, 61 samples every 60 s
  (`bash run_phone_test.sh 3600 60`)
- Relay: `ghcr.io/miguelalexs/discord-relay-oled:latest` (v0.1.0, b818f0d) on minipc, container
  started 21:32:33 UTC; `compose.yaml` limits `mem_limit: 160m`, `cpus: 0.5`
- Phone: Redmi Note 11, 2400×1080 landscape, Chrome + installed WebAPK, page `Watching`, unplugged,
  manual brightness 0.5
- Idle reference: `relay_rss.csv` (`sample_relay.sh`), an earlier container, 20:37–20:44 UTC
- `/proc` figures are KiB. MiB = KiB/1024, MB = KiB×1.024/1000.

## Results

| Check | Target | Measured | |
|---|---|---|---|
| Relay RSS idle (`Idle`, 0 streams) | < 50 MB | 55420 kB = 54.1 MiB = 56.7 MB | ❌ |
| Relay RSS live, sampled (`Live`, 1 stream) | < 80 MB | 55888–76460 kB, max 74.7 MiB = 78.3 MB | ✅ |
| Relay RSS live, peak (`VmHWM`) | < 80 MB | 128496 kB = 125.5 MiB = 131.6 MB | ❌ |
| Image size | none set | 865 MB on disk, 227.7 MB compressed; ffmpeg layer is 53 % / 75 % | — |
| Chrome PSS (5 processes) | none set | 395322–417609 kB, first 416090, last 399751 | — |
| Battery drain, brightness 0.5 | none set | 147 mAh/h, 3 %/h (47 → 44 %) | — |
| Screen Wake Lock held | every sample | 61/61, Awake 61/61, plugged 0/61, relay Live+1 61/61 | ✅ |
| Status bar hidden in fullscreen | no status bar on screen (`docs/phone.md`) | 2400×93 px band, `#11131a`, full width | ❌ |

## Relay RSS

`summary.txt`:

```
samples 61 over 3600 s
battery 47% -> 44%, charge counter 2303 -> 2156 (drop 147, 147 per hour)
chrome PSS kB: first 416090, last 399751, min 395322, max 417609
relay VmRSS kB: min 55888, max 76460
screen wake lock held in 61/61 samples, Awake 61/61, plugged 0/61, relay Live+1 61/61
```

`relay_rss.csv` (min–max per label, kB):

| Label | Gateway, streams | Samples | VmRSS | VmHWM | `docker stats` |
|---|---|---|---|---|---|
| idle-cold | Idle, 0 | 6 | 55420 | 55420 | 45.43–45.95 MiB |
| live-1-stream | Live, 1 | 12 | 55872–55876 | 55876 | 45.55–46.46 MiB |
| after-close | Live, 1 | 2 | 55920 | 55920 | 45.96–46.08 MiB |

`docker stats` is the cgroup figure minus inactive file cache, so it sits ~8.5 MiB under VmRSS.

`start-relay.txt` / `end-relay.txt`:

```
{"gateway": "Live", "streams": 1}        {"gateway": "Live", "streams": 1}
VmHWM:	   56080 kB                       VmHWM:	  128496 kB
VmRSS:	   55888 kB                       VmRSS:	   76460 kB
```

RSS steps in `samples.csv` line up with media conversions in `docker compose logs`:

| Log (UTC) | Request | Next sample VmRSS |
|---|---|---|
| 21:39:00 | `GET /media/27f3…` 200 | 21:39:10 → 63152 (+7264) |
| 21:41:26, 21:41:31 | `GET /media/5942…`, `/media/9aff…` 200 | 21:42:09 → 75388 (+12236) |
| 21:55:53 | `GET /media/e3fe…` 200 | 21:56:09 → 76404 (+984) |
| 21:57:59, 22:27:36, 22:33:12 | 200, 206, 200 | ≤ +56 each |

`/proc/1/smaps` of the live process after the run (VmRSS 76464 kB: RssAnon 56468, RssFile 19996, 5 threads):

```
top Rss by mapping:
   39888 kB  [anon]
   13728 kB  [heap]
    5572 kB  libpython3.12.so.1.0
    4872 kB  libcrypto.so.3
    1620 kB  libc.so.6
    1268 kB  libstdc++.so.6.0.33
     872 kB  libssl.so.3
     772 kB  _imaging.cpython-312-x86_64-linux-gnu.so
7ac060000000 rw 14724 kB, next ---p adjacent: True, total 65536 kB, 64MiB-aligned: True   (Rss 14644 kB)
7ac064000000 rw 3244 kB, next ---p adjacent: True, total 65536 kB, 64MiB-aligned: True    (Rss 2344 kB)
```

The two 64 MiB-aligned, 64 MiB-reserved anonymous regions are glibc per-thread malloc arenas (the
main thread uses `[heap]`); together they hold 16988 kB.

### What costs the misses

- **Idle 54.1 MiB:** see *Why idle RSS is about 54 MiB* below. Importing the code is 53136 of the
  55420 kB; the process does almost nothing else at idle.
- **Live peak 125.5 MiB:** media conversion. The peak happened between samples, during the
  conversions at 21:39–21:56: Pillow decodes each source at full size in RAM, and the two-thread
  pool can decode two at once (21:41:26 and 21:41:31). Afterwards the decode buffers stay in the
  worker threads' malloc arenas (~17 MB), so steady live RSS settles 20572 kB above the pre-media
  55888 kB and leaves 1.7 MB of headroom under 80 MB (5.3 MiB if the target means MiB). The peak is
  78 % of the 160 MiB `mem_limit`.

## Image size by layer

`docker history` on minipc (uncompressed) and the GHCR amd64 manifest (compressed):

| Layer | Uncompressed | Compressed |
|---|---|---|
| `debian.sh … trixie` (python:3.12-slim base) | 87.7 MB | 29.8 MB |
| `apt-get install ca-certificates netbase tzdata` | 4.93 MB | 1.3 MB |
| Python 3.12.16 build | 41.4 MB | 12.1 MB |
| `ln -svT` python symlinks | 16.4 kB | 0.0 MB |
| **`apt-get install --no-install-recommends ffmpeg`** | **457 MB** | **170.0 MB** |
| `COPY /app/.venv` | 45.9 MB | 14.4 MB |
| `mkdir /cache && chown` | 8.19 kB | 0.0 MB |
| `WORKDIR /app` | 4.1 kB | 0.0 MB |
| **Total** | 637 MB in layers, `docker compose images` 865MB | 227.7 MB |

```
REPOSITORY                               TAG      PLATFORM      IMAGE ID       SIZE
ghcr.io/miguelalexs/discord-relay-oled   latest   linux/amd64   9bfa0f057c5b   865MB
```

The 865 MB is the containerd snapshotter's figure (`driver-type io.containerd.snapshotter.v1`),
which also counts the stored compressed blobs. Largest venv entries: `pillow.libs` 15M, `aiohttp`
8.2M, `discord` 8.2M, `PIL` 7.1M.

What costs it: Debian's `ffmpeg` package with its whole shared-library dependency tree. The relay uses
it only to transcode GIF/video to grey H.264 MP4.

## Phone: Chrome memory

`end-meminfo-pss.txt`, Chrome processes:

```
    181,419K: com.android.chrome (pid 5107 / activities)
    104,080K: com.android.chrome:sandboxed_process0:...SandboxedProcessService0:3 (pid 7871)
     65,468K: com.android.chrome:privileged_process0 (pid 5198)
     50,373K: com.android.chrome:sandboxed_process0:...SandboxedProcessService0:2 (pid 7132)
     55,741K: org.chromium.webapk.ad72ca5499d71cac3_v2 (pid 7161 / activities)
```

`start-meminfo-pss.txt` has the same set: 184,205 / 105,936 / 67,623 / 53,516 K, `chrome_zygote`
4,634 K, WebAPK 56,822 K.

- `chrome_pss_kb` counts the four Chrome processes plus `chrome_zygote`. The WebAPK shell
  (55.7 MB, a `SplashActivity` window under Chrome's) is outside it.
- PSS drifted down 16 MB over the hour, nothing grew.
- `end-meminfo-chrome.txt` (browser process): TOTAL PSS 174501, TOTAL SWAP PSS 76037 (zram, not
  in PSS), EGL mtrack 41104, `.apk mmap` 28387.
- Phone total for the page: ~400 MB Chrome + 56 MB WebAPK, against 54–75 MiB for the relay on the box.

## Phone: battery at brightness 0.5

| | Start | End |
|---|---|---|
| level | 47 | 44 |
| Charge counter | 2303 | 2156 |
| voltage | 3840 | 3817 |
| temperature | 230 | 230 |
| AC/USB/Wireless powered | false | false |

- The charge counter only moves with the percentage, in 49-unit steps (2303 → 2254 at 180 s,
  → 2205 at 1380 s, → 2156 at 2580 s), so 147 mAh/h is ±49.
- At 147 mAh/h, a full 4849 mAh battery lasts ~33 h.

`batterystats-power.txt`:

```
  Estimated power use (mAh):
    Capacity: 4849, Computed drain: 121, actual drain: 97.0-145
    Global
      screen: 257 apps: 257 duration: 1h 0m 9s 78ms
      cpu: 2.61 apps: 2.61
      video: 5.59 apps: 5.59 duration: 7m 17s 623ms
      system_services: 1.04 apps: 1.04
      mobile_radio: 4.51 apps: 0
      sensors: 2.53 apps: 2.53
      wifi: 0.329 apps: 0.164 duration: 6m 54s 513ms
      idle: 6.29 apps: 0 duration: 1h 0m 9s 78ms
```

`batterystats-chrome.txt` (Chrome, UID u0a176):

```
    UID u0a176: 263 fg: 0.322 ( screen=257 (1h 0m 9s 78ms) cpu=0.308 (3m 27s 420ms) cpu:fg=0.308 (1m 0s 639ms) video=5.59 (7m 17s 623ms) system_services=0.0203 sensors=0.0000502 (351ms) wifi=0.0136 (340ms) wifi:fg=0.0136 )
```

- The screen is 98 % of Chrome's attributed cost; CPU (3 m 27 s over the hour) is 0.308 mAh,
  video decode (7 m 17 s of muted MP4) 5.59 mAh.
- The screen estimate (257) is larger than the whole computed drain (121). It comes from the
  phone's power profile, so only the proportions are usable, not the absolute number.

## Phone: Wake Lock and state

- `samples.csv`: `chrome_screen_wakelocks` = 1, `wakefulness` = Awake, `plugged` = 0,
  `brightness` = 0.5, relay `Live`/1 in all 61 rows. `chrome_procs` = 5 throughout.
- `start-page.json` = `end-page.json`:
  `{"state":"Watching","wakeLock":"Held","fullscreen":true,"visible":"visible"}`
- `end-power.txt`:
  ```
  SCREEN_BRIGHT_WAKE_LOCK        'WindowManager' ON_AFTER_RELEASE ACQ=-1h1m35s856ms (uid=1000 pid=1709 pkg=android ws=WorkSource{10176 com.android.chrome})
  ```
  WindowManager holds it for Chrome's window (`fl=KEEP_SCREEN_ON`), unbroken for 1 h 1 m 35 s.

## Phone: Chrome status-bar band

`screen-topbar.png` (2400×1080, 21:01:29 UTC, same session and fullscreen state as the run; no
screenshot was taken during the hour):

```
y=0..92    rgb(17,19,26)   at x = 0, 5, 600, 1200, 2300, 2395, 2399
y=93..     rgb(0,0,0)
```

A 93 px, full-width, non-black (`#11131a`) band across the top. The page draws `#000` everywhere and
sets `theme-color` `#000000`, `viewport-fit=cover` and `requestFullscreen({navigationUI: "hide"})`,
so the band is drawn outside the page. `dumpsys window` for Chrome's window:

```
mAttrs={(0,0)(fillxfill) ... layoutInDisplayCutoutMode=shortEdges ... sysuil=true
  fl=KEEP_SCREEN_ON LAYOUT_IN_SCREEN LAYOUT_INSET_DECOR SPLIT_TOUCH HARDWARE_ACCELERATED DRAWS_SYSTEM_BAR_BACKGROUNDS
  pfl=NO_MOVE_ANIMATION FORCE_DRAW_STATUS_BAR_BACKGROUND USE_BLAST APPEARANCE_CONTROLLED FIT_INSETS_CONTROLLED
TaskSnapshot{ ... ChromeTabbedActivity ... mRotation=1 mTaskSize=Point(2400, 1080) mContentInsets=[93,93][130,0] mLetterboxInsets=[93,0][0,0] ... }
mAppBounds=Rect(93, 0 - 2270, 1080) ... mDisplayRotation=ROTATION_90
```

The band's height equals Chrome's top content inset (93 px, the status-bar height at 440 dpi), and
the window has `FORCE_DRAW_STATUS_BAR_BACKGROUND`. The status-bar icons are hidden, but the area
they sat in is still painted.

What costs it: 223,200 px (8.6 % of the panel) lit at `#11131a` the whole time. It's static,
outside the page's burn-in orbit, so it is the one strip that wears unevenly. It also uses some
panel power, which this run can't separate from the rest of the screen's 257 mAh estimate.

## Other observations

- `relay.media: Media source answered 401` at 21:44:42/43 and 22:24:26 (×2): an expired CDN link
  for an older message. The page got 404 and showed the placeholder, and nothing was cached.
- `run-20261203T220646Z-3600s/` is empty: a second start at 22:06:46 that wrote nothing. There is
  no gap or change in the first run's samples around 22:06.

## Why idle RSS is about 54 MiB

Idle is 55420 kB. Importing the relay's modules in a fresh container from the same image, with no
network, no token, no server and no work done, already reaches 53136 kB (`import_rss.py` →
`import_rss.txt`):

```
python baseline                VmRSS   9708  anon   3980  file   5728  modules 32
+ json logging                 VmRSS  15252  anon   8884  file   6368  modules 71
+ asyncio (loads ssl)          VmRSS  25740  anon  16604  file   9136  modules 141
+ default SSL context          VmRSS  28652  anon  16612  file  12040  modules 141
+ aiohttp                      VmRSS  42336  anon  27064  file  15272  modules 292
+ aiohttp.web                  VmRSS  44504  anon  29232  file  15272  modules 310
+ PIL.Image                    VmRSS  46056  anon  29344  file  16712  modules 320
+ discord                      VmRSS  52784  anon  35880  file  16904  modules 425
+ relay.*                      VmRSS  53136  anon  36216  file  16920  modules 441
```

| Cost | kB | Share of idle |
|---|---|---|
| CPython interpreter, no imports | 9708 | 18 % |
| stdlib: `json`, `logging`, `asyncio` (pulls `ssl`, `socket`, `concurrent`, `email`…) | 16032 | 29 % |
| OpenSSL default context (CA store, libcrypto pages) | 2912 | 5 % |
| `aiohttp` + `aiohttp.web` (multidict, yarl, http parser; 169 modules) | 15852 | 29 % |
| `discord` (105 modules) | 6728 | 12 % |
| `PIL.Image` | 1552 | 3 % |
| `relay.*` | 352 | 1 % |
| Running at idle: event loop, aiohttp server, HTTP login, worker pool | 2284 | 4 % |

- 441 modules. Two thirds of the RSS is anonymous (36216 kB): Python code objects, module dicts and
  type objects, which can't be shared or paged back to a file. The other 16920 kB is file-backed
  shared libraries (`libpython` 5572 kB, `libcrypto` 4872 kB in the live process, `libstdc++`, Pillow's bundled codecs),
  which is why `docker stats` reports ~45.5 MiB.
- discord.py depends on aiohttp, and the relay serves HTTP with aiohttp too, so the aiohttp cost is
  paid once and is the largest single library cost. The interpreter plus stdlib async/TLS stack is
  28652 kB before any third-party import, more than half the 50 MB target.
- Idle and live-before-media differ by only 452 kB (55420 → 55872): the gateway connection itself
  costs almost nothing. The live cost is media conversion (above).
