#!/usr/bin/python3
"""Handy transcription hook: right Option (binding `transcribe`) -> translate to English.

Installed by install.sh as `~/Library/Application Support/com.pais.handy/hooks/transcription` (a symlink to this file).
Handy pipes the text it is about to paste to stdin and pastes our stdout instead (30 s limit;
non-zero exit = Handy pastes its original text). Handy doesn't tell the hook which shortcut
started the recording, so we read the last start event from Handy's debug log.

  left Option  (transcribe_with_post_process): text was already cleaned by Handy's LLM step -> pass through
  right Option (transcribe): raw transcript -> one llama-server call that cleans + translates
"""
import os, re, sys, time

HOME = os.path.expanduser("~")
LOG = os.environ.get("HANDY_LOG", f"{HOME}/Library/Logs/com.pais.handy/handy.log")
URL = os.environ.get("HANDY_LLM_URL", "http://127.0.0.1:8080")
HERE = os.path.dirname(os.path.realpath(__file__))  # the repo; Handy runs us through a symlink
PROMPT = os.path.join(HERE, "handy-translate-prompt.txt")
OUR_LOG = f"{HOME}/Library/Logs/handy-translate.log"
TRANSLATE_BINDING = "transcribe"
START = re.compile(r"TranscribeAction::start called for binding: (\w+)|handy-keys event: binding=(\w+),[^\n]*state=Pressed")

text = sys.stdin.read()


def last_binding():
    try:
        with open(LOG, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 256 * 1024))
            tail = f.read().decode("utf-8", "replace")
    except OSError:
        return None
    found = None
    for m in START.finditer(tail):
        found = m.group(1) or m.group(2)
    return found


if last_binding() != TRANSLATE_BINDING or not text.strip():
    sys.stdout.write(text)
    sys.exit(0)

import json, urllib.request  # only needed on the translate path; keeps pass-through fast

t0 = time.time()
prompt = open(PROMPT, encoding="utf-8").read()
body = {"model": "qwen3.5-4b", "max_tokens": 1024, "reasoning_effort": "none",
        "messages": [{"role": "user", "content": prompt.replace("${output}", text)}]}
req = urllib.request.Request(URL + "/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"})
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # localhost must not go through a proxy
try:
    resp = json.loads(opener.open(req, timeout=25).read())
    out = resp["choices"][0]["message"].get("content") or ""
    out = re.sub(r"<think>.*?</think>", "", out, flags=re.S).strip()
except Exception as e:
    print(f"translation failed: {e}", file=sys.stderr)
    sys.exit(1)  # Handy then pastes the original transcript
if not out:
    print("translation returned empty text", file=sys.stderr)
    sys.exit(1)
try:
    with open(OUR_LOG, "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {time.time() - t0:.2f}s | {text!r} -> {out!r}\n")
except OSError:
    pass
sys.stdout.write(out)
