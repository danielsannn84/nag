#!/bin/sh
# Herdr plugin action: open the board pane as a pop-up.
exec "${HERDR_BIN_PATH:-herdr}" plugin pane open --plugin "${HERDR_PLUGIN_ID:-danielsannn84.nag}" --entrypoint board
