"""RSS after each import step, in a throwaway container from the deployed image.

ssh minipc 'docker run --rm --network none -v /tmp/import_rss.py:/i.py:ro --entrypoint python ghcr.io/miguelalexs/discord-relay-oled:latest /i.py'
"""
import sys


def st(label):
    d = {}
    for line in open("/proc/self/status"):
        k, v = line.split(":", 1)
        if k in ("VmRSS", "RssAnon", "RssFile"):
            d[k] = int(v.split()[0])
    print(f"{label:30s} VmRSS {d['VmRSS']:6d}  anon {d['RssAnon']:6d}  file {d['RssFile']:6d}  modules {len(sys.modules)}")


st("python baseline")
import json, logging; st("+ json logging")
import asyncio; st("+ asyncio (loads ssl)")
import ssl; ctx = ssl.create_default_context(); st("+ default SSL context")
import aiohttp; st("+ aiohttp")
import aiohttp.web; st("+ aiohttp.web")
import PIL.Image; st("+ PIL.Image")
import discord; st("+ discord")
import relay.config, relay.events, relay.hub, relay.media, relay.gateway, relay.web; st("+ relay.*")
