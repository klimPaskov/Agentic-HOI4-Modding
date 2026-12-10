#!/usr/bin/env python3
"""A local review page for hoi4-imagegen batches, the second tab of the preview gallery.

hoi4-imagegen keeps one manifest per batch in `.hoi4-imagegen/batches/<batch>.json` (schema 1): per asset the candidates it
made, their status, the vanilla pictures to compare with, the pick and the regenerations. This command reads those manifests and
writes `.hoi4-agent/previews/imagegen.html` at the mod root, one section per batch and one block per asset, each candidate
beside the vanilla references at native size and enlarged. Nothing serves the page and a page cannot write files, so it is
generated here with the data in it and opened as a file. Run it from the mod root:

	python -B .tools/preview/imagegen_page.py --batch <name>      add or refresh one batch (other batches already on the page stay)
	python -B .tools/preview/imagegen_page.py --all               every batch in .hoi4-imagegen/batches/

The user picks a candidate or asks for a regeneration with a reason, types their name once, and the page builds the picks JSON
with Copy and Download. The file belongs at `.hoi4-imagegen/batches/<batch>.picks.json`. The agent then calls
`hoi4.image_batch {batch, apply_picks: true}`. Vanilla pictures from outside the mod are copied into the store, so every
picture on the page is a path relative to the store. Exit status: 0 page written, 1 refused, 2 bad input.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
import frame
import preview

PAGE = "imagegen.html"
BATCH_DIR = ".hoi4-imagegen/batches"
COPIES = "imagegen"
SCHEMAS = (1,)
STATUSES = ("generated", "processed", "validated", "failed_validation", "approved", "rejected", "installed")
STATUS_TEXT = {"failed_validation": "failed validation"}
SHOWABLE = (".png", ".jpg", ".jpeg", ".webp", ".gif")
CONVERTIBLE = SHOWABLE + (".dds", ".tga")
BATCH_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class Refused(Exception):
	"""A request the page cannot honour; the message says what to do instead."""


EXTRA_STYLE = """
.vanilla{background:#6a6f78}.refcard{border-style:dashed}
.batch{margin:0 0 36px}.batch>h2.title{font-size:19px;margin:24px 24px 6px}
.panel{margin:0 24px 8px;padding:10px 14px;background:#1e2228;border:1px solid #333;border-radius:8px;font-size:13px}
.panel button,.regen button,.pickrow button{padding:4px 12px;border-radius:6px;border:1px solid #666;background:#2a3038;color:#eee;cursor:pointer;margin-right:6px}
.panel button:disabled{opacity:.4;cursor:default}.panel .count{margin:0 12px 0 6px;opacity:.85}
.panel textarea{display:block;width:100%;box-sizing:border-box;height:90px;margin-top:8px;background:#0c0d10;color:#cfd;border:1px solid #333;font:12px monospace}
.panel .problems{margin-top:6px;color:#f0a060}.panel code{background:#0c0d10;padding:1px 5px;border-radius:3px}
.who{margin-left:10px;font-size:13px}.who input{background:#0c0d10;color:#eee;border:1px solid #555;border-radius:4px;padding:3px 6px;width:150px}
.batch.error .msg{margin:12px 24px;padding:10px 14px;border:1px solid #a44;border-radius:8px;background:#2a1a1a}
.card.chosen{border-color:#e8e6e1;box-shadow:0 0 0 2px #e8e6e1}.card.chosen .pickrow button.pick{background:#e8e6e1;color:#15181d}
.st{float:right;font-size:12px;padding:1px 8px;border-radius:10px;background:#333}
.st-generated .st,.st-processed .st{background:#3a4a5a}.st-validated .st,.st-approved .st,.st-installed .st{background:#245a35}
.st-failed_validation .st,.st-rejected .st{background:#6a2a2a}
.natrow{display:flex;flex-wrap:wrap;gap:6px 22px;align-items:flex-end;margin:6px 24px 14px;padding:10px 14px;background:#1e2228;border:1px solid #333;border-radius:8px}
.natrow figure{margin:0;font-size:12px}.natrow figcaption{margin-top:4px;opacity:.8;max-width:220px}.natrow figcaption small{opacity:.8}
.natrow .lead{flex-basis:100%;font-size:12px;opacity:.7;margin-bottom:2px}
img.nat{display:block;max-width:none;image-rendering:pixelated;cursor:zoom-in;border:1px solid #444;background:#0c0d10}
.natrow figure.ref img.nat{border-style:dashed}
.panel textarea.out{display:none}.panel textarea.out.has{display:block}
.card img{max-height:380px}
ul.find{margin:6px 0 0;padding-left:18px;font-size:13px;color:#f0a060}
.regen{margin:10px 24px 0;font-size:13px}.regen input.reason{width:min(420px,60vw);background:#0c0d10;color:#eee;border:1px solid #555;border-radius:4px;padding:3px 6px}
.regen select{background:#0c0d10;color:#eee;border:1px solid #555;border-radius:4px;padding:3px}
.regen.on button.regen-btn{background:#e8e6e1;color:#15181d}.choice{margin:6px 24px 0;font-size:13px;opacity:.9}
.history{margin:6px 24px 0;font-size:12px;opacity:.75}.pickrow{margin-top:8px}
section.subject{margin-bottom:22px}section.subject h2 small{font-weight:400;opacity:.7}
"""

# Runs after the shared filter and zoom script, inside the same <script> element.
SCRIPT = """
const who=document.getElementById('picker');
try{who.value=localStorage.getItem('imagegen-picker')||''}catch(e){}
const choices={};
function sync(){
  document.querySelectorAll('.batch[data-batch]').forEach(batch=>{
    const name=batch.dataset.batch,mine=choices[name]||{},picker=who.value.trim(),entries=[],problems=[];
    batch.querySelectorAll('section.subject').forEach(sec=>{
      const asset=sec.dataset.asset,c=mine[asset];
      sec.querySelectorAll('.card.cand').forEach(card=>{
        const on=!!c&&c.action==='pick'&&c.cand===card.dataset.cand;
        card.classList.toggle('chosen',on);card.querySelector('button.pick').textContent=on?'Picked (click to undo)':'Pick this one';
      });
      const regen=sec.querySelector('.regen'),on=!!c&&c.action==='regenerate';
      regen.classList.toggle('on',on);regen.querySelector('button.regen-btn').textContent=on?'Regenerate chosen (click to undo)':'Regenerate';
      const line=sec.querySelector('.choice');
      if(!c){line.textContent='Nothing chosen for this asset yet.';return}
      if(c.action==='pick'){line.textContent='Your choice: pick '+c.cand+'.';entries.push({asset_id:asset,candidate_id:c.cand,action:'pick',picker:picker})}
      else{
        const reason=regen.querySelector('.reason').value.trim(),which=regen.querySelector('.which').value;
        line.textContent='Your choice: regenerate'+(which?' (replacing '+which+')':'')+'.';
        if(!reason)problems.push(asset+': a regenerate needs a reason.');
        const e={asset_id:asset,candidate_id:which||null,action:'regenerate',reason:reason,picker:picker};entries.push(e);
      }
    });
    if(entries.length&&!picker)problems.push('Type your name in the Picker field at the top, once.');
    const out=batch.querySelector('textarea.out'),ready=entries.length>0&&!problems.length;
    out.value=entries.length?JSON.stringify(entries,null,2)+'\\n':'';out.classList.toggle('has',entries.length>0);
    batch.querySelector('.count').textContent=entries.length?entries.length+' choice'+(entries.length===1?'':'s'):'no choices yet';
    batch.querySelector('.problems').textContent=problems.join(' ');
    batch.querySelectorAll('.panel button').forEach(b=>b.disabled=!ready);
  });
}
function choose(batch,asset,c){
  const mine=choices[batch]=choices[batch]||{},now=mine[asset];
  if(now&&now.action===c.action&&now.cand===c.cand)delete mine[asset];else mine[asset]=c;sync();
}
document.querySelectorAll('.batch[data-batch]').forEach(batch=>{
  const name=batch.dataset.batch;
  batch.querySelectorAll('button.pick').forEach(b=>b.onclick=()=>choose(name,b.closest('section').dataset.asset,{action:'pick',cand:b.closest('.card').dataset.cand}));
  batch.querySelectorAll('button.regen-btn').forEach(b=>b.onclick=()=>choose(name,b.closest('section').dataset.asset,{action:'regenerate',cand:null}));
  batch.querySelectorAll('.regen input,.regen select').forEach(i=>i.oninput=sync);
  batch.querySelector('button.copy').onclick=()=>{
    const out=batch.querySelector('textarea.out');out.select();
    (navigator.clipboard?navigator.clipboard.writeText(out.value):Promise.reject()).catch(()=>document.execCommand('copy'));
    batch.querySelector('.count').textContent='copied';setTimeout(sync,1500);
  };
  batch.querySelector('button.download').onclick=()=>{
    const blob=new Blob([batch.querySelector('textarea.out').value],{type:'application/json'}),a=document.createElement('a');
    a.href=URL.createObjectURL(blob);a.download=name+'.picks.json';document.body.appendChild(a);a.click();a.remove();
  };
});
who.oninput=()=>{try{localStorage.setItem('imagegen-picker',who.value)}catch(e){}sync()};
document.querySelectorAll('img.nat').forEach(i=>{
  const show=()=>{i.parentNode.querySelector('small').textContent=i.naturalWidth+' x '+i.naturalHeight+' px'};
  if(i.complete)show();else i.addEventListener('load',show);
  i.onclick=()=>{zoom.firstChild.src=i.src;zoom.firstChild.style.maxWidth=(i.naturalWidth>innerWidth*0.96?'none':'96vw');zoom.style.display='flex';zoom.scrollTo(0,0)};
});
function refresh(){
  document.querySelectorAll('.card.refcard').forEach(c=>c.style.display='');
  let any=false;
  document.querySelectorAll('section.subject').forEach(s=>{
    const v=[...s.querySelectorAll('.card.cand')].some(c=>c.style.display!=='none');s.style.display=v?'':'none';any=any||v});
  document.getElementById('empty').style.display=any?'none':'block';
}
buttons.forEach(b=>b.addEventListener('click',refresh));
sync();
"""


def valid_name(name: str) -> bool:
	return bool(BATCH_NAME.match(name)) and not name.endswith(".picks")


def manifest_path(root: Path, name: str) -> Path:
	return root / BATCH_DIR / f"{name}.json"


def batch_names(root: Path) -> List[str]:
	folder = root / BATCH_DIR
	if not folder.is_dir():
		return []
	return sorted(path.stem for path in folder.glob("*.json") if not path.name.endswith(".picks.json") and valid_name(path.stem))


def read_manifest(root: Path, name: str) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
	"""The manifest and no error, or no manifest and a sentence that the page shows in its place."""
	path = manifest_path(root, name)
	try:
		data = json.loads(path.read_text(encoding="utf-8"))
	except OSError as error:
		return None, f"Cannot read {BATCH_DIR}/{name}.json: {error.strerror or error}."
	except ValueError as error:
		return None, f"{BATCH_DIR}/{name}.json is not valid JSON: {error}."
	if not isinstance(data, dict):
		return None, f"{BATCH_DIR}/{name}.json does not hold a manifest object."
	if data.get("schema") not in SCHEMAS:
		return None, (f"{BATCH_DIR}/{name}.json has schema {json.dumps(data.get('schema'))}, and this page reads schema "
			f"{', '.join(str(number) for number in SCHEMAS)}. Update the kit's preview tools or regenerate the batch with a matching hoi4-imagegen.")
	if not isinstance(data.get("items"), list):
		return None, f"{BATCH_DIR}/{name}.json has no items list."
	return data, None


class Pictures:
	"""Turns a manifest path into a `src` relative to the store, copying what lies outside the mod."""

	def __init__(self, root: Path, store: Path, batch: str) -> None:
		self.root = root.resolve()
		self.store = store.resolve()
		self.batch = batch

	def src(self, value: Any, key: str) -> Tuple[Optional[str], str]:
		"""(src, note). No src means the picture cannot be shown, and the note says why."""
		if not isinstance(value, str) or not value:
			return None, "no path"
		path = Path(value)
		if not path.is_absolute():
			path = self.root / path
		path = path.resolve()
		if not path.is_file():
			return None, f"file missing: {value}"
		suffix = path.suffix.lower()
		if suffix not in CONVERTIBLE:
			return None, f"not a picture file: {path.name}"
		inside = self.root in path.parents
		if inside and suffix in SHOWABLE:
			return quote(os.path.relpath(path, self.store).replace(os.sep, "/"), safe="/._-~"), ""
		folder = self.store / COPIES / self.batch
		folder.mkdir(parents=True, exist_ok=True)
		safe = re.sub(r"[^A-Za-z0-9_.-]", "_", key)
		if suffix in SHOWABLE:
			target = folder / f"{safe}{suffix}"
			shutil.copyfile(path, target)
		else:
			target = folder / f"{safe}.png"
			try:
				from PIL import Image
				with Image.open(path) as image:
					image.convert("RGBA").save(target)
			except Exception as error:  # noqa: BLE001 - a picture the browser cannot show is a note, never a crash
				return None, f"cannot show {path.name} ({type(error).__name__}); install Pillow or give a PNG"
		return quote(f"{COPIES}/{self.batch}/{target.name}", safe="/._-~"), ""


def text(value: Any) -> str:
	return html.escape("" if value is None else str(value))


def native_figure(src: str, label: str, css: str) -> str:
	return (f"<figure class='{css}'><img class='nat' loading='lazy' src='{src}' alt='{text(label)}'>"
		f"<figcaption>{text(label)} <small></small></figcaption></figure>")


def missing_card(css: str, label: str, title: str, note: str) -> str:
	return (f"<div class='card {css}' data-kind='x'><div class='body'><span class='kind vanilla'>{text(label)}</span>"
		f"<div><b>{text(title)}</b></div><div class='meta'>Cannot show: {text(note)}</div></div></div>")


def reference_card(src: Optional[str], note: str, number: int, count: int, asset: str) -> str:
	title = f"Vanilla {number} of {count}" if count > 1 else "Vanilla reference"
	if src is None:
		return missing_card("refcard", "VANILLA", title, note)
	return (f"<div class='card refcard' data-kind='ref'><img loading='lazy' src='{src}' alt='vanilla reference of {text(asset)}'>"
		f"<div class='body'><span class='kind vanilla'>VANILLA</span><div><b>{text(title)}</b></div>"
		f"<div class='meta'>The base game's picture of the same kind. Judge the candidate beside it.</div></div></div>")


def candidate_card(candidate: Dict[str, Any], src: Optional[str], note: str, picked: bool) -> str:
	"""One generated candidate: its picture, status, findings and the pick button. Mirrors `preview.card`."""
	cid = candidate.get("candidate_id")
	status = str(candidate.get("status") or "generated")
	label = preview.KINDS["generated"][0]
	findings = "".join(f"<li>{text(code)}</li>" for code in candidate.get("findings") or [])
	findings = f"<ul class='find'>{findings}</ul>" if findings else ""
	processed = f" <span class='note'>processed as {text(candidate['processed_id'])}</span>" if candidate.get("processed_id") else ""
	kept = " <b>(picked in the manifest)</b>" if picked else ""
	picture = (f"<img loading='lazy' src='{src}' alt='candidate {text(cid)}'>" if src else "")
	meta = f"<div class='meta'>{text(note)}</div>" if note else ""
	return (
		f"<div class='card cand st-{text(status)}' data-kind='{text(status)}' data-cand='{text(cid)}'>{picture}"
		f"<div class='body'><span class='kind generated'>{label}</span><span class='st'>{text(STATUS_TEXT.get(status, status))}</span>"
		f"<div><b>{text(cid)}</b>{processed}{kept}</div>{findings}{meta}"
		f"<div class='meta'>made {text(candidate.get('made_at'))}</div>"
		f"<div class='pickrow'><button class='pick' type='button'>Pick this one</button></div></div></div>"
	)


def item_section(batch: str, item: Dict[str, Any], pictures: Pictures, number: int) -> str:
	asset = str(item.get("asset_id") or f"item-{number}")
	candidates = [c for c in item.get("candidates") or [] if isinstance(c, dict)]
	references = [r for r in item.get("vanilla_references") or [] if isinstance(r, str)]
	shown = [pictures.src(path, f"{asset}-vanilla{index}") for index, path in enumerate(references, 1)]
	cards = [reference_card(src, note, index, len(references), asset) for index, (src, note) in enumerate(shown, 1)]
	natives = [native_figure(src, f"Vanilla {index}", "ref") for index, (src, _) in enumerate(shown, 1) if src]
	if not references:
		cards.append(missing_card("refcard", "VANILLA", "No vanilla reference", "the manifest lists none for this asset"))
	for index, candidate in enumerate(candidates, 1):
		src, note = pictures.src(candidate.get("png"), f"{asset}-{candidate.get('candidate_id') or index}")
		cards.append(candidate_card(candidate, src, note, item.get("picked") is not None and item.get("picked") == candidate.get("candidate_id")))
		if src:
			natives.append(native_figure(src, str(candidate.get("candidate_id") or f"candidate {index}"), "cand"))
	if not candidates:
		cards.append("<div class='card cand' data-kind='generated'><div class='body'>No candidates yet.</div></div>")
	options = "<option value=''>replaces: no candidate in particular</option>" + "".join(
		f"<option value='{text(c.get('candidate_id'))}'>replaces {text(c.get('candidate_id'))}</option>" for c in candidates)
	history = "".join(
		f"<div>Regenerated: replaced {text(r.get('replaced'))}, {text(r.get('reason'))} ({text(r.get('at'))})</div>"
		for r in item.get("regenerations") or [] if isinstance(r, dict))
	history = f"<div class='history'>{history}</div>" if history else ""
	picked = item.get("picked")
	state = f"Picked in the manifest: {text(picked)}." if picked else "No candidate picked in the manifest yet."
	return (
		f"<section class='subject' data-asset='{text(asset)}'><h2>{text(asset)} <small>({text(item.get('family'))}, {text(item.get('canvas'))})</small></h2>"
		f"<p class='ingame'>{text(item.get('brief'))}</p><p class='ingame'>{state}</p>{history}"
		f"<div class='natrow'><div class='lead'>Native size, side by side (click a picture to enlarge)</div>{''.join(natives)}</div>"
		f"<div class='grid'>{''.join(cards)}</div><div class='choice'></div>"
		f"<div class='regen'><select class='which'>{options}</select> <input class='reason' type='text' placeholder='Why regenerate? (required)'> "
		f"<button class='regen-btn' type='button'>Regenerate</button></div></section>"
	)


def panel(name: str) -> str:
	path = f"{BATCH_DIR}/{name}.picks.json"
	call = json.dumps({"batch": name, "apply_picks": True})
	return (
		f"<div class='panel'><b>Your choices for {text(name)}</b><span class='count'>no choices yet</span>"
		f"<button class='copy' type='button' disabled>Copy picks JSON</button>"
		f"<button class='download' type='button' disabled>Download {text(name)}.picks.json</button>"
		f"<div class='meta'>Save the file as <code>{text(path)}</code> in the mod root, then the agent calls "
		f"<code>hoi4.image_batch {text(call)}</code>.</div><div class='problems'></div>"
		f"<textarea class='out' readonly aria-label='picks JSON'></textarea></div>"
	)


def batch_section(root: Path, store: Path, name: str) -> Tuple[str, List[str]]:
	"""The section of one batch and the statuses its candidates have."""
	data, error = read_manifest(root, name)
	if data is None:
		return f"<div class='batch error'><h2 class='title'>{text(name)}</h2><div class='msg'>{text(error)}</div></div>", []
	pictures = Pictures(root, store, name)
	items = [item for item in data["items"] if isinstance(item, dict)]
	statuses = [str(c.get("status") or "generated") for item in items for c in item.get("candidates") or [] if isinstance(c, dict)]
	sections = "".join(item_section(name, item, pictures, number) for number, item in enumerate(items, 1))
	updated = f" <small>(updated {text(data.get('updated'))})</small>" if data.get("updated") else ""
	return (f"<div class='batch' data-batch='{text(name)}'><h2 class='title'>{text(name)}{updated}</h2>{panel(name)}"
		f"{sections or '<p class=ingame>This batch has no items yet.</p>'}</div>"), statuses


def write_page(root: Path, names: Sequence[str]) -> Path:
	store = preview.ensure_store(root)
	sections, seen = [], []
	for name in names:
		section, statuses = batch_section(root, store, name)
		sections.append(section)
		seen.extend(statuses)
	extra = sorted({status for status in seen if status not in STATUSES})
	filters = "<button class='on' data-kind='all'>All</button>" + "".join(
		f"<button data-kind='{text(status)}'>{text(STATUS_TEXT.get(status, status)).title()}</button>" for status in (*STATUSES, *extra))
	legend = f"<span><span class='kind generated'>{preview.KINDS['generated'][0]}</span> {text(preview.KINDS['generated'][1])}</span>" \
		"<span><span class='kind vanilla'>VANILLA</span> the base game's picture to compare with</span>"
	header = (f"<div class='filters'>{filters}"
		"<span class='who'><label>Picker <input id='picker' type='text' placeholder='your name' autocomplete='name'></label></span></div>"
		f"<div class='legend'>{legend}</div>")
	body = (
		f"{''.join(sections) or '<p class=ingame>No image batches yet. hoi4-imagegen writes them to ' + BATCH_DIR + '.</p>'}"
		"<p id='empty'>No candidate with this status.</p><div id='zoom'><img alt=''></div>"
	)
	target = store / PAGE
	target.write_text(frame.page("Image batches", PAGE, body, store=store, header=header, extra_style=EXTRA_STYLE,
		script=frame.SCRIPT + SCRIPT), encoding="utf-8", newline="\n")
	listing = store / COPIES
	listing.mkdir(parents=True, exist_ok=True)
	(listing / "batches.json").write_text(json.dumps(list(names)) + "\n", encoding="utf-8", newline="\n")
	return target


def known_on_page(store: Path) -> List[str]:
	try:
		names = json.loads((store / COPIES / "batches.json").read_text(encoding="utf-8"))
	except (OSError, ValueError):
		return []
	return [name for name in names if isinstance(name, str) and valid_name(name)] if isinstance(names, list) else []


def parser() -> argparse.ArgumentParser:
	main = argparse.ArgumentParser(description="Write the image batch review page of the preview gallery.")
	main.add_argument("--root", default=".", help="mod root (default: current folder)")
	choice = main.add_mutually_exclusive_group(required=True)
	choice.add_argument("--batch", help="the batch to add or refresh, by name; batches already on the page stay")
	choice.add_argument("--all", action="store_true", help="every batch in .hoi4-imagegen/batches/")
	return main


def main(argv: Optional[Sequence[str]] = None) -> int:
	args = parser().parse_args(argv)
	root = Path(args.root).resolve()
	try:
		if args.all:
			names = batch_names(root)
		else:
			if not valid_name(args.batch):
				raise Refused(f"{args.batch!r} is not a batch name (letters, digits, dot, dash and underscore)")
			if not manifest_path(root, args.batch).is_file():
				raise Refused(f"no manifest at {BATCH_DIR}/{args.batch}.json under {root}. Run this from the mod root after hoi4.image_batch made the batch")
			names = sorted({*known_on_page(preview.store_root(root)), args.batch})
			names = [name for name in names if name == args.batch or manifest_path(root, name).is_file()]
		target = write_page(root, names)
	except Refused as refusal:
		print(f"refused: {refusal}", file=sys.stderr)
		return 1
	except OSError as error:
		print(f"error: {error}", file=sys.stderr)
		return 2
	print(f"{target} ({len(names)} batch{'es' if len(names) != 1 else ''})")
	return 0


if __name__ == "__main__":
	sys.exit(main())
