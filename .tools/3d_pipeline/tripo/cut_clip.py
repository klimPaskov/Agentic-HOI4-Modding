"""Cut a made clip to the window where it moves (lib/cut_clip.py). No Blender.

    py -3.13 -B .tools/3d_pipeline/tripo/cut_clip.py <rigged.glb> --out <out.glb> --clip "<first words>" [--start S] [--end E]

Use it on a made strike (or any made clip) that stands still before and after its motion, before the intake: `tripo/clip_check.py` and the
designer sheets then judge a clip in which the strike takes most of the time. Without `--start` and `--end` the window is the clip's motion
less the ready pose's own small motion, with 0.3 s before it and 0.5 s after it.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional, Sequence

PIPELINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PIPELINE))

from lib import cut_clip as C


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--clip", required=True, help="clip name or its first words")
    parser.add_argument("--start", type=float)
    parser.add_argument("--end", type=float)
    args = parser.parse_args(argv)
    try:
        report = C.cut(args.source, args.out, args.clip, args.start, args.end)
    except (ValueError, OSError) as error:
        print(f"cut clip: refused: {error}")
        return 2
    if report["cut"]:
        print(f"cut clip: {report['clip']}: {report['from_seconds']} s cut to {report['start']} to {report['end']} s ({report['to_seconds']} s)")
    else:
        print(f"cut clip: {report['clip']} moves throughout, kept whole ({report['duration']} s)")
        if args.out != args.source:
            args.out.write_bytes(args.source.read_bytes())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
