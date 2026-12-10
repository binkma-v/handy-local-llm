#!/bin/bash
# Install (or restore) the local Handy post-processing setup on this Mac.
#   left Option  = transcribe + local LLM cleanup
#   right Option = transcribe + translate to English (transcription hook)
# Safe to re-run: it backs up Handy's settings before changing them and replaces its own files.
set -euo pipefail

REPO="$(cd "$(dirname "$0")" && pwd)"
MODEL_DIR="$REPO/qwen35-4b-mtp-q4km"
MODEL="$MODEL_DIR/Qwen3.5-4B-MTP-Q4_K_M.gguf"
MODEL_URL="https://huggingface.co/unsloth/Qwen3.5-4B-MTP-GGUF/resolve/main/Qwen3.5-4B-Q4_K_M.gguf"
MODEL_SHA256="3874209241c9a397e2f62cd3f70f80fd2dfbf0dfccb6838416bdb48a714e8630"
HANDY_APP="/Applications/Handy.app"
HANDY_DIR="$HOME/Library/Application Support/com.pais.handy"
SETTINGS="$HANDY_DIR/settings_store.json"
LA_DIR="$HOME/Library/LaunchAgents"
GUI="gui/$(id -u)"

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

say "Checking prerequisites"
[ "$(uname -s)/$(uname -m)" = "Darwin/arm64" ] || die "needs an Apple Silicon Mac"
[ -d "$HANDY_APP" ] || die "Handy is not installed in /Applications (https://handy.computer)"
[ -f "$SETTINGS" ] || die "open Handy once (and finish onboarding) so it creates its settings, then re-run"
if ! command -v llama-server >/dev/null; then
  command -v brew >/dev/null || die "llama-server not found and Homebrew is missing"
  say "Installing llama.cpp (llama-server) with Homebrew"
  brew install llama.cpp
fi
LLAMA_SERVER="$(command -v llama-server)"
echo "llama-server: $LLAMA_SERVER ($("$LLAMA_SERVER" --version 2>&1 | head -1))"

say "Model"
mkdir -p "$MODEL_DIR"
if [ ! -f "$MODEL" ]; then
  echo "downloading $(basename "$MODEL") (~2.8 GB) from Hugging Face"
  curl -L --fail --progress-bar -o "$MODEL.part" "$MODEL_URL"
  mv "$MODEL.part" "$MODEL"
fi
echo "verifying checksum"
echo "$MODEL_SHA256  $MODEL" | shasum -a 256 -c - >/dev/null || die "checksum mismatch for $MODEL (delete it and re-run)"
echo "ok"

say "Background services (LaunchAgents)"
mkdir -p "$LA_DIR"
for name in llama-server warmup; do
  label="local.handy-postprocess.$name"
  sed -e "s#__REPO__#$REPO#g" -e "s#__HOME__#$HOME#g" -e "s#__LLAMA_SERVER__#$LLAMA_SERVER#g" \
    "$REPO/launchagents/$label.plist" > "$LA_DIR/$label.plist"
  plutil -lint "$LA_DIR/$label.plist" >/dev/null
  launchctl bootout "$GUI/$label" 2>/dev/null || true
  sleep 1
  launchctl bootstrap "$GUI" "$LA_DIR/$label.plist"
  echo "started $label"
done
for _ in $(seq 1 120); do
  curl -s --noproxy '*' http://127.0.0.1:8080/health | grep -q '"ok"' && break
  sleep 0.5
done
curl -s --noproxy '*' http://127.0.0.1:8080/health | grep -q '"ok"' || die "llama-server did not come up; see ~/Library/Logs/llama-server-handy.log"
echo "llama-server is up on 127.0.0.1:8080"

say "Handy settings and translation hook"
was_running=0
if pgrep -f "$HANDY_APP/Contents/MacOS/handy" >/dev/null; then
  was_running=1
  osascript -e 'tell application "Handy" to quit'
  for _ in $(seq 1 30); do pgrep -f "$HANDY_APP/Contents/MacOS/handy" >/dev/null || break; sleep 0.5; done
  pgrep -f "$HANDY_APP/Contents/MacOS/handy" >/dev/null && die "Handy did not quit; quit it and re-run"
fi
backup="$SETTINGS.bak-$(date +%Y%m%d-%H%M%S)"
cp "$SETTINGS" "$backup"
echo "backed up Handy settings to $backup"
/usr/bin/python3 - "$SETTINGS" "$REPO/handy-prompt.txt" <<'EOF'
import json, sys
path, prompt_path = sys.argv[1:]
d = json.load(open(path, encoding="utf-8"))
s = d["settings"]
s["experimental_enabled"] = True
s["post_process_enabled"] = True
s["post_process_provider_id"] = "custom"
for p in s.get("post_process_providers", []):
    if p.get("id") == "custom":
        p["base_url"] = "http://127.0.0.1:8080/v1"
s.setdefault("post_process_models", {})["custom"] = "qwen3.5-4b"  # must be non-empty (Handy #2630)
prompt = open(prompt_path, encoding="utf-8").read()
prompts = s.setdefault("post_process_prompts", [])
entry = next((p for p in prompts if p.get("id") == "zh_en_cleanup"), None)
if entry is None:
    entry = {"id": "zh_en_cleanup"}
    prompts.append(entry)
entry.update(name="中英清理（本地 Qwen3.5-4B）", prompt=prompt)
s["post_process_selected_prompt_id"] = "zh_en_cleanup"
s["bindings"]["transcribe_with_post_process"]["current_binding"] = "option_left"
s["bindings"]["transcribe"]["current_binding"] = "option_right"
s["log_level"] = "debug"  # the hook and the warm-up watcher read hotkey events from the debug log
json.dump(d, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print("post-processing -> local llama-server, prompt zh_en_cleanup, left Option = cleanup, right Option = translate")
EOF
mkdir -p "$HANDY_DIR/hooks"
ln -sf "$REPO/handy-translate-hook.py" "$HANDY_DIR/hooks/transcription"
chmod +x "$REPO/handy-translate-hook.py" "$REPO/handy-llm-warmup.py"
echo "hook: $HANDY_DIR/hooks/transcription -> $REPO/handy-translate-hook.py"
open -a Handy
[ "$was_running" = 1 ] && echo "relaunched Handy" || echo "launched Handy"

say "Done"
echo "Left Option: dictate + cleanup.  Right Option: dictate Chinese, paste English."
echo "Handy log level is set to debug: the hook and warm-up read hotkey events from its log."
