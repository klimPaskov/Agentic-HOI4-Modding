"""The 3D guidance never tells an agent to start the game to check or capture a model: the offline checks decide."""

import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[3]
SKILL = ROOT / ".claude/skills/hoi4-3d-model-pipeline"
GUIDES = [SKILL / "SKILL.md", *sorted((SKILL / "references").glob("*.md")), ROOT / "docs/3d-units.md", ROOT / "docs/3d-effects.md"]


class NoGameLaunchForModels(unittest.TestCase):
    def test_the_skill_states_the_rule_and_names_the_offline_checks(self) -> None:
        text = " ".join((SKILL / "SKILL.md").read_text(encoding="utf-8").split())
        self.assertIn("Never start the game only to check or capture a model", text)
        for check in ("check_unit_files.py", "registration audit", "review renders"):
            self.assertIn(check, text)

    @unittest.skipUnless((ROOT / "docs/3d-units.md").is_file(), "an installed mod without the kit's docs")
    def test_no_3d_guide_holds_a_launch_step(self) -> None:
        for path in GUIDES:
            text = path.read_text(encoding="utf-8")
            for launch in ("hoi4_launch", "hoi4_screenshot", "Ask for the in-game checks", "place the unit in game"):
                self.assertNotIn(launch, text, f"{path.relative_to(ROOT)} tells an agent to run the game: {launch}")


if __name__ == "__main__":
    unittest.main()
