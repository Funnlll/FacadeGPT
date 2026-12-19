from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from main import FRONTEND_DIST, app


class StaticAssetTests(unittest.TestCase):
    def test_built_javascript_is_served_as_javascript(self):
        assets_dir = FRONTEND_DIST / "assets"
        javascript_files = sorted(assets_dir.glob("*.js"))
        if not javascript_files:
            self.skipTest("Frontend build is not available")

        response = TestClient(app).get(f"/assets/{javascript_files[0].name}")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            response.headers["content-type"].startswith("application/javascript"),
            response.headers["content-type"],
        )

    def test_local_asset_cache_can_be_disabled(self):
        assets_dir = FRONTEND_DIST / "assets"
        javascript_files = sorted(assets_dir.glob("*.js"))
        if not javascript_files:
            self.skipTest("Frontend build is not available")

        with patch.dict(os.environ, {"FACADEGPT_DISABLE_ASSET_CACHE": "1"}):
            response = TestClient(app).get(f"/assets/{javascript_files[0].name}")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertNotIn("etag", response.headers)


if __name__ == "__main__":
    unittest.main()
