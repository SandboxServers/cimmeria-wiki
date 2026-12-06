"""Contract run of the upload suite for configuration (a) (WB-14). Needs the stack up with p0-upload-a.

Run through tools/dev/test.ps1 -Contract -Pattern test_upload_config_a.py. setUpClass fails
(not skips) unless state/stack.json lists the overlay p0-upload-a. Writes evidence/p0 only.
"""

from __future__ import annotations

from tests.contract.base import ContractTest
from tests.contract.upload_suite import UploadSuite


class TestUploadConfigA(UploadSuite, ContractTest):
    CONFIG = "a"

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.require_loopback()
        cls.require_config()


if __name__ == "__main__":
    import unittest

    unittest.main()
