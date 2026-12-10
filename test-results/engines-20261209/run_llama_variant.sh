#!/bin/zsh
# usage: [PROMPT=file] run_llama_variant.sh <name> <gguf> [extra llama-server args...]
name=$1; gguf=${2:A}; shift 2
prompt=${PROMPT:-${0:A:h}/../../handy-prompt.txt}; prompt=${prompt:A}
cd "${0:A:h}"
llama-server -m "$gguf" --host 127.0.0.1 --port 8097 --alias qwen3.5-4b -ngl 99 -c 4096 --temp 0 --reasoning off -n 512 \
  --parallel 1 --sleep-idle-seconds 8 -b 64 -ub 64 --no-webui "$@" > bench_$name.server.log 2>&1 &
srv=$!
for i in {1..120}; do curl -s --noproxy '*' http://127.0.0.1:8097/health | grep -q '"ok"' && break; sleep 0.5; done
python3 bench.py "$name" llama http://127.0.0.1:8097/v1 qwen3.5-4b "$prompt" bench_$name.json "llama-server.*--port 8097"
kill $srv; wait $srv 2>/dev/null
