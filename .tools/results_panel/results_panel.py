#!/usr/bin/env python3
"""Gather the finished results of a project and make the one page that shows them.

Run: python -B .tools/results_panel/results_panel.py <project folder>
The folder holds project.json and one file per result, results/<id>.json, so several chats can add results at the same time.
Writes <project folder>/out/ and prints what the chat does next. Needs Pillow, for the small previews.
The format is in the skill, a filled example in example/.
"""
import argparse
import datetime
import hashlib
import html
import json
import re
import shutil
import struct
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parent
PICTURES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"}
VIDEO = {".mp4", ".webm"}
# role: (default label, allowed files, how many at most). The first four stand side by side in this order.
ROLES = {
    "reference": ("Reference", PICTURES, 4), "before": ("Before", PICTURES, 1), "step": (None, PICTURES, 4), "result": ("Result", PICTURES | VIDEO, 4),
    "real-size": ("At real size", PICTURES, 4),  # drawn at twice its size, for sharp screens
    "icon": (None, PICTURES, 24), "sheet": (None, PICTURES, 12), "model": ("Model", {".glb"}, 1), "try": ("Try the prototype", {".html"}, 1),
}
ROW = ("reference", "before", "step", "result")
LIMITS = (32, 64, 256)  # MiB a file, MiB a call, files a call
VIEW, FULL = 1100, 3200  # the longest side on the page and in full screen


class Problems(Exception):
    def __init__(self, lines):
        super().__init__("\n".join(lines))
        self.lines = lines


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise Problems([f"cannot read {path}: {exc.strerror}"]) from exc
    except ValueError as exc:
        raise Problems([f"{path.name} is not valid JSON: {exc}"]) from exc


class Check:
    """Every fault lands in `bad`."""

    def __init__(self, folder):
        self.folder, self.bad = folder, []

    def text(self, obj, key, where, needed=False):
        value = obj.get(key)
        if value is None and not needed:
            return None
        if not isinstance(value, str) or not value.strip():
            self.bad.append(f'{where}: "{key}" is ' + ("missing" if value is None else "empty" if isinstance(value, str) else "not a text"))
            return None
        return value.strip()

    def unknown(self, obj, allowed, where):
        for key in obj:
            if key not in allowed:
                self.bad.append(f'{where}: unknown field "{key}" (allowed: {", ".join(sorted(allowed))})')

    def file(self, src, where, kind="picture", allowed=PICTURES):
        if not isinstance(src, str) or not src.strip():
            self.bad.append(f"{where}: a {kind} has no file name")
            return None
        file = (self.folder / src).resolve()
        if file.suffix.lower() not in allowed:
            self.bad.append(f"{where}: {kind} {src} is not one of {', '.join(sorted(allowed))}")
        elif not file.is_file():
            self.bad.append(f"{where}: {kind} not found: {src}")
        return file


def script_json(data):
    """JSON that is safe inside a <script>: no text in it can close the tag or open a comment."""
    out = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    for char in "<>&\u2028\u2029":
        out = out.replace(char, f"\\u{ord(char):04x}")
    return out


def glb_head(file):
    """The description at the start of a GLB file, or None. A file that is not there was reported already."""
    try:
        raw = file.read_bytes()
        size, kind = struct.unpack("<II", raw[12:20])
        return json.loads(raw[20:20 + size]) if raw[:4] == b"glTF" and kind == 0x4E4F534A else None
    except (AttributeError, OSError):
        return {}
    except (struct.error, ValueError):
        return None


def load(folder):
    """Read and check project.json and every result. Raises Problems with every fault found."""
    folder = Path(folder)
    raw, check = read_json(folder / "project.json"), Check(folder)
    if not isinstance(raw, dict):
        raise Problems(["project.json: the file must hold one object with a title"])
    check.unknown(raw, {"title", "text", "states"}, "project.json")
    project = {"title": check.text(raw, "title", "project.json", True), "items": []}
    if intro := check.text(raw, "text", "project.json"):
        project["text"] = intro
    states = raw.get("states")
    if states is not None and not (isinstance(states, dict) and states and all(isinstance(v, str) and v.strip() for v in states.values())):
        check.bad.append('project.json: "states" is an object of short names and the sentence each one shows')
        states = None
    files = sorted((folder / "results").glob("*.json"))
    if not files:
        check.bad.append("results/ holds no result yet")
    for file in files:
        try:
            project["items"].append(result(file, read_json(file), states, check.bad))
        except Problems as exc:
            check.bad += exc.lines
    if check.bad:
        raise Problems(check.bad)
    project["items"].sort(key=lambda i: (i["finished"], i["id"]))
    return project


