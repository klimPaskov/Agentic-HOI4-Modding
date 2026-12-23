#!/bin/sh
# Claude Code hook launcher for news.py, run after every step, at every message and at a session start. A step where no
# watched file changed returns here without starting Python. Usage: news.sh start|step <project root>
input=$(cat)
# A helper of a chat hears nothing: its chat does.
case "$input" in *'"agent_id"'*) exit 0 ;; esac
session=${input#*'"session_id"'}
[ "$session" = "$input" ] && exit 0
session=${session#*'"'}
session=${session%%'"'*}
case "$session" in ''|*[!A-Za-z0-9_-]*) exit 0 ;; esac
home=${HOI4_AGENT_HOME:-${USERPROFILE:-$HOME}/.hoi4-agent}
seen="$home/news/$session.json"
if [ "$1" = step ] && [ -f "$seen" ]; then
  changed=""
  for file in "$home/user.md" "$2/docs/mod/lessons.md" "$2/.hoi4-agent/learning/user-outbox.md" "$2/docs/plans/requests.md"; do
    if [ -e "$file" ] && ! [ "$file" -ot "$seen" ]; then changed=1; fi
  done
  [ -n "$changed" ] || exit 0
fi
case "$0" in */*) here=${0%/*} ;; *) here=. ;; esac
printf '%s' "$input" | sh "$here/../py.sh" -B "$here/news.py" "$1" "$2" 2>/dev/null
exit 0
