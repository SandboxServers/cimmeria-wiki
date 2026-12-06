"""Static checks for the WB-18a schema probe (contract C9).

The probe runs in PHP on the wiki, so these tests read the files and check their shape: one
column, the gate on $wgCimWikiProbeSchema before the table is added, and the hook name in
extension.json. Each test targets one rule, so reverting that rule makes the test fail.
"""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXT = ROOT / "stack" / "extensions" / "CimWikiGuard"
SQL_PATH = EXT / "sql" / "cimwiki_probe.sql"
PHP_PATH = EXT / "includes" / "ProbeSchema.php"
EXT_JSON = EXT / "extension.json"


def _sql_without_comments() -> str:
    lines = [line for line in SQL_PATH.read_text(encoding="utf-8").splitlines()
             if not line.lstrip().startswith("--")]
    return "\n".join(lines)


class ProbeSqlTest(unittest.TestCase):
    def test_table_has_exactly_one_column_cp_id_int_primary_key(self) -> None:
        sql = _sql_without_comments()
        match = re.search(r"CREATE TABLE\s+/\*_\*/cimwiki_probe\s*\((.*?)\)", sql, re.S)
        self.assertIsNotNone(match, "CREATE TABLE /*_*/cimwiki_probe ( ... ) not found")
        columns = [part.strip() for part in match.group(1).split(",") if part.strip()]
        self.assertEqual(columns, ["cp_id INT PRIMARY KEY"])

    def test_table_options_placeholder_is_kept(self) -> None:
        # MediaWiki substitutes /*$wgDBTableOptions*/; dropping it would change the engine.
        self.assertIn("/*$wgDBTableOptions*/", _sql_without_comments())

    def test_file_is_lf_only(self) -> None:
        self.assertNotIn(b"\r", SQL_PATH.read_bytes())


class ProbeSchemaPhpTest(unittest.TestCase):
    def setUp(self) -> None:
        self.php = PHP_PATH.read_text(encoding="utf-8")

    def test_table_is_added_only_when_probe_flag_is_on(self) -> None:
        # The early return for a false flag must come before addExtensionTable.
        gate = self.php.find("!$wgCimWikiProbeSchema")
        add = self.php.find("addExtensionTable")
        self.assertGreater(gate, -1, "the probe flag gate is missing")
        self.assertGreater(add, -1, "addExtensionTable is missing")
        self.assertLess(gate, add)

    def test_adds_cimwiki_probe_table_from_the_sql_file(self) -> None:
        self.assertRegex(
            self.php,
            r"addExtensionTable\(\s*'cimwiki_probe'\s*,\s*__DIR__\s*\.\s*'/\.\./sql/cimwiki_probe\.sql'\s*\)",
        )

    def test_hook_returns_true(self) -> None:
        self.assertRegex(self.php, r"return true;\s*\}\s*\}\s*$")


class ExtensionJsonTest(unittest.TestCase):
    def test_schema_hook_is_registered_for_probe_schema(self) -> None:
        data = json.loads(EXT_JSON.read_text(encoding="utf-8"))
        self.assertEqual(
            data["Hooks"]["LoadExtensionSchemaUpdates"],
            "CimWikiGuard\\ProbeSchema::onLoadExtensionSchemaUpdates",
        )


if __name__ == "__main__":
    unittest.main()
