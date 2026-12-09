from pathlib import Path
import json
import unittest
from unittest import mock
from live_testing_provider_data import build_live_testing_table, build_live_testing_components, RETIRED_REVISION
import test_live_bootstrap_contract as contract
from jsonschema import Draft202012Validator
ROOT=Path(__file__).resolve().parents[1]

class LiveTestingContractTests(unittest.TestCase):
    def test_table_routes_and_support_limits(self):
        table=build_live_testing_table()
        self.assertEqual(table["default_provider"], "clausewitz_mcp")
        rows={r["id"]:r for r in table["providers"]}
        self.assertEqual(set(rows), {"clausewitz_mcp", "hoi4_live_tools", "none"})
        retired=rows["clausewitz_mcp"]
        # Identity fields that released HOI4 Agentic Setup versions validate stay as they are.
        self.assertEqual(retired["route"]["source_revision"], RETIRED_REVISION)
        self.assertEqual(retired["route"]["server_id"], "clausewitz_linux")
        self.assertEqual(retired["supported_game_version"], "1.19.2")
        self.assertEqual(retired["supported_platforms"], ["windows", "macos", "linux"])
        # Everything a user reads points to HOI4 Live Tools, and no third-party credit or licence text remains.
        self.assertIn("HOI4 Live Tools", retired["description"])
        self.assertTrue(any("HOI4 Live Tools" in x for x in retired["guidance"]))
        self.assertEqual(retired["attribution"], dict(author=None, url=None, license=None, license_url=None))
        self.assertTrue(retired["documentation_url"].startswith("https://klimpaskov.github.io/"))
        self.assertEqual(rows["hoi4_live_tools"]["supported_platforms"], ["windows", "macos"])
        self.assertEqual(rows["hoi4_live_tools"]["route"]["source_revision"], "v1.4.2")
        self.assertTrue(rows["hoi4_live_tools"]["experimental"])
        self.assertEqual(rows["none"]["display_name"], "None")
        self.assertIsNone(rows["none"]["route"]["server_id"])
        self.assertIsNone(rows["none"]["route"]["component_id"])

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

    def test_markers_and_neutral_guidance(self):
        for name in ["CLAUDE_template.md","AGENTS_template.md",".claude/skills/hoi4-live-playtest/SKILL.md",".claude/skills/hoi4-debug-playtest/SKILL.md"]:
            text=(ROOT/name).read_text(encoding="utf-8")
            self.assertEqual(text.count("<!-- HOI4_MOD_SETUP:LIVE_TESTING_PROVIDER:START -->"),1,name)
            self.assertEqual(text.count("<!-- HOI4_MOD_SETUP:LIVE_TESTING_PROVIDER:END -->"),1,name)
            self.assertIn("qualified tool",text,name)

    def test_schema_optional_catalog_and_rejects_unknown_route(self):
        schema=json.loads((ROOT/"schemas/remote-manifest.v7.schema.json").read_text())
        validator=Draft202012Validator(schema)
        manifest=contract.manifest()
        validator.validate(manifest)
        manifest.pop("live_testing")
        validator.validate(manifest)
        manifest["live_testing"]=build_live_testing_table()
        manifest["live_testing"]["providers"][0]["route"]["kind"]="invented"
        self.assertTrue(list(validator.iter_errors(manifest)))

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
