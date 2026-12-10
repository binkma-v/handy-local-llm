#!/usr/bin/env python3
"""Measure first-request latency after llama-server idle sleep, with the deployed flags (port 8090, short sleep)."""
import json, subprocess, sys, time, urllib.request
gguf, prompt_path = sys.argv[1:3]
prompt = open(prompt_path, encoding="utf-8").read()
URL = "http://127.0.0.1:8090"
op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
cmd = ["llama-server", "-m", gguf, "--host", "127.0.0.1", "--port", "8090", "--alias", "pp", "-ngl", "99", "-c", "4096",
       "--temp", "0", "--reasoning", "off", "-n", "512", "--parallel", "1", "--sleep-idle-seconds", "10", "-b", "64", "-ub", "64", "--no-webui"]
srv = subprocess.Popen(cmd, stdout=open("wake_probe.log", "w"), stderr=subprocess.STDOUT)
def get(path):
    return json.loads(op.open(URL + path, timeout=5).read())
def post(text):
    body = {"model": "pp", "messages": [{"role": "user", "content": prompt.replace("${output}", text)}], "reasoning_effort": "none"}
    req = urllib.request.Request(URL + "/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"})
    t = time.perf_counter(); r = json.loads(op.open(req, timeout=120).read()); dt = time.perf_counter() - t
    tm = r.get("timings", {})
    return dt, tm.get("cache_n"), tm.get("prompt_ms", 0)
def rss():
    return int(subprocess.run(["ps", "-o", "rss=", "-p", str(srv.pid)], capture_output=True, text=True).stdout.strip()) // 1024
try:
    t0 = time.perf_counter()
    while True:
        try:
            if get("/health").get("status") == "ok": break
        except Exception: pass
        time.sleep(0.2)
    print(f"server start -> ready: {time.perf_counter()-t0:.2f}s, RSS {rss()} MB")
    for label in ["1st after start", "2nd", "3rd"]:
        dt, c, pm = post("嗯测试一下这个功能"); print(f"{label}: {dt:.2f}s (cached {c}, prompt {pm:.0f} ms)")
    for i in range(3):
        while not get("/props").get("is_sleeping"): time.sleep(0.5)
        print(f"-- sleeping, RSS {rss()} MB")
        dt, c, pm = post("那个今天的实验跑完了吗"); print(f"wake #{i+1} 1st request: {dt:.2f}s (cached {c}, prompt {pm:.0f} ms)")
        dt, c, pm = post("帮我看一下这个函数为什么会报错"); print(f"wake #{i+1} 2nd request: {dt:.2f}s (cached {c}, prompt {pm:.0f} ms)")
finally:
    srv.terminate(); srv.wait(10)
