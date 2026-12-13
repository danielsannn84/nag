#!/usr/bin/env bash
# Live proof of the nag hook in a real `claude -p` run (first proved 12 Dec 2026).
# Throwaway HOME and a scratch NAG_HOME and NAG_CONFIG seeded by hand: never your real nag data.
# Uses your Claude config folder ($CLAUDE_CONFIG_DIR, default ~/.claude) for sign-in and for its
# settings.json, so it proves the nag hook installed there (`nag-hook` on PostToolUse and
# UserPromptSubmit) really runs. The chat runs the same `nag` as this script (PROBE_NAG overrides).
# No session is saved (--no-session-persistence) and no MCP servers start. Notifications go to
# /bin/true. Nags are keyed claude:<session> (one identity rule for Claude and Codex).
# Usage (from the repo root): PROBE_SCRATCH=<dir> bash probes/claude-pending-hook-probe.sh
# (prints stream-json lines, then a verdict; exit 0 = passed).
set -euo pipefail
real_home="$HOME"
claude_config="${CLAUDE_CONFIG_DIR:-$real_home/.claude}"
scratch="${PROBE_SCRATCH:?set PROBE_SCRATCH}"
nag_bin="$(command -v "${PROBE_NAG:-nag}" || true)"
[ -n "$nag_bin" ] || { echo "nag not found: install it or set PROBE_NAG" >&2; exit 1; }
owner="Sam"  # NAG_OWNER for this run: the hook's text says "[nag #1: Sam replied, NOT an answer]"
sid="$(python3 -c 'import uuid;print(uuid.uuid4())')"
home="$scratch/home"; nags="$scratch/naghome"; work="$scratch/cwd"; bin="$scratch/bin"
rm -rf "$nags"; mkdir -p "$home/.config" "$nags/nags" "$work" "$bin"
printf '#!/bin/sh\nexec "%s" "$@"\n' "$nag_bin" > "$bin/nag"; chmod 755 "$bin/nag"
SID="$sid" NAGS="$nags/nags" python3 - <<'EOF'
import json, os
sid, folder = os.environ["SID"], os.environ["NAGS"]
now = "2026-12-12T22:00:00Z"
def nag(n, session, **extra):
    item = {"id": n, "created_at": now, "project": "probe", "cwd": "/", "kind": "do", "approve_phrase": None,
            "title": f"Probe nag {n}", "why": None, "steps": None, "detail": None, "status": "open",
            "outcome": None, "reply": None, "answered_at": None, "closed_at": None,
            "source": {"agent": "claude", "session_key": f"claude:{session}", "opencode_session": None,
                       "herdr_pane_id": None, "herdr_terminal_id": None},
            "wake_msg_id": f"msg_probe{n}", "wake": {"attempted_at": None, "result": None}}
    item.update(extra)
    json.dump(item, open(f"{folder}/{n}.json", "w"), indent=2)
nag(1, sid, conversation=[{"by": "person", "text": "PROBE-REPLY which floor?", "at": now, "msg_id": "msg_p1",
                           "wake": {"attempted_at": None, "result": None}}])
nag(2, sid)
nag(3, "some-other-chat", status="answered", outcome="done", reply="PROBE-OTHER-CHAT", answered_at=now)
open(os.path.dirname(folder) + "/next-id", "w").write("4")
EOF
{
echo "{\"probe_session\": \"$sid\"}"
prompt='This is an automated test of a hook. Step 1: write the line BEFORE-TOOL followed by any text starting with "[nag #" that you were given with this prompt (or NONE). Step 2: run exactly this one shell command and nothing else: nag done 2 PROBE-ANSWER-OK
Step 3: write the line AFTER-TOOL followed by any text starting with "[nag #" that arrived after that tool call (or NONE). Do not run any other command.'
cd "$work"
# A nested claude must not think it is a child of the calling chat.
for name in $(compgen -e | grep -E '^(CLAUDE_CODE_|CLAUDECODE$|CLAUDE_PID$|CLAUDE_EFFORT$)'); do unset "$name"; done
env -u ANTHROPIC_API_KEY -u ANTHROPIC_AUTH_TOKEN -u CLAUDE_CODE_OAUTH_TOKEN -u CLAUDE_CODE_SUBPROCESS_ENV_SCRUB \
  -u CLAUDECODE -u CLAUDE_CODE_SESSION_ID -u CLAUDE_CODE_ENTRYPOINT -u HERDR_ENV -u HERDR_PANE_ID \
  CLAUDE_CONFIG_DIR="$claude_config" HOME="$home" XDG_CONFIG_HOME="$home/.config" PATH="$bin:$PATH" \
  NAG_HOME="$nags" NAG_CONFIG="$scratch/nag-config.toml" NAG_OWNER="$owner" \
  NAG_MOSHI_BIN=/bin/true NAG_HERDR_BIN=/bin/false NAG_CODEX_BIN=/bin/false \
  timeout 300 "$real_home/.local/bin/claude" -p "$prompt" --session-id "$sid" --no-session-persistence \
  --strict-mcp-config --allowedTools "Bash(nag:*)" --output-format stream-json --verbose --include-hook-events
echo "{\"nag_files_after\": $(python3 -c "import json,glob;print(json.dumps({p.rsplit('/',1)[1]:json.load(open(p)) for p in sorted(glob.glob('$nags/nags/*.json'))}))")}"
} | tee "$scratch/stream.jsonl"
# Verdict: the reply reached the chat with its prompt, the answer after the tool call, each once,
# and the other chat's answer never.
OWNER="$owner" python3 - "$scratch/stream.jsonl" "$nags/nags" <<'EOF2'
import json, os, sys
from pathlib import Path
contexts = []
for line in open(sys.argv[1]):
    try:
        event = json.loads(line)
    except ValueError:
        continue
    if event.get("type") == "system" and event.get("subtype") == "hook_response":
        try:
            out = json.loads(event.get("output") or event.get("stdout") or "{}")
        except ValueError:
            continue
        text = (out.get("hookSpecificOutput") or {}).get("additionalContext") or ""
        if text:
            contexts.append((event.get("hook_event"), text))
nags = {p.name: json.loads(p.read_text()) for p in Path(sys.argv[2]).glob("*.json")}
replied = f"[nag #1: {os.environ['OWNER']} replied, NOT an answer]"
checks = {
    "reply told with the prompt": [e for e, t in contexts if e == "UserPromptSubmit" and replied in t],
    "answer told after the tool call": [e for e, t in contexts if e == "PostToolUse" and "[nag #2 answered]" in t],
    "other chat never told": not any("PROBE-OTHER-CHAT" in t for _, t in contexts),
    "each told once": sum(t.count("[nag #") for _, t in contexts) == 2,
    "marked told": bool(nags["1.json"]["conversation"][0].get("pending_shown_at") and nags["2.json"].get("pending_shown_at")),
}
ok = all(bool(v) for v in checks.values())
print(json.dumps({"probe": "claude-pending-hook", "passed": ok, "checks": {k: bool(v) for k, v in checks.items()}}))
sys.exit(0 if ok else 1)
EOF2
