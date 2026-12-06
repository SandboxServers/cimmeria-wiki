"""Static checks for the WB-16 Bucket write-isolation files (no Docker, no network).

These read the P1 fixtures, the p1-bucket overlay and the contract test source as text. They
catch a file that drifts from the Issue (table name, namespace 3022 only, the schema namespace
fence, the case list I1-I10, line endings, size and private addresses).
"""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
P1 = ROOT / "stack" / "p1"
OVERLAY = ROOT / "stack" / "overlays" / "p1-bucket.php"
CONTRACT = ROOT / "tests" / "contract" / "test_bucket_isolation.py"
IPV4 = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
SCHEMA_TYPES = {"INTEGER", "TEXT", "DOUBLE"}


def _text(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


class LuaModuleTests(unittest.TestCase):
    path = P1 / "Module_RecordStore.lua"

    def test_module_exposes_put_on_ability_record_bucket(self) -> None:
        source = _text(self.path)
        self.assertIn("function p.put(frame)", source)
        self.assertIn("local BUCKET = 'ability_record'", source)
        self.assertIn("mw.ext.bucket(BUCKET):put(row)", source)

    def test_module_reads_only_the_four_invoke_arguments(self) -> None:
        source = _text(self.path)
        for key in ("id", "name", "tier", "cooldown"):
            self.assertIn(f"args.{key}", source)

    def test_module_never_writes_bucket_system_fields(self) -> None:
        source = _text(self.path)
        for field in ("_page_id", "_index", "page_name"):
            self.assertNotIn(field, source)

    def test_module_is_lf_and_has_no_private_address(self) -> None:
        raw = self.path.read_bytes()
        self.assertNotIn(b"\r", raw)
        self.assertTrue(raw.endswith(b"\n"))
        self.assertIsNone(IPV4.search(_text(self.path)))


class SchemaTests(unittest.TestCase):
    def test_schema_has_the_four_fields_with_bucket_types(self) -> None:
        schema = json.loads(_text(P1 / "Bucket_ability_record.json"))
        self.assertEqual(set(schema), {"id", "name", "tier", "cooldown"})
        for name, field in schema.items():
            with self.subTest(field=name):
                self.assertIn(field["type"], SCHEMA_TYPES)
                self.assertFalse(name.startswith("_"))
                self.assertFalse(field["repeated"])

    def test_schema_is_lf_and_matches_the_module_table(self) -> None:
        self.assertNotIn(b"\r", (P1 / "Bucket_ability_record.json").read_bytes())
        self.assertIn("'ability_record'", _text(P1 / "Module_RecordStore.lua"))


class ReadmeTests(unittest.TestCase):
    def test_readme_is_crlf_and_says_synthetic(self) -> None:
        raw = (P1 / "README.md").read_bytes()
        self.assertIn(b"\r\n", raw)
        self.assertEqual(raw.count(b"\n"), raw.count(b"\r\n"))
        self.assertIn("synthetic", raw.decode("utf-8").lower())


class OverlayTests(unittest.TestCase):
    def test_only_record_namespace_is_write_enabled(self) -> None:
        source = _text(OVERLAY)
        self.assertIn("wfLoadExtension( 'Bucket' );", source)
        self.assertIn("$wgBucketWriteEnabledNamespaces[3022] = true;", source)
        for ns in (0, 2, 4, 6, 12, 14):
            self.assertIn(f"$wgBucketWriteEnabledNamespaces[{ns}] = false;", source)
        self.assertNotRegex(source, r"\[(?!3022\]|0\]|2\]|4\]|6\]|12\]|14\])\d+\] = true")

    def test_schema_namespace_is_granted_and_fenced_for_sync_bot(self) -> None:
        source = _text(OVERLAY)
        self.assertIn("$wgGrantPermissions['cimwiki-sync']['editbucket'] = true;", source)
        self.assertIn("$wgGroupPermissions['sysop']['editbucket'] = true;", source)
        self.assertIn("$wgCimWikiFence['sync-bot'][] = 9592;", source)


class ContractSourceTests(unittest.TestCase):
    def test_contract_lists_every_case_and_the_evidence_check(self) -> None:
        source = _text(CONTRACT)
        for number in range(1, 11):
            self.assertIn(f"def _i{number}(self)", source)
        self.assertIn('EVIDENCE_CHECK = "bucket-write-isolation"', source)
        self.assertIn('self.record("p1", EVIDENCE_CHECK', source)

    def test_contract_fails_setup_without_p1_bucket(self) -> None:
        source = _text(CONTRACT)
        self.assertIn('"p1-bucket" not in cfg.get("overlays", [])', source)
        self.assertIn('CIMWIKI_CONTRACT', (ROOT / "tests" / "contract" / "base.py").read_text(encoding="utf-8"))

    def test_contract_reads_rows_from_the_bucket_table_only_through_db_query(self) -> None:
        source = _text(CONTRACT)
        self.assertIn("db_query(ROOT, sql)", source)
        self.assertIn("bucket__ability_record", source)

    def test_contract_has_no_private_address(self) -> None:
        self.assertIsNone(IPV4.search(_text(CONTRACT)))


class SizeAndEndingsTests(unittest.TestCase):
    def test_new_files_stay_under_the_soft_cap(self) -> None:
        for path in (P1 / "Module_RecordStore.lua", CONTRACT, Path(__file__)):
            with self.subTest(path=path.name):
                self.assertLess(len(_text(path).splitlines()), 500)


if __name__ == "__main__":
    unittest.main()
