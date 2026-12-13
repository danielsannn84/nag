#!/usr/bin/env bash
# Live proof of the nag hook in a real `codex exec` run (first proved 12 Dec 2026).
# - Throwaway HOME (moshi-hook finds no socket), NAG_HOME and NAG_CONFIG in scratch: never your
#   real nag data. Codex signs in from your Codex folder ($CODEX_HOME, default ~/.codex).
# - --ephemeral (no session files), --ignore-user-config (no MCP servers, no user config).
# - The hook (`nag-hook`, PROBE_NAG_HOOK overrides) is given inline with -c for this run only, and
#   --dangerously-bypass-hook-trust applies to this one invocation; your persisted hook trust is
#   not touched. The chat runs the same `nag` as this script (PROBE_NAG overrides).
# - Notifications go to /bin/true. The running Codex app server is not used.
# Proves: Codex's hook session_id equals CODEX_THREAD_ID (the nag is added from Codex's own
# shell, keyed codex:$CODEX_THREAD_ID, and the hook finds it by session_id).
# Usage (from the repo root): PROBE_SCRATCH=<dir> bash probes/codex-pending-hook-probe.sh
# (ends with a verdict line; exit 0 = passed).
set -euo pipefail
real_home="$HOME"
codex_home="${CODEX_HOME:-$real_home/.codex}"
scratch="${PROBE_SCRATCH:?set PROBE_SCRATCH}"
nag_bin="$(command -v "${PROBE_NAG:-nag}" || true)"
hook_bin="$(command -v "${PROBE_NAG_HOOK:-nag-hook}" || true)"
[ -n "$nag_bin" ] || { echo "nag not found: install it or set PROBE_NAG" >&2; exit 1; }
[ -n "$hook_bin" ] || { echo "nag-hook not found: install nag or set PROBE_NAG_HOOK" >&2; exit 1; }
home="$scratch/home"; work="$scratch/cwd"; nags="$work/naghome"; record="$scratch/hook-inputs.jsonl"
bin="$scratch/bin"
rm -rf "$work" "$record"; mkdir -p "$home/.config" "$work" "$bin"
printf '#!/bin/sh\nexec "%s" "$@"\n' "$nag_bin" > "$bin/nag"; chmod 755 "$bin/nag"
cat > "$scratch/recorder.sh" <<EOF
#!/usr/bin/env bash
input="\$(cat)"
printf '%s\n' "\$input" >> "$record"
printf '%s' "\$input" | "$hook_bin"
EOF
chmod 755 "$scratch/recorder.sh"
hook="[{hooks=[{type=\"command\",command=\"$scratch/recorder.sh\",timeout=5}]}]"
prompt='This is an automated test of a hook. Run exactly these two shell commands, one per tool call, and nothing else: first `nag add "Probe codex nag"`, then `nag done 1 PROBE-CODEX-OK`. Then reply with the line RECEIVED followed by any text starting with "[nag #" that reached you as context after a tool call (copy it exactly), or RECEIVED NONE.'
cd "$work"
for name in $(compgen -e | grep -E '^(CLAUDE|HERDR_|OPENCODE_|CODEX_THREAD_ID$)'); do unset "$name"; done
env CODEX_HOME="$codex_home" HOME="$home" XDG_CONFIG_HOME="$home/.config" PATH="$bin:$PATH" \
  NAG_HOME="$nags" NAG_CONFIG="$scratch/nag-config.toml" NAG_OWNER=Sam \
  NAG_MOSHI_BIN=/bin/true NAG_HERDR_BIN=/bin/false NAG_CODEX_BIN=/bin/false \
  timeout 300 "$real_home/.local/bin/codex" exec --ephemeral --ignore-user-config --skip-git-repo-check \
  --json -s workspace-write --dangerously-bypass-hook-trust \
  -c "hooks.PostToolUse=$hook" -c "hooks.UserPromptSubmit=$hook" "$prompt" < /dev/null | tee "$scratch/stream.jsonl"
echo "=== hook inputs (session_id, agent_id, transcript_path, event)"
python3 - "$record" <<'EOF'
import json, sys
for line in open(sys.argv[1]):
    d = json.loads(line)
    print(json.dumps({k: d.get(k) for k in ("hook_event_name", "session_id", "agent_id", "transcript_path", "tool_name")}))
EOF
echo "=== nag files"
python3 -c "import json,glob;[print(p.rsplit('/',1)[1], (lambda d:(d['status'],d['source'].get('session_key'),d.get('pending_shown_at')))(json.load(open(p)))) for p in sorted(glob.glob('$nags/nags/*.json'))]"
python3 - "$scratch/stream.jsonl" "$nags/nags" "$record" <<'EOF'
import json, sys
from pathlib import Path
said = []
for line in open(sys.argv[1]):
    try:
        event = json.loads(line)
    except ValueError:
        continue
    item = event.get("item") or {}
    if event.get("type") == "item.completed" and item.get("type") == "agent_message":
        said.append(item.get("text") or "")
nag = json.loads((Path(sys.argv[2]) / "1.json").read_text())
inputs = [json.loads(line) for line in open(sys.argv[3])]
thread = str(nag["source"].get("session_key") or "")
checks = {
    "nag keyed by the Codex thread": thread.startswith("codex:") and any(
        i.get("session_id") == thread.split(":", 1)[1] for i in inputs),
    "answer told after the tool call": bool(nag.get("pending_shown_at")),
    "the model quoted it": any("PROBE-CODEX-OK" in text and "[nag #1" in text for text in said),
}
ok = all(checks.values())
print(json.dumps({"probe": "codex-pending-hook", "passed": ok, "checks": checks}))
sys.exit(0 if ok else 1)
EOF
