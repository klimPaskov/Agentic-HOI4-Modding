#!/bin/sh
# Run the first Python on this machine that can run the kit's checks, with the given arguments.
#
#     sh .tools/py.sh .tools/check.py quick
#
# The Claude Code hooks in .claude/settings.json and the optional Git hook use it, because the interpreter has a
# different name on each machine (python3, python, or the Windows py launcher), and Windows can have Microsoft Store
# placeholders that only print an install hint.
#
# A candidate passes when it is Python 3.9 or newer and finds the kit's packages (Pillow, numpy, scipy, openpyxl).
# The candidates are tried in order and the first that passes runs: the mod's own .tools/.venv, then named versions
# (py -3.13 and down, python3.13 and down), then python3 and python, and the bare `py -3` last, because it picks
# the newest Python, which may have no packages. The first found is never taken just because it is first.
# When none passes, the first Python 3.9 or newer still runs (so `check.py setup` can install the packages), and a
# message on stderr names what it lacks and the fix. Exits 127 with a message when no Python 3.9 or newer is found.

case "$0" in */*) dir=${0%/*} ;; *) dir=. ;; esac
here=$(CDPATH= cd -- "$dir" && pwd)
version='import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)'
packages='import importlib.util, sys; missing = [m for m in ("PIL", "numpy", "scipy", "openpyxl") if importlib.util.find_spec(m) is None]; print(" ".join(missing)); sys.exit(1 if missing else 0)'

if [ "${OS:-}" = "Windows_NT" ]; then
  candidates="$here/.venv/Scripts/python.exe|py:-3.13|py:-3.12|py:-3.11|py:-3.10|python3.13|python3.12|python3.11|python3|python|py:-3"
else
  candidates="$here/.venv/bin/python|python3.13|python3.12|python3.11|python3.10|python3|python|py:-3"
fi

fallback=""
skipped=""
old_ifs=$IFS
IFS='|'
for candidate in $candidates; do
  IFS=$old_ifs
  case "$candidate" in
    py:*) program=py; flag=${candidate#py:} ;;
    *) program=$candidate; flag="" ;;
  esac
  IFS='|'
  case "$program" in
    /*|?:*) [ -x "$program" ] || continue ;;
    *) command -v "$program" >/dev/null 2>&1 || continue ;;
  esac
  # $flag is empty or one word (-3.13), so it is passed unquoted to drop it when empty.
  "$program" $flag -c "$version" >/dev/null 2>&1 || continue
  if missing=$("$program" $flag -c "$packages" 2>/dev/null); then
    IFS=$old_ifs
    exec "$program" $flag "$@"
  fi
  [ -z "$fallback" ] && fallback="$program|$flag"
  skipped="$skipped $program $flag (missing: $missing);"
done
IFS=$old_ifs

if [ -n "$fallback" ]; then
  program=${fallback%%|*}
  flag=${fallback#*|}
  echo "py.sh: no Python here has the kit's packages, so $program $flag runs without them:$skipped fix: run \`$program $flag -B .tools/check.py setup\` (it installs them), or \`$program $flag -m pip install -r .tools/requirements.txt\`." >&2
  exec "$program" $flag "$@"
fi
echo "No Python 3.9 or newer was found (tried the mod's .tools/.venv, py, python3.x, python3 and python). Install Python 3.13, then rerun: python $*" >&2
exit 127
