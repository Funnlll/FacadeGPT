from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from services import image_client


class _FakeResponse:
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self):
        return b'{"output":{"task_id":"task-123"}}'


class ImageClientTests(unittest.TestCase):
    @patch("services.image_client.urllib.request.urlopen", return_value=_FakeResponse())
    @patch("services.image_client.dashscope_image_model", return_value="wanx2.1-t2i-turbo")
    def test_wanxiang_v2_uses_text_to_image_contract(self, _model, urlopen):
        result = image_client._submit_text_to_image_task("test-key", "facade prompt")

        request = urlopen.call_args.args[0]
        payload = json.loads(request.data.decode("utf-8"))
        self.assertTrue(request.full_url.endswith("/services/aigc/text2image/image-synthesis"))
        self.assertEqual(payload["input"]["prompt"], "facade prompt")
        self.assertIn("negative_prompt", payload["input"])
        self.assertNotIn("messages", payload["input"])
        self.assertEqual(payload["parameters"]["size"], "1024*1024")
        self.assertEqual(result["output"]["task_id"], "task-123")

    @patch("services.image_client.urllib.request.urlopen", return_value=_FakeResponse())
    def test_wan27_multimodal_edit_uses_two_images_and_bbox(self, urlopen):
        image_client._submit_multimodal_task(
            "test-key", "apply image 1 to image 2", model="wan2.7-image-pro",
            source_type="user_image", model_image="data:image/png;base64,AAA=",
            user_image="data:image/png;base64,BBB=", bbox=[10, 20, 200, 220],
        )

        request = urlopen.call_args.args[0]
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(payload["model"], "wan2.7-image-pro")
        self.assertEqual([list(item)[0] for item in payload["input"]["messages"][0]["content"]], ["image", "image", "text"])
        self.assertEqual(payload["parameters"]["bbox_list"], [[], [[10, 20, 200, 220]]])
        self.assertEqual(payload["parameters"]["size"], "2K")


if __name__ == "__main__":
    unittest.main()
