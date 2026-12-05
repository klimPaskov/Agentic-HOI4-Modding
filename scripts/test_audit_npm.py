"""The dependency audit fails on a new high or critical advisory and lets a reviewed one through."""

from __future__ import annotations

import unittest

from audit_npm import blocking


def advisory(identifier: str, severity: str) -> dict:
    return {"url": f"https://github.com/advisories/{identifier}", "severity": severity, "title": "t"}


class BlockingTests(unittest.TestCase):
    def test_only_unlisted_high_and_critical_advisories_block(self) -> None:
        report = {"vulnerabilities": {
            "a": {"via": [advisory("GHSA-new", "critical"), advisory("GHSA-low", "moderate")]},
            "b": {"via": [advisory("GHSA-reviewed", "high"), "a"]},
        }}
        self.assertEqual(blocking(report, {"GHSA-reviewed"}), ["GHSA-new critical a: t"])


if __name__ == "__main__":
    unittest.main()
