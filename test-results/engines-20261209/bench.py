#!/usr/bin/env python3
"""Benchmark one already-running OpenAI-compatible server the way Handy calls it.

usage: bench.py <name> <kind: llama|ollama> <base_url> <model> <prompt.txt> <out.json> [server_pid_pattern]

Measures, with Handy-identical requests (single user message, reasoning_effort none, no temperature/max_tokens):
  1. quality + warm latency on all cases (cases.json, cases_list.json, cases_num.json, cases_long.json)
  2. cold latency without warm-up  (model unloaded -> real request), 3 reps
  3. cold latency with warm-up     (unloaded -> warm-up fired at t=0 -> real request at t=SPEECH_S), 3 reps
  4. memory (RSS of matching processes) loaded / unloaded
"""
import json, os, re, subprocess, sys, threading, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
name, kind, base, model, prompt_path, out_path = sys.argv[1:7]
pid_pat = sys.argv[7] if len(sys.argv) > 7 else None
prompt = open(prompt_path, encoding="utf-8").read()
SPEECH_S = float(os.environ.get("SPEECH_S", "3.0"))
op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
root = base.rsplit("/v1", 1)[0]

cases = []
for f in os.environ.get("CASEFILES", "cases.json,cases_list.json,cases_num.json,cases_long.json").split(","):
    p = os.path.join(HERE, f)
    if not os.path.exists(p):
        p = os.path.join(os.path.dirname(HERE), f)  # cases live in test-results/
    if os.path.exists(p):
        cases += json.load(open(p, encoding="utf-8"))


def req(method, url, body=None, timeout=180):
    r = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                               headers={"Content-Type": "application/json"}, method=method)
    with op.open(r, timeout=timeout) as resp:
        raw = resp.read()
        return json.loads(raw) if raw else {}


def chat(text, max_tokens=None):
    body = {"model": model, "messages": [{"role": "user", "content": prompt.replace("${output}", text)}],
            "reasoning_effort": "none"}
    if max_tokens:
        body["max_tokens"] = max_tokens
    t0 = time.perf_counter()
    r = req("POST", base + "/chat/completions", body)
    dt = time.perf_counter() - t0
    msg = r["choices"][0]["message"]
    content = re.sub(r"<think>.*?</think>", "", msg.get("content") or "", flags=re.S).strip()
    return content, dt, r.get("usage", {}), bool(msg.get("reasoning") or msg.get("reasoning_content"))


def rss_mb():
    if not pid_pat:
        return None
    out = subprocess.run(["pgrep", "-f", pid_pat], capture_output=True, text=True).stdout.split()
    tot = 0
    for pid in out:
        v = subprocess.run(["ps", "-o", "rss=", "-p", pid], capture_output=True, text=True).stdout.strip()
        tot += int(v) if v else 0
    return round(tot / 1024)


def is_loaded():
    if kind == "llama":
        return not req("GET", root + "/props").get("is_sleeping", False)
    return any(m.get("name", "").startswith(model) or m.get("model", "").startswith(model)
               for m in req("GET", root + "/api/ps").get("models", []))


def unload():
    if kind == "ollama":
        req("POST", root + "/api/generate", {"model": model, "keep_alive": 0})
    t0 = time.time()
    while is_loaded():  # llama-server: wait for --sleep-idle-seconds to kick in
        if time.time() - t0 > 120:
            raise RuntimeError("model did not unload")
        time.sleep(0.5)
    time.sleep(1)


res = {"name": name, "kind": kind, "model": model, "prompt": os.path.basename(prompt_path), "speech_s": SPEECH_S}
chat("嗯测试一下这个功能")
res["rss_loaded_mb"] = rss_mb()
rows = []
for c in cases:
    out, dt, usage, thought = chat(c["input"])
    rows.append({"id": c["id"], "output": out, "latency_s": round(dt, 3),
                 "completion_tokens": usage.get("completion_tokens"), "thinking": thought})
    print(f"{c['id']:>5} {dt:5.2f}s | {out[:70]!r}", flush=True)
res["rows"] = rows
res["rss_peak_mb"] = rss_mb()
short = sorted(r["latency_s"] for r in rows if not r["id"].startswith(("C11", "LONG")) and "\n" not in r["output"])
res["warm_short_median_s"] = short[len(short) // 2] if short else None
res["warm_all_median_s"] = sorted(r["latency_s"] for r in rows)[len(rows) // 2]
res["long_s"] = {r["id"]: r["latency_s"] for r in rows if r["id"].startswith(("C11", "LONG"))}

if os.environ.get("QUICK"):
    json.dump(res, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1); print(json.dumps({k: v for k, v in res.items() if k != "rows"}, ensure_ascii=False)); sys.exit(0)
probe = "那个今天的实验跑完了吗"
cold, warm = [], []
for i in range(3):
    unload()
    if i == 0:
        res["rss_unloaded_mb"] = rss_mb()
    _, dt, _, _ = chat(probe)
    cold.append(round(dt, 2))
for i in range(3):
    unload()
    th = threading.Thread(target=lambda: chat("嗯", max_tokens=1))  # the warm-up a hotkey watcher would send
    th.start()
    time.sleep(SPEECH_S)  # user still speaking; ASR time ignored (it overlaps for both setups)
    _, dt, _, _ = chat(probe)
    th.join()
    warm.append(round(dt, 2))
res["cold_no_warmup_s"] = cold
res["cold_with_warmup_s"] = warm
print(json.dumps({k: v for k, v in res.items() if k != "rows"}, ensure_ascii=False), flush=True)
json.dump(res, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
