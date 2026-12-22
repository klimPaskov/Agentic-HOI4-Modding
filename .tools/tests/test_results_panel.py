#!/usr/bin/env python3
"""Tests for results_panel.py. Run: python -B .tools/tests/test_results_panel.py
All pictures are invented and drawn here. Needs Pillow, and Node for the message of the page."""
import copy
import json
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "results_panel"))
import results_panel as m
from PIL import Image, ImageDraw, PngImagePlugin

EVIL = '</script><img src=x onerror=alert(1)><!-- "q"'


def view(role, src, label="Label"):
    return {"role": role, "src": src, "label": label}


def item(day, *views, **more):
    return {"group": "G", "name": "Name", "text": "One line.", "state": "passed", "finished": day,
            "reviewed": {"by": "someone", "on": day}, "views": list(views), **more}


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.work = self.dir / "results"
        self.work.mkdir()
        figure = Image.new("RGB", (600, 600), (190, 190, 190))
        ImageDraw.Draw(figure).rectangle((250, 100, 349, 499), fill=(90, 40, 20))
        figure.save(self.work / "figure.png")
        Image.new("RGB", (400, 300), (10, 80, 90)).save(self.work / "wide.png")
        Image.new("RGB", (800, 600), (90, 80, 10)).save(self.work / "wide2.png")
        Image.new("RGBA", (64, 64), (200, 10, 10, 128)).save(self.work / "icon.png")
        head = json.dumps({"asset": {"version": "2.0", "extras": {"frames": {"Idle": [0, 1, 0, 1, 1]}}}, "animations": [{"name": "Idle"}]}).encode()
        head += b" " * (-len(head) % 4)
        (self.work / "unit.glb").write_bytes(struct.pack("<III", 0x46546C67, 2, 20 + len(head)) + struct.pack("<II", len(head), 0x4E4F534A) + head)
        self.good = {
            "unit": item("2026-01-01", view("result", "figure.png"), view("reference", "figure.png"), view("real-size", "wide.png"),
                         view("model", "unit.glb"), view("sheet", "wide.png", "Idle")),
            "face": item("2026-01-02", view("result", "figure.png"), view("step", "figure.png", "Restored"), view("reference", "figure.png")),
            "set": item("2026-01-03", view("icon", "icon.png", "Red"), view("icon", "icon.png", "Blue"), count=24),
            "window": item("2026-01-04", view("reference", "wide.png"), view("result", "wide2.png"), view("try", "https://example.org/")),
            "single": item("2026-01-05", view("result", "wide.png"), link="https://example.org/")}

    def write(self, results=None, **project):
        (self.dir / "project.json").write_text(json.dumps({"title": "T", "states": {"passed": "Passed, not in use yet."}, **project}), encoding="utf-8")
        for old in self.work.glob("*.json"):
            old.unlink()
        for name, data in (self.good if results is None else results).items():
            (self.work / f"{name}.json").write_text(json.dumps(data), encoding="utf-8")
        return self.dir

    def made(self):
        built = m.build(self.write())
        return {i["id"]: i for i in built["data"]["items"]}, built

    def test_each_role_finds_its_place(self):
        items, built = self.made()
        self.assertEqual([i["id"] for i in built["data"]["items"]], ["single", "window", "set", "face", "unit"])  # the newest first
        self.assertEqual([p["role"] for p in items["face"]["row"]], ["reference", "step", "result"])  # the result stands right
        self.assertEqual(items["unit"]["moves"], ["Idle"])
        self.assertEqual((items["unit"]["realsize"][0]["w"], items["unit"]["realsize"][0]["fw"]), (200, 400))
        self.assertEqual((items["set"]["times"], items["set"]["count"]), (2, 24))
        self.assertTrue(items["window"]["compare"])
        self.assertNotIn("compare", items["single"])
        self.assertEqual(items["unit"]["state"], "Passed, not in use yet.")
        for name, file in built["files"]:
            self.assertTrue(file.is_file(), name)
        self.assertEqual(len({n for n, _ in built["files"]}), len(built["files"]))

    def test_a_figure_beside_its_model_is_cut_from_the_even_ground(self):
        items, _ = self.made()
        self.assertEqual([items["unit"]["row"][0][k] for k in ("w", "h", "fw")], [140, 440, 600])
        self.assertEqual(items["face"]["row"][0]["w"], 600)

    def test_different_shapes_get_no_slider(self):
        self.good["window"]["views"][1]["src"] = "figure.png"
        self.assertFalse(self.made()[0]["window"]["compare"])

    def test_hidden_notes_of_a_picture_tool_are_left_behind(self):
        notes = PngImagePlugin.PngInfo()
        notes.add_text("prompt", "a private prompt")
        Image.new("RGB", (90, 90)).save(self.work / "wide.png", pnginfo=notes)
        for name, file in self.made()[1]["files"]:
            self.assertNotIn(b"private prompt", file.read_bytes(), name)

    def test_a_number_stays_with_its_result(self):
        before = {k: v["number"] for k, v in self.made()[0].items()}
        self.assertEqual(before["unit"], 1)
        del self.good["face"]
        self.good["early"] = item("2025-01-01", view("result", "wide.png"))
        after = {k: v["number"] for k, v in self.made()[0].items()}
        self.assertEqual({k: v for k, v in after.items() if k != "early"}, {k: v for k, v in before.items() if k != "face"})
        self.assertEqual(after["early"], 6)

    def test_an_update_sends_only_what_changed(self):
        _, built = self.made()
        call, send, _ = m.next_call(self.dir, built["data"], built["files"])
        self.assertEqual((len(send), "slug" in call), (len(built["files"]), False))
        (self.dir / "published.json").write_text(json.dumps({"slug": "s", "version": "v", "files": m.sums(built["files"])}), encoding="utf-8")
        del self.good["set"]
        self.good["new"] = item("2026-01-06", view("result", "wide2.png"))
        _, built = self.made()
        call, send, faults = m.next_call(self.dir, built["data"], built["files"])
        self.assertEqual((call["slug"], call["base_version"], call["remove"]), ("s", "v", ["pictures/set-icon-1.webp", "pictures/set-icon-2.webp"]))
        self.assertEqual([n for n, _ in send], ["index.html", "pictures/new-1-result.webp"])
        self.assertFalse(faults)

    def test_each_fault_is_named(self):
        def drop(key):
            return lambda i: i.pop(key)

        def put(**new):
            return lambda i: i.update(new)
        cases = [
            ("unit", drop("reviewed"), "Only work that somebody else has looked at"),
            ("unit", put(reviewed={"by": "", "on": "2026-01-01"}), '"by" is empty'),
            ("unit", put(finished="last week"), '"finished" is a date'),
            ("unit", put(state="done"), '"state" is one of passed'),
            ("unit", put(text=" "), '"text" is empty'),
            ("unit", put(views=[view("reference", "wide.png")]), "role result is missing"),
            ("unit", put(views=[view("photo", "wide.png")]), '"role" is one of reference'),
            ("unit", put(views=[view("result", "no.png")]), "result not found: no.png"),
            ("unit", put(views=[view("model", "wide.png")]), "is not one of .glb"),
            ("set", put(views=[view("icon", "icon.png")] * 25), "never a whole family"),
            ("face", lambda i: i["views"][1].pop("label"), '"label" is missing'),
            ("window", put(link="example"), '"link" is a web address'),
        ]
        for name, change, words in cases:
            data = copy.deepcopy(self.good)
            change(data[name])
            with self.subTest(words), self.assertRaises(m.Problems) as caught:
                m.load(self.write(data))
            self.assertIn(words, "\n".join(caught.exception.lines))

    def test_no_text_can_leave_the_script(self):
        self.good["unit"]["name"] = self.good["unit"]["group"] = EVIL
        m.build(self.write(title=EVIL))
        page = (self.dir / "out/index.html").read_text(encoding="utf-8")
        self.assertNotIn("<img src=x", page)
        self.assertEqual(page.count("</script>"), 2)
        self.assertNotIn("innerHTML", page)

    def test_the_example_is_valid(self):
        self.assertEqual(len(m.load(m.KIT / "example")["items"]), 5)

    def test_the_message_names_result_and_panel(self):
        code = f'const p=require({json.dumps(str(m.KIT / "panel.js"))});console.log(p.wrongText({{title:"Units",code:"ab12cd"}},{{id:"levy",number:3,name:"The\\nlevy"}}))'
        said = subprocess.run(["node", "-e", code], capture_output=True, text=True, encoding="utf-8", check=True).stdout
        self.assertEqual(said, 'Something is wrong with number 3, "The levy" [levy] in the results panel "Units" (panel ab12cd): \n')


if __name__ == "__main__":
    unittest.main()
