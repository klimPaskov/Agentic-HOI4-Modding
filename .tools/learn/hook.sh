#!/bin/sh
# Claude Code hook launcher for learn.py. The pre-tool hook matters only for `git commit`, so every other shell call
# returns here without starting Python (about 280 ms a call on Windows), and so does a message with no "commit". Usage: hook.sh pre-tool|prompt <project root>
event="$1"
root="$2"
input=$(cat)
# Only a commit needs the pre-tool hook, and only a message about commits can state a commit rule.
[ -n "${HOI4_LEARN_EXTRACTING:-}" ] && exit 0
case "$event:$input" in
  pre-tool:*git*commit*|prompt:*[Cc]ommit*|stop:*) ;;
  *) exit 0 ;;
esac
here=$(dirname "$0")
printf '%s' "$input" | sh "$here/../py.sh" -B "$here/learn.py" --root "$root" hook "$event"
