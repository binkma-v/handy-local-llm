#!/usr/bin/env python3
"""Probe whether llama-server reuses the constant prompt prefix for this (hybrid) model.
usage: cache_probe.py <gguf> <prompt.txt> <log> [extra llama-server args...]"""
import json, subprocess, sys, time, urllib.request
gguf, prompt_path, log_path, *extra = sys.argv[1:]
prompt = open(prompt_path, encoding="utf-8").read()
URL = "http://127.0.0.1:8090"
cmd = ["llama-server", "-m", gguf, "--port", "8090", "--alias", "pp", "-ngl", "99", "-c", "4096", "--temp", "0",
       "--reasoning", "off", "-n", "512", "--no-webui", "--parallel", "1", *extra]
log = open(log_path, "w")
srv = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)
def post(text):
    body = {"model": "pp", "messages": [{"role": "user", "content": prompt.replace("${output}", text)}], "reasoning_effort": "none"}
    req = urllib.request.Request(URL + "/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"})
    t = time.perf_counter()
    r = json.loads(urllib.request.urlopen(req, timeout=120).read())
    return time.perf_counter() - t, r["choices"][0]["message"]["content"], r.get("timings", {})
try:
    for _ in range(600):
        try:
            if json.loads(urllib.request.urlopen(URL + "/health", timeout=2).read()).get("status") == "ok": break
        except Exception: time.sleep(0.3)
    import os
    texts = json.loads(os.environ["TEXTS"]) if os.environ.get("TEXTS") else ["嗯测试一下这个功能", "我们明天下午三点开个会不对四点", "那个今天的实验跑完了吗", "so um I think the build is broken", "帮我看一下这个函数为什么会报错"]
    for text in texts:
        dt, out, tm = post(text)
        print(f"{dt:5.2f}s cached={tm.get('cache_n')} prompt_n={tm.get('prompt_n')} prompt_ms={tm.get('prompt_ms', 0):.0f} | {out!r}")
    import re
    rss=subprocess.run(["ps","-o","rss=","-p",str(srv.pid)],capture_output=True,text=True).stdout.strip()
    print("RSS_MB", int(rss)//1024)
finally:
    srv.terminate(); srv.wait(10); log.close()
