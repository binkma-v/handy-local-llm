#!/bin/bash
# Remove the background services and the translation hook. Handy's settings are left as they are:
# restore one of the settings_store.json.bak-* files (with Handy quit) to go back further.
set -uo pipefail
GUI="gui/$(id -u)"
for label in local.handy-postprocess.warmup local.handy-postprocess.llama-server; do
  launchctl bootout "$GUI/$label" 2>/dev/null && echo "stopped $label"
  rm -f "$HOME/Library/LaunchAgents/$label.plist"
done
hook="$HOME/Library/Application Support/com.pais.handy/hooks/transcription"
[ -L "$hook" ] && rm "$hook" && echo "removed translation hook (right Option now pastes the raw transcript)"
echo "Model file kept in $(cd "$(dirname "$0")" && pwd)/qwen35-4b-mtp-q4km (delete it to free ~2.8 GB)."
echo "Settings backups:"; ls -1 "$HOME/Library/Application Support/com.pais.handy/"settings_store.json.bak-* 2>/dev/null
