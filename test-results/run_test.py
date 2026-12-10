#!/usr/bin/env python3
"""Run one post-processing candidate through llama-server, mimicking Handy's Custom provider request.

usage: run_test.py <name> <gguf> <mode: general|voxflow> <out.json>
"""
import json, os, re, subprocess, sys, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
name, gguf, mode, out_path = sys.argv[1:5]
alt_prompt = sys.argv[5] if len(sys.argv) > 5 else None
PORT = 8089
SLEEP_IDLE = 15
URL = f"http://127.0.0.1:{PORT}"

cases = []
for _f in os.environ.get("CASES", "cases.json").split(","):
    cases += json.load(open(os.path.join(HERE, _f), encoding="utf-8"))
general_prompt = open(os.path.join(HERE, "prompt_general.txt"), encoding="utf-8").read()
vox_system = open(os.path.join(HERE, "voxflow_system.txt"), encoding="utf-8").read()
if alt_prompt:
    if mode == "voxflow":
        vox_system = open(alt_prompt, encoding="utf-8").read()
    else:
        general_prompt = open(alt_prompt, encoding="utf-8").read()


def footprint_mb(pid):
    try:
        out = subprocess.run(["footprint", str(pid)], capture_output=True, text=True, timeout=30).stdout
        m = re.search(r"Footprint:\s*([\d.]+)\s*(KB|MB|GB)", out)
        if m:
            v, u = float(m.group(1)), m.group(2)
            return round(v / 1024 if u == "KB" else v * 1024 if u == "GB" else v, 1)
    except Exception:
        pass
    return None


def rss_mb(pid):
    out = subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return round(int(out) / 1024, 1) if out else None


def http(path, body=None, timeout=120):
    req = urllib.request.Request(URL + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def messages_for(text):
    if mode == "voxflow":
        # Deployed form: Handy prompt = "${output}" (user msg); the server template injects this system prompt.
        return [{"role": "system", "content": vox_system}, {"role": "user", "content": text}]
    # Handy Custom provider (no structured output): one user message, ${output} substituted.
    return [{"role": "user", "content": general_prompt.replace("${output}", text)}]


def complete(text):
    body = {"model": "pp", "messages": messages_for(text), "reasoning_effort": "none"}  # same fields Handy sends
    t0 = time.perf_counter()
    r = http("/v1/chat/completions", body)
    dt = time.perf_counter() - t0
    content = r["choices"][0]["message"].get("content") or ""
    content = re.sub(r"<think>.*?</think>", "", content, flags=re.S).strip()  # Handy strips think blocks too
    return content, dt, r.get("usage", {})


log_path = out_path.replace(".json", ".server.log")
cmd = ["llama-server", "-m", gguf, "--port", str(PORT), "--alias", "pp", "-ngl", "99", "-c", "4096",
       "--temp", "0", "--reasoning", "off", "-n", "512", "--sleep-idle-seconds", str(SLEEP_IDLE),
       "--no-webui", "--parallel", "1"] + os.environ.get("EXTRA_ARGS", "").split()
log = open(log_path, "w")
srv = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)
res = {"prompt_file": alt_prompt, "name": name, "gguf": os.path.basename(gguf), "file_gb": round(os.path.getsize(gguf) / 1e9, 2), "mode": mode, "cmd": " ".join(cmd)}
try:
    t0 = time.perf_counter()
    while True:
        try:
            if http("/health", timeout=2).get("status") == "ok":
                break
        except Exception:
            pass
        if srv.poll() is not None or time.perf_counter() - t0 > 180:
            raise RuntimeError("server failed to start; see " + log_path)
        time.sleep(0.3)
    res["load_s"] = round(time.perf_counter() - t0, 2)
    res["mem_after_load_mb"] = {"footprint": footprint_mb(srv.pid), "rss": rss_mb(srv.pid)}

    complete("嗯测试一下这个功能")  # warm-up
    rows, peak, rss_peak = [], 0, 0
    for c in cases:
        out, dt, usage = complete(c["input"])
        rows.append({"id": c["id"], "kind": c["kind"], "input": c["input"], "ref": c["ref"], "check": c["check"],
                     "output": out, "latency_s": round(dt, 3), "completion_tokens": usage.get("completion_tokens")})
        fp = footprint_mb(srv.pid) or 0
        peak = max(peak, fp)
        rss_peak = max(rss_peak, rss_mb(srv.pid) or 0)
        print(f"{c['id']:>4} {dt:5.2f}s | {out}", flush=True)
    res["rows"] = rows
    lats = sorted(r["latency_s"] for r in rows)
    res["latency_median_s"] = lats[len(lats) // 2]
    res["latency_max_s"] = lats[-1]
    res["mem_peak_footprint_mb"] = peak
    res["mem_peak_rss_mb"] = rss_peak

    if os.environ.get("SKIP_SLEEP"):
        raise StopIteration
    # idle sleep: does memory get released?
    t1 = time.perf_counter()
    slept = False
    while time.perf_counter() - t1 < SLEEP_IDLE + 45:
        try:
            if http("/props", timeout=5).get("is_sleeping"):
                slept = True
                break
        except Exception:
            pass
        time.sleep(1)
    res["slept"] = slept
    res["mem_while_sleeping_mb"] = {"footprint": footprint_mb(srv.pid), "rss": rss_mb(srv.pid)}
    _, wake_dt, _ = complete("嗯那个我们明天开会")
    res["first_request_after_sleep_s"] = round(wake_dt, 2)
except StopIteration:
    pass
finally:
    srv.terminate()
    try:
        srv.wait(10)
    except Exception:
        srv.kill()
    log.close()

buf = [l.strip() for l in open(log_path, errors="replace") if re.search(r"(model buffer size|KV buffer size|compute buffer size|sleep|wak)", l, re.I)]
res["server_log_memory_lines"] = buf[:20]
json.dump(res, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(json.dumps({k: v for k, v in res.items() if k not in ("rows", "server_log_memory_lines", "cmd")}, ensure_ascii=False))
