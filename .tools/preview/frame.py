#!/usr/bin/env python3
"""The shared frame of the preview gallery's pages.

Every page in `.hoi4-agent/previews/` (the preview gallery `index.html`, the prototype pages and the
image batch page) is a static file written by a kit script and opened from disk. A page cannot write
files or fetch data at runtime, so each script embeds its data in the page it writes.

`page()` writes the head, the shared style and a header whose tab bar links every page of `TABS`
whose file exists in the store. A new page kind adds one entry to `TABS` and calls `page()`.
"""

from __future__ import annotations

import html
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

# (file in the store, tab label). Order is the order of the tab bar.
TABS: List[Tuple[str, str]] = [
	("index.html", "Previews"),
	("prototypes.html", "Prototypes"),
	("imagegen.html", "Image batches"),
]

STYLE = """
body{font:15px/1.45 system-ui,sans-serif;margin:0;background:#15181d;color:#e8e6e1}
header{padding:16px 24px;border-bottom:1px solid #333;position:sticky;top:0;background:#15181d;z-index:2}
h1{font-size:20px;margin:0 0 8px}h2{font-size:17px;margin:28px 24px 8px}
nav.tabs{display:flex;gap:4px;margin:0 0 10px;font-size:14px}
nav.tabs a{padding:4px 12px;border-radius:6px;color:#cfd6df;text-decoration:none;border:1px solid transparent}
nav.tabs a:hover{border-color:#444}nav.tabs a.on{background:#2a3038;color:#fff;border-color:#4a525c}
.filters button{margin:0 6px 6px 0;padding:4px 10px;border-radius:14px;border:1px solid #555;background:#222;color:#eee;cursor:pointer}
.filters button.on{background:#e8e6e1;color:#15181d}
.legend span{margin-right:14px;font-size:13px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(360px,1fr));gap:16px;padding:0 24px}
.card{background:#1e2228;border:1px solid #333;border-radius:8px;overflow:hidden}
.card img{width:100%;max-height:520px;object-fit:contain;display:block;background:#0c0d10;cursor:zoom-in}
a{color:#8cc8ff}
.card .body{padding:10px 12px}.kind{display:inline-block;font-weight:700;font-size:12px;padding:2px 8px;border-radius:4px;color:#fff}
.concept{background:#965ac8}.generated{background:#2882a0}.rendered{background:#c88c1e}.in-game{background:#28964a}
.status{float:right;font-size:12px;opacity:.85}.meta{font-size:12px;opacity:.7;margin-top:4px}
ul.expect{margin:6px 0 0;padding-left:0;list-style:none}.mark{display:inline-block;width:1.2em;font-weight:700}
li.ok .mark{color:#6c6}li.no .mark{color:#e66}li.open .mark{color:#aaa}.card.superseded{opacity:.6}.fixed{font-size:13px;margin-top:6px;color:#8cc8ff}.note{opacity:.75}.fb{font-size:13px;border-left:3px solid #555;padding-left:8px;margin-top:6px}
.review{font-size:13px;margin-top:8px;font-weight:600}.compare{font-size:13px;margin-top:6px}.compare img.before{width:45%;max-height:200px;margin-top:4px;opacity:.9}.ingame{margin:0 24px;font-size:13px;opacity:.85}
#zoom{display:none;position:fixed;inset:0;background:#000d;z-index:9;overflow:auto;align-items:flex-start;justify-content:center;cursor:zoom-out}
#zoom img{max-width:none;margin:2vh auto}#empty{display:none;margin:28px 24px}
"""

# Kind filters and the zoom overlay. Both tolerate a page without filters or cards.
SCRIPT = """
const buttons=[...document.querySelectorAll('.filters button')];
buttons.forEach(b=>b.onclick=()=>{buttons.forEach(x=>x.classList.remove('on'));b.classList.add('on');
document.querySelectorAll('.card').forEach(c=>{c.style.display=(b.dataset.kind==='all'||c.dataset.kind===b.dataset.kind)?'':'none'});
let any=false;document.querySelectorAll('section.subject').forEach(s=>{const v=[...s.querySelectorAll('.card')].some(c=>c.style.display!=='none');s.style.display=v?'':'none';any=any||v});
document.getElementById('empty').style.display=any?'none':'block'});
const zoom=document.getElementById('zoom');if(zoom){document.querySelectorAll('.card img').forEach(i=>i.onclick=()=>{zoom.firstChild.src=i.src;zoom.firstChild.style.maxWidth=(i.naturalWidth>innerWidth*0.96?'none':'96vw');zoom.style.display='flex';zoom.scrollTo(0,0)});
zoom.onclick=()=>zoom.style.display='none';}
"""


def tab_bar(store: Optional[Path], active: str, prefix: str = "") -> str:
	"""The tab bar: every tab whose page exists in `store`, plus the active one. `prefix` reaches the store root from a subfolder page."""
	links = []
	for name, label in TABS:
		if name != active and (store is None or not (store / name).is_file()):
			continue
		state = " class='on' aria-current='page'" if name == active else ""
		links.append(f"<a href='{html.escape(prefix + name)}'{state}>{html.escape(label)}</a>")
	# A page in a subfolder (a prototype) always shows the bar, so there is a way back to its gallery tab.
	return f"<nav class='tabs'>{''.join(links)}</nav>" if len(links) > 1 or prefix else ""


def page(title: str, active: str, body: str, *, store: Optional[Path] = None, header: str = "",
		extra_style: str = "", script: str = SCRIPT, prefix: str = "", heading: Optional[str] = None,
		head_extra: Sequence[str] = (), extra_script: str = "") -> str:
	"""One page of the gallery frame. `header` is placed under the heading (filters, legend, controls).

	`script` replaces the frame's script; `extra_script` runs after it, for a page that keeps the frame's filters and zoom."""
	script = script + ("\n" + extra_script if extra_script else "")
	return (
		"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
		"<meta name='viewport' content='width=device-width,initial-scale=1'>"
		f"<title>{html.escape(title)}</title><style>{STYLE}{extra_style}</style>{''.join(head_extra)}</head><body>"
		f"<header>{tab_bar(store, active, prefix)}<h1>{html.escape(heading if heading is not None else title)}</h1>{header}</header>"
		f"{body}<script>{script}</script></body></html>\n"
	)
