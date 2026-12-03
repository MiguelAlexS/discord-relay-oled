# Phone setup

Any Android phone with an OLED screen and Chrome works. The reference device is a Redmi Note 11
(AMOLED, 1080×2400).

## Open the page fullscreen

1. Chrome → `http://<lan-box>:8790`.
2. Chrome only allows Wake Lock and installing the page as an app on secure origins. To treat the LAN
   address as one, go to `chrome://flags/#unsafely-treat-insecure-origin-as-secure`, add
   `http://<lan-box>:8790`, and relaunch Chrome.
3. Menu → *Install app*. With the flag, Chrome installs it but still opens it in a tab; tap the page
   once and it goes fullscreen (address bar and status bar hidden).

## Keep the screen on

- The page requests a Wake Lock while it's watching (this needs step 2).
- Fallback: Developer options → **Stay awake** (the screen never sleeps while charging).
- Lowest usable brightness, with auto-brightness off.

## Save the battery and the screen

- Battery saver / MIUI "battery optimisation": set Chrome to *No restrictions*, or the stream gets
  cut when the screen dims.
- Keep it charging between about 40 % and 80 % if the phone offers a charging limit.
- Burn-in: the page shifts itself. Don't keep the Android status bar on screen.

## Inspect over wireless ADB

Developer options → *Wireless debugging* → *Pair device with pairing code*, then:

```sh
adb pair <ip>:<pair-port> <code>
adb connect <ip>:<port>
adb shell dumpsys meminfo com.android.chrome | head -20
adb shell dumpsys batterystats --charged | grep -i chrome
adb shell dumpsys power | grep -i wake
```
