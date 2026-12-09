from pathlib import Path
import json
import unittest
from unittest import mock
from live_testing_provider_data import build_live_testing_components
import test_live_bootstrap_contract as contract
from jsonschema import Draft202012Validator
ROOT=Path(__file__).resolve().parents[1]

class LiveTestingContractTests(unittest.TestCase):
    def test_manifest_carries_no_provider_table(self):
        # A manifest without a live-testing table is what released HOI4 Agentic Setup versions read as "HOI4 Live Tools
        # or manual testing"; the HOI4 Live Tools component stays installable on its own.
        manifest=json.loads((ROOT/"hoi4-mod-setup.manifest.json").read_text(encoding="utf-8"))
        self.assertNotIn("live_testing",manifest)
        components={c["id"]:c for c in manifest["components"]}
        self.assertEqual(components["workflow.live_tools"]["platforms"],["windows","macos"])
        live_arguments=components["workflow.live_tools"]["validation"][0]["parameters"]["arguments"]
        self.assertEqual(live_arguments,["--quiet","--register","none"])

    def test_components_are_idempotent_and_ownership_is_disjoint(self):
        manifest=contract.manifest()
        components=build_live_testing_components(manifest["components"])
        by_id={c["id"]:c for c in components}
        self.assertEqual(components, build_live_testing_components(manifest["components"]))
        common=by_id["workflow.live_testing"]
        specific=by_id["workflow.live_tools"]
        self.assertEqual(common["platforms"], ["windows", "macos", "linux"])
        provider_file="hoi4-live-playtest/references/hoi4-live-tools.md"
        self.assertIn(provider_file,common["source"]["exclude"])
        self.assertEqual(specific["source"]["include"],[provider_file])
        self.assertIn("workflow.live_testing",specific["dependencies"])
        skill=by_id["runtime.codex.live_tools_skill"]
        self.assertIn("workflow.live_tools",skill["dependencies"])
        self.assertNotIn("workflow.live_testing",skill["dependencies"])
        self.assertEqual(skill["platforms"],specific["platforms"])

    def test_every_client_live_tools_skill_depends_on_the_provider_component(self):
        # The per-client copies install hoi4-live-tools.md, which only the HOI4 Live Tools provider owns.
        # Depending on the provider-neutral workflow.live_testing would ship the file for the retired provider too,
        # and the setup sync step then deletes it.
        manifest=json.loads((ROOT/"hoi4-mod-setup.manifest.json").read_text(encoding="utf-8"))
        components={c["id"]:c for c in manifest["components"]}
        skills=[c for c in manifest["components"] if c["id"].endswith(".live_tools_skill")]
        self.assertEqual(len(skills),4)
        for skill in skills:
            self.assertIn("workflow.live_tools",skill["dependencies"],skill["id"])
            self.assertNotIn("workflow.live_testing",skill["dependencies"],skill["id"])
            self.assertEqual(skill["platforms"],components["workflow.live_tools"]["platforms"],skill["id"])

    def test_guidance_is_plain_text_without_provider_markers(self):
        # HOI4 Agentic Setup fills a provider marker block from the manifest's provider table. With no table it would
        # empty the block, so the guidance states the provider rule itself.
        for name in ["CLAUDE_template.md","AGENTS_template.md",".claude/skills/hoi4-live-playtest/SKILL.md",".claude/skills/hoi4-debug-playtest/SKILL.md"]:
            text=(ROOT/name).read_text(encoding="utf-8")
            self.assertNotIn("LIVE_TESTING_PROVIDER",text,name)
            self.assertIn("HOI4 Live Tools",text,name)
            self.assertIn("qualified tool",text,name)

    def test_manifest_matches_the_schema_without_a_catalog(self):
        schema=json.loads((ROOT/"schemas/remote-manifest.v7.schema.json").read_text())
        validator=Draft202012Validator(schema)
        manifest=contract.manifest()
        manifest.pop("live_testing",None)
        validator.validate(manifest)

    def test_bootstrap_installs_without_user_registration(self):
        bootstrap=contract.bootstrap
        result=mock.Mock(stdout=b"", returncode=0)
        with mock.patch.object(bootstrap.subprocess,"run",return_value=result) as run:
            self.assertEqual(bootstrap.run_installer(Path("install.py"),True,"none"),0)
        args=run.call_args.args[0]
        self.assertEqual(args[args.index("--register")+1],"none")
        self.assertIn("--quiet",args)
        with mock.patch.object(bootstrap.subprocess,"run",return_value=result) as run:
            bootstrap.run_installer(Path("install.py"),False)
        args=run.call_args.args[0]
        self.assertEqual(args[args.index("--register")+1],"auto")

if __name__=="__main__": unittest.main()