def result(file, raw, states, bad):
    at, check = file.name, Check(file.parent)
    check.bad = bad
    if not isinstance(raw, dict):
        raise Problems([f"{at}: is not an object"])
    check.unknown(raw, {"group", "name", "text", "state", "finished", "reviewed", "views", "count", "link"}, at)
    one = facts(file.stem, raw, at, check)
    state = check.text(raw, "state", at, bool(states))
    if states and state:
        if state not in states:
            bad.append(f'{at}: "state" is one of {", ".join(states)}, see project.json')
        state = states.get(state)
    if state:
        one["state"] = state
    place(one, gather(raw.get("views"), at, check), at, bad)
    return one


def facts(name, raw, at, check):
    """Everything about a result but its state and its views."""
    bad = check.bad
    one = {"id": name, **{k: check.text(raw, k, at, True) for k in ("group", "name", "text")}}
    if not re.fullmatch(r"[a-z0-9._-]{1,40}", one["id"]):
        bad.append(f"{at}: the file name may hold small letters, digits, dot, dash and underscore, at most 40")

    def date(obj, key, where):
        value = check.text(obj, key, where, True)
        try:
            return datetime.date.fromisoformat(value).isoformat() if value else ""
        except ValueError:
            bad.append(f'{where}: "{key}" is a date such as 2026-12-22')
            return ""
    one["finished"] = date(raw, "finished", at)
    reviewed = raw.get("reviewed")
    if not isinstance(reviewed, dict):
        bad.append(f'{at}: "reviewed" is missing. Only work that somebody else has looked at and passed is shown: {{"by": "...", "on": "2026-12-22"}}')
    else:
        check.unknown(reviewed, {"by", "on"}, f"{at}, reviewed")
        check.text(reviewed, "by", f"{at}, reviewed", True)
        date(reviewed, "on", f"{at}, reviewed")
    count = raw.get("count")
    if count is not None:
        if isinstance(count, bool) or not isinstance(count, int) or count < 2:
            bad.append(f'{at}: "count" says how many pieces of this style exist, a number from 2 on')
        one["count"] = count
    if link := check.text(raw, "link", at):
        if not re.match(r"https?://", link):
            bad.append(f'{at}: "link" is a web address')
        one["link"] = link
    return one


def gather(views, at, check):
    """The views by their role."""
    bad = check.bad
    if not isinstance(views, list):
        bad.append(f'{at}: "views" needs a list')
        views = []
    found = {}
    for number, view in enumerate(views, 1):
        where = f"{at}, view {number}"
        if not isinstance(view, dict):
            bad.append(f"{where}: is not an object")
            continue
        check.unknown(view, {"role", "label", "src"}, where)
        role = view.get("role")
        if role not in ROLES:
            bad.append(f'{where}: "role" is one of {", ".join(ROLES)}')
            continue
        label, allowed, _ = ROLES[role]
        src = view.get("src")
        web = role == "try" and isinstance(src, str) and re.match(r"https?://", src)
        found.setdefault(role, []).append({"role": role, "file": src if web else check.file(src, where, role, allowed), "label": check.text(view, "label", where, label is None) or label or ""})
    return found


def place(one, found, at, bad):
    """Give each view its place on the page."""
    for role, some in found.items():
        if len(some) > ROLES[role][2]:
            bad.append(f"{at}: {len(some)} views of the role {role}, at most {ROLES[role][2]}" + (". Show a small set, never a whole family" if role == "icon" else ""))
    if not found.get("result") and not found.get("icon"):
        bad.append(f"{at}: a view with the role result is missing. Only finished work is shown")
    one["row"] = [v for role in ROW for v in found.get(role, [])]
    for role in ("real-size", "icon", "sheet"):
        one[role.replace("-", "")] = found.get(role, [])
    if "model" in found:
        one["model"] = found["model"][0]["file"]
        head = glb_head(one["model"])
        if head is None:
            bad.append(f"{at}: the model is not a GLB file")
            head = {}
        one["moves"] = [a["name"] for a in head.get("animations", []) if a.get("name")]
        one["frames"] = head.get("asset", {}).get("extras", {}).get("frames", {})
    if "try" in found:
        one["try"] = {"src": found["try"][0]["file"], "label": found["try"][0]["label"]}


