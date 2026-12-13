#!/bin/sh
# Herdr plugin pane: run `nag board`. Herdr may start this without your shell's PATH,
# so look in the usual install places first.
for nag in "$NAG_BIN" "$HOME/.local/bin/nag" "$(command -v nag 2>/dev/null)"; do
    if [ -n "$nag" ] && [ -x "$nag" ]; then
        exec "$nag" board
    fi
done
echo "nag is not installed. Install it with:"
echo '  uv tool install "nag[board] @ git+https://github.com/danielsannn84/nag"'
echo
echo "Press Enter to close."
read -r _
