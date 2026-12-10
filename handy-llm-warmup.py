#!/usr/bin/python3
"""Warm the local LLM while the user is still speaking.

Handy only calls the LLM after transcription, so a model that llama-server unloaded after
--sleep-idle-seconds costs ~2 s on the first dictation after a pause. This watcher follows
Handy's log; when a recording hotkey is pressed it sends a tiny request with the prompt that
recording will use, so model loading and prompt-prefix caching happen during speech:
  left Option  (transcribe_with_post_process) -> Handy's selected post-processing prompt
  right Option (transcribe)                   -> the translation prompt used by the hook
It warms when llama-server is asleep, or when that prompt wasn't warmed in the last 4 minutes
(the server may have slept and woken since). Errors are logged and ignored.

usage: handy-llm-warmup.py [--log PATH] [--url http://127.0.0.1:8080] [--settings PATH]
"""
import argparse, json, os, re, sys, threading, time, urllib.request

HOME = os.path.expanduser("~")
HERE = os.path.dirname(os.path.realpath(__file__))
ap = argparse.ArgumentParser()
ap.add_argument("--log", default=f"{HOME}/Library/Logs/com.pais.handy/handy.log")
ap.add_argument("--url", default="http://127.0.0.1:8080")
ap.add_argument("--settings", default=f"{HOME}/Library/Application Support/com.pais.handy/settings_store.json")
ap.add_argument("--fallback-prompt", default=os.path.join(HERE, "handy-prompt.txt"))
ap.add_argument("--translate-prompt", default=os.path.join(HERE, "handy-translate-prompt.txt"))
ap.add_argument("--rewarm-after", type=float, default=240.0)
args = ap.parse_args()

# Handy debug log line when a shortcut goes down (handy 0.10.x):
#   ... handy-keys event: binding=transcribe_with_post_process, hotkey=option_left, state=Pressed
TRIGGER = re.compile(r"handy-keys event: binding=(transcribe_with_post_process|transcribe),.*state=Pressed")
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never route localhost via a proxy
last_warm = {}  # binding -> time of last warm-up
busy = threading.Lock()


def log(msg):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), msg, flush=True)


def current_prompt_and_model():
    """The prompt and model Handy will send, so the cached prefix matches the real request."""
    try:
        s = json.load(open(args.settings, encoding="utf-8"))["settings"]
        sel = s.get("post_process_selected_prompt_id")
        for p in s.get("post_process_prompts", []):
            if p.get("id") == sel and p.get("prompt"):
                return p["prompt"], s.get("post_process_models", {}).get("custom") or "local"
    except Exception as e:
        log(f"settings read failed ({e}); using fallback prompt")
    return open(args.fallback_prompt, encoding="utf-8").read(), "local"


def warm(binding):
    if not busy.acquire(blocking=False):
        return
    try:
        props = json.loads(opener.open(args.url + "/props", timeout=3).read())
        if not props.get("is_sleeping") and time.time() - last_warm.get(binding, 0) < args.rewarm_after:
            return  # loaded, and this prompt's prefix is still cached
        last_warm[binding] = time.time()
        if binding == "transcribe":
            prompt, model = open(args.translate_prompt, encoding="utf-8").read(), "qwen3.5-4b"
        else:
            prompt, model = current_prompt_and_model()
        body = {"model": model, "max_tokens": 1, "reasoning_effort": "none",
                "messages": [{"role": "user", "content": prompt.replace("${output}", "嗯")}]}
        req = urllib.request.Request(args.url + "/v1/chat/completions", json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
        t0 = time.time()
        opener.open(req, timeout=60).read()
        log(f"warmed {binding} in {time.time() - t0:.2f}s" + (" (model was asleep)" if props.get("is_sleeping") else ""))
    except Exception as e:
        log(f"warm-up skipped: {e}")
    finally:
        busy.release()


def follow(path):
    """Yield new lines of path, surviving rotation/truncation (like tail -F)."""
    f, ino = None, None
    while True:
        try:
            st = os.stat(path)
            if f is None or st.st_ino != ino or st.st_size < f.tell():
                if f:
                    f.close()
                f = open(path, "r", encoding="utf-8", errors="replace")
                if ino is None:
                    f.seek(0, os.SEEK_END)  # first open: only new events
                ino = st.st_ino
            line = f.readline()
            if line:
                yield line
                continue
        except FileNotFoundError:
            pass
        time.sleep(0.05)


log(f"watching {args.log} -> {args.url}")
for line in follow(args.log):
    m = TRIGGER.search(line)
    if m:
        threading.Thread(target=warm, args=(m.group(1),), daemon=True).start()