def figure_box(image):
    """The part of a picture with a figure on an even ground, with a small edge. The whole picture if the ground is not even."""
    from PIL import Image, ImageChops
    small = image.convert("RGB")
    corners = [small.getpixel(p) for p in ((2, 2), (small.width - 3, 2), (2, small.height - 3), (small.width - 3, small.height - 3))]
    ground = tuple(sum(c[i] for c in corners) // 4 for i in range(3))
    if max(abs(c[i] - ground[i]) for c in corners for i in range(3)) > 14:
        return None
    apart = ImageChops.difference(small, Image.new("RGB", small.size, ground)).convert("L").point(lambda v: 255 if v > 30 else 0)
    box = apart.getbbox()
    if not box:
        return None
    edge = round(max(box[2] - box[0], box[3] - box[1]) * 0.05)
    return max(0, box[0] - edge), max(0, box[1] - edge), min(small.width, box[2] + edge), min(small.height, box[3] + edge)


class Files:
    """Copies pictures beside the page: a quick one for the page, a sharp one for full screen. Saved anew, so no hidden notes of a picture tool travel along."""

    def __init__(self, out):
        self.out, self.list, self.item = out, [("index.html", out / "index.html")], ""
        for folder in ("pictures", "models", "prototypes"):
            if (out / folder).is_dir():
                shutil.rmtree(out / folder)

    def name(self, folder, role, suffix):
        name = f"{folder}/{self.item}-{role}{suffix}"  # the same name on every run, so an update sends only what changed
        (self.out / folder).mkdir(parents=True, exist_ok=True)
        self.list.append((name, self.out / name))
        return name

    def copy(self, source, folder, role):
        name = self.name(folder, role, source.suffix.lower())
        shutil.copyfile(source, self.out / name)
        return name

    def save(self, image, role, exact):
        name = self.name("pictures", role, ".webp")
        image.save(self.out / name, "WEBP", lossless=exact, quality=100 if exact else 88, method=4)
        return name

    def picture(self, slot, role, figure=False, exact=False, small=True):
        from PIL import Image
        source = slot.pop("file")
        if source.suffix.lower() == ".svg":
            size = re.search(r'viewBox="[\d.\-]+ [\d.\-]+ ([\d.]+) ([\d.]+)"', source.read_text(encoding="utf-8"))
            w, h = (round(float(x)) for x in size.groups()) if size else (800, 600)
            slot["src"] = slot["full"] = self.copy(source, "pictures", role)
            slot.update(w=w, h=h, fw=w, fh=h)
            return
        with Image.open(source) as opened:
            image = opened.convert("RGBA" if opened.mode in ("RGBA", "LA", "P", "PA") else "RGB")
        full = image.copy()
        full.thumbnail((FULL, FULL), Image.LANCZOS)
        view = image.crop(box) if figure and (box := figure_box(image)) else image.copy()
        view.thumbnail((VIEW, VIEW), Image.LANCZOS)
        if not small:
            view = full
        slot["full"] = self.save(full, role + "-large" * (view.size != full.size), exact)
        slot["src"] = slot["full"] if view.size == full.size else self.save(view, role, exact)
        slot.update(w=view.width, h=view.height, fw=full.width, fh=full.height)


def fingerprint(data):
    """Six characters that change with any text or picture, so a message names the panel it was sent from."""
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=lambda p: hashlib.sha256(p.read_bytes()).hexdigest()).encode()).hexdigest()[:6]


def numbers(folder, items):
    """A short number for each result that never changes, so "number 12 is too dark" is clear in any chat."""
    file = folder / "numbers.json"
    known = read_json(file) if file.is_file() else {}
    for item in items:
        known.setdefault(item["id"], max(known.values(), default=0) + 1)
        item["number"] = known[item["id"]]
    file.write_bytes(json.dumps(known, indent=1).encode("utf-8"))


