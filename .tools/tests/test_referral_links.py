"""Tripo, RunPod and Meshy sign-up links in docs and agent texts carry the referral code.

Run from the kit root: `python -B .tools/tests/test_referral_links.py`.
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sync"))

import check_referral_links as referral

ROOT = Path(__file__).resolve().parents[2]
TRIPO_REF = "https://studio.tripo3d.ai/?utm_source=creator_invite&invite_code=WZ7AIS&uid=1"


class ReferralLinks(unittest.TestCase):
	def plant(self, text, name="docs/page.md"):
		folder = tempfile.TemporaryDirectory()
		self.addCleanup(folder.cleanup)
		root = Path(folder.name)
		path = root / name
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_text(text, encoding="utf-8")
		return referral.scan(root)

	def test_plain_sign_up_and_home_links_are_refused(self):
		for link in ("https://studio.tripo3d.ai", "https://studio.tripo3d.ai/", "https://www.tripo3d.ai/",
				"https://tripo3d.ai/signup", "https://runpod.io", "https://www.runpod.io/console/signup", "https://runpod.io/?utm=x",
				"https://www.meshy.ai/", "https://meshy.ai", "https://app.meshy.ai/pricing", "https://www.meshy.ai/?utm_source=x"):
			with self.subTest(link=link):
				found = self.plant(f"Make an account at [the site]({link}).\n")
				self.assertEqual(len(found), 1, found)
				self.assertIn("referral link", found[0][2])

	def test_referral_links_and_working_pages_pass(self):
		for link in (TRIPO_REF, "https://runpod.io/?ref=9t44ghaf", "https://msapi.tripo3d.ai/mcp", "https://studio.tripo3d.ai/canvas",
				"https://studio.tripo3d.ai/workspace/generate/abc", "https://platform.tripo3d.ai/docs", "https://docs.runpod.io/serverless",
				"https://www.meshy.ai/?utm_source=meshy&utm_medium=referral-program&utm_content=PDYWQV&share_type=invite-friends", "https://docs.meshy.ai/en/api/animation", "https://api.meshy.ai/openapi/v1/balance"):
			with self.subTest(link=link):
				self.assertEqual(self.plant(f"See [the page]({link}).\n"), [])

	def test_agent_texts_and_tools_are_scanned(self):
		self.assertEqual(len(self.plant('SETUP = "Sign up at https://studio.tripo3d.ai/"\n', ".tools/x/route.py")), 1)
		self.assertEqual(len(self.plant("Sign up at https://runpod.io\n", ".claude/skills/s/SKILL.md")), 1)

	def test_a_marked_host_list_is_not_a_link(self):
		self.assertEqual(self.plant('HOSTS = ("https://studio.tripo3d.ai/",)  # referral-ok: host prefixes\n', ".tools/x/hosts.py"), [])

	def test_the_kit_itself_is_clean(self):
		self.assertEqual(referral.scan(ROOT), [])


if __name__ == "__main__":
	unittest.main()
