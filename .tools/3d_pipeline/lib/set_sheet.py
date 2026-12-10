"""One PNG for a set of units (`batch_run.py`): a row per unit with its preview, size against vanilla, palette swatch, facing, findings and run status."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from PIL import Image, ImageDraw, ImageFont

from .set_check import UnitFacts

ROW_H, PREVIEW_W, WIDTH, HEAD_H = 150, 200, 1500, 34
COLUMNS = (("preview", 0), ("unit", 210), ("size on the map / vanilla", 430), ("palette", 700), ("facing", 810), ("findings", 1010), ("run", 1330))
INK, MUTED, BACK, ALT = (235, 235, 235), (160, 160, 160), (30, 30, 34), (38, 38, 43)
SEVERITY = {"error": (255, 110, 100), "warning": (240, 190, 80)}
REVIEW_NAMES = ("preview", "game", "sheet")


@dataclass
class Row:
    facts: UnitFacts
    findings: List[dict]
    run: Dict[str, object]
    preview: Optional[Path] = None


def find_preview(folder: Optional[Path]) -> Optional[Path]:
    """A unit's own review picture beside its game files: a `review` sheet, else a reference picture. Skips `previous*` folders."""

    if folder is None or not Path(folder).is_dir():
        return None
    roots = [Path(folder)] + ([Path(folder).parent] if Path(folder).name in ("game_files", "unit_files") else [])
    for sub in ("review", "reference", "ref"):
        for root in roots:
            pictures = sorted(p for p in (root / sub).rglob("*.png") if "previous" not in str(p)) if (root / sub).is_dir() else []
            named = [p for p in pictures if any(n in p.name.lower() for n in REVIEW_NAMES)]
            if named or pictures:
                return (named or pictures)[0]
    return None


def _font(size: int) -> ImageFont.ImageFont:
    for name in ("arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def _wrap(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, width: int) -> List[str]:
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=font) > width and line:
            lines.append(line)
            line = word
        else:
            line = trial
    return lines + ([line] if line else [])


def _text(draw: ImageDraw.ImageDraw, xy: Tuple[int, int], text: str, font: ImageFont.ImageFont, width: int, fill=INK, limit: int = 8) -> int:
    x, y = xy
    for line in _wrap(draw, text, font, width)[:limit]:
        draw.text((x, y), line, font=font, fill=fill)
        y += font.size + 3 if hasattr(font, "size") else 14
    return y


def _paste_preview(image: Image.Image, row: Row, top: int) -> None:
    if row.preview is None or not Path(row.preview).is_file():
        return
    with Image.open(row.preview) as picture:
        picture = picture.convert("RGB")
        picture.thumbnail((PREVIEW_W - 10, ROW_H - 10))
        image.paste(picture, (5, top + 5))


def _size_text(f: UnitFacts) -> str:
    if f.size is None:
        return "not measured"
    if not f.vanilla:
        return f"{f.size:.2f} ({f.size_label})\nvanilla: no number for {f.unit_type}"
    return f"{f.size:.2f} ({f.size_label})\nvanilla {f.vanilla['reference']:.2f}, range {f.vanilla['low']:.2f} to {f.vanilla['high']:.2f}\n{f.size / f.vanilla['reference']:.2f} times"


def _draw_row(image: Image.Image, draw: ImageDraw.ImageDraw, row: Row, top: int, index: int) -> None:
    f, font, small = row.facts, _font(15), _font(13)
    draw.rectangle((0, top, WIDTH, top + ROW_H), fill=ALT if index % 2 else BACK)
    _paste_preview(image, row, top)
    x = dict(COLUMNS)
    _text(draw, (x["unit"], top + 8), f"{f.name}\n{f.unit_type} ({f.kind})".replace("\n", " | "), font, 210)
    y = top + 8
    for line in _size_text(f).split("\n"):
        y = _text(draw, (x["size on the map / vanilla"], y), line, small, 265, MUTED if y > top + 8 else INK)
    if f.rgb is not None:
        draw.rectangle((x["palette"], top + 10, x["palette"] + 90, top + 70), fill=tuple(int(c * 255) for c in f.rgb), outline=INK)
        draw.text((x["palette"], top + 76), f"value {f.value:.2f}", font=small, fill=MUTED)
    else:
        draw.text((x["palette"], top + 10), "no diffuse", font=small, fill=MUTED)
    colour = SEVERITY["error"] if f.facing == "wrong" else INK
    _text(draw, (x["facing"], top + 8), f"{f.facing}: {f.facing_note}", small, 190, colour)
    y = top + 8
    for item in row.findings or [{"rule": "", "severity": "", "message": "no findings"}]:
        label = f"{item['rule']} {item['message']}".strip()
        y = _text(draw, (x["findings"], y), label, small, 310, SEVERITY.get(item["severity"], MUTED), 4) + 2
    run = row.run
    _text(draw, (x["run"], top + 8), (f"{run.get('state')}, {run.get('stage')}" if run.get("exit") is None else f"{run.get('state')}: exit {run.get('exit')}, {run.get('stage')}"), small, 160,
          SEVERITY["error"] if run.get("state") == "failed" else INK)


def write_sheet(rows: Sequence[Row], path: Path) -> Path:
    """Draw the sheet, one row per unit, to `path` (a PNG)."""

    image = Image.new("RGB", (WIDTH, HEAD_H + ROW_H * max(len(rows), 1)), BACK)
    draw = ImageDraw.Draw(image)
    for title, x in COLUMNS[1:]:
        draw.text((x, 8), title, font=_font(15), fill=MUTED)
    for index, row in enumerate(rows):
        top = HEAD_H + index * ROW_H
        if row.preview is None:
            row.preview = find_preview(Path(row.facts.extra["folder"]) if row.facts.extra.get("folder") else None)
        _draw_row(image, draw, row, top, index)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    image.save(path)
    return path