def build(folder):
    folder = Path(folder).resolve()
    data = load(folder)
    data["code"] = fingerprint(data)
    numbers(folder, data["items"])
    data["items"].reverse()  # the newest first
    out = folder / "out"
    out.mkdir(exist_ok=True)
    files = Files(out)
    for item in data["items"]:
        files.item = item["id"]
        for number, slot in enumerate(item["row"], 1):
            role = f'{number}-{slot["role"]}'
            if slot["file"].suffix.lower() in VIDEO:
                slot.update(video=True, src=files.copy(slot.pop("file"), "pictures", role), w=16, h=9)
            else:
                files.picture(slot, role, figure="model" in item)
        for role in ("sheet", "icon", "realsize"):
            for number, slot in enumerate(item[role], 1):
                files.picture(slot, f"{role}-{number}", exact=role != "sheet", small=False)
        if item["icon"]:  # enlarged to about 160 pixels, by whole steps
            item["times"] = max(2, min(4, round(160 / max(max(i["w"], i["h"]) for i in item["icon"]))))
        for slot in item["realsize"]:
            slot.update(w=slot["w"] // 2, h=slot["h"] // 2)
        if "model" in item:
            item["model"] = files.copy(item["model"], "models", "model")
        if "try" in item and isinstance(item["try"]["src"], Path):
            item["try"]["src"] = files.copy(item["try"]["src"], "prototypes", "try")
        if len(item["row"]) == 2 and not any(p.get("video") for p in item["row"]) and "model" not in item:
            a, b = (p["w"] / p["h"] for p in item["row"])
            item["compare"] = abs(a / b - 1) < 0.02  # a slider over two shapes would compare the wrong places
    parts = {
        "TITLE": html.escape(data["title"]),
        "TEXT": f'<p>{html.escape(data["text"])}</p>' if data.get("text") else "",
        "BASE": (KIT / "base.css").read_text(encoding="utf-8"),
        "CSS": (KIT / "panel.css").read_text(encoding="utf-8"),
        "JS": (KIT / "panel.js").read_text(encoding="utf-8"),
        "DATA": script_json(data),
    }
    page = re.sub(r"@@([A-Z]+)@@", lambda m: parts[m[1]], (KIT / "page.html").read_text(encoding="utf-8"))
    (out / "index.html").write_bytes(page.encode("utf-8"))
    return {"data": data, "files": files.list}


def sums(files):
    return {name: hashlib.sha256(file.read_bytes()).hexdigest() for name, file in files}


def next_call(folder, data, files):
    """The arguments of publish_files: everything for a new page, only what changed for the page that has a link already."""
    note, now = folder / "published.json", sums(files)
    old = read_json(note) if note.is_file() else {}
    before = old.get("files", {})
    send = [(n, f) for n, f in files if n == "index.html" or before.get(n) != now[n]]
    call = {"title": data["title"], **({"slug": old["slug"], "base_version": old["version"]} if old else {"icon": "gallery"})}
    if gone := sorted(set(before) - set(now)):
        call["remove"] = gone
    big, whole, many = LIMITS
    mib = {n: f.stat().st_size / 2**20 for n, f in send}
    faults = [f"{n} has {v:.0f} MiB, at most {big}" for n, v in mib.items() if v > big]
    if sum(mib.values()) > whole or len(send) > many:
        faults.append(f"{len(send)} files with {sum(mib.values()):.0f} MiB are too much for one call ({many} files, {whole} MiB). Send index.html and the first part, then the rest")
    return call, send, faults


def serve(folder):
    """Show the page on this machine only, so it can be looked at before it is published. A 3D model does not load from a plain file."""
    from functools import partial
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def end_headers(self):
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

    ThreadingHTTPServer.request_queue_size = 128  # many pictures are asked for at once
    with ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(folder))) as server:
        print(f"http://127.0.0.1:{server.server_port}/ until you stop this command", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


def main():
    parser = argparse.ArgumentParser(description="Gather the finished results of a project and make its page.")
    parser.add_argument("project", type=Path, help="the project folder, .work/results-panels/<project>")
    parser.add_argument("--serve", action="store_true", help="show the finished page at a local address until stopped")
    parser.add_argument("--published", nargs=2, metavar=("SLUG", "VERSION"), help="note what publish_files answered, so the next update goes to the same link and sends only what changed")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if args.published:
        out = args.project / "out"
        files = [(f.relative_to(out).as_posix(), f) for f in sorted(out.rglob("*")) if f.is_file()]
        note = {"slug": args.published[0], "version": args.published[1], "files": sums(files)}
        (args.project / "published.json").write_bytes(json.dumps(note, indent=1).encode("utf-8"))
        print("Noted.")
        return 0
    try:
        made = build(args.project)
    except Problems as exc:
        print("The results have faults, nothing was made:", file=sys.stderr)
        for line in exc.lines:
            print(f"- {line}", file=sys.stderr)
        return 1
    data, files = made["data"], made["files"]
    print(f'OK: "{data["title"]}", {len(data["items"])} results, {len(files)} files, {sum(f.stat().st_size for _, f in files) / 1e6:.1f} MB. Panel code {data["code"]}.')
    if args.serve:
        serve(args.project.resolve() / "out")
        return 0
    call, send, faults = next_call(args.project, data, files)
    for line in faults:
        print(f"Too large: {line}")
    print("\nLook at the page with --serve at 390 and 1200 pixels. Then call publish_files of the claude-artifacts server with")
    print(json.dumps(call, ensure_ascii=False))
    print("files:")
    for name, file in send:
        print(json.dumps({"as": name, "path": file.as_posix()}, ensure_ascii=False))
    print("\nThen run this command again with --published <slug> <version> from the answer.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
