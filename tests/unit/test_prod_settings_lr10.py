"""Static checks for the LR-10 settings in the production file (Issue #66, LR-10b).

Reads the production settings file through the helpers in test_prod_settings. Nothing here runs PHP.
"""

from __future__ import annotations

import unittest

from tests.unit.test_prod_settings import PROD, _code_lines

# LR-10 B1: no page may override the site robot policy. The exemption list must come after the namespaces block.
EXEMPTION_LINE = "$wgExemptFromUserRobotsControl = array_merge( range( 0, 15 ), [ 828, 829 ], array_keys( $wgExtraNamespaces ) );"
LAST_NAMESPACE_LINE = "$wgExtraNamespaces[3025] = 'Review_talk';"


class Lr10RobotsExemption(unittest.TestCase):
    def test_exemption_is_set_once_after_the_namespaces_block(self) -> None:
        code = [line.strip() for line in _code_lines(PROD.read_text(encoding="utf-8"))]
        self.assertEqual(code.count(EXEMPTION_LINE), 1)
        self.assertGreater(code.index(EXEMPTION_LINE), code.index(LAST_NAMESPACE_LINE))


if __name__ == "__main__":
    unittest.main()
