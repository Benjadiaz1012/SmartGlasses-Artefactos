"""Pruebas del OCR opcional con respuestas HTTP simuladas."""

import os
import unittest
from unittest.mock import Mock, patch

import requests
from PIL import Image

import work_ocr


class WorkOcrTest(unittest.TestCase):
    def setUp(self):
        self.image = Image.new("RGB", (40, 30))

    @patch("work_ocr.requests.post")
    def test_disabled_without_model(self, post):
        with patch.dict(os.environ, {"WORK_OCR_URL": "http://laboratorio"}, clear=True):
            self.assertFalse(work_ocr.enabled())
            self.assertEqual(work_ocr.read(self.image), "")
        post.assert_not_called()

    @patch.dict(os.environ, {
        "WORK_OCR_URL": "http://laboratorio/v1/",
        "WORK_OCR_MODEL": "vision",
        "WORK_OCR_KEY": "prueba",
        "WORK_OCR_TIMEOUT": "3",
    }, clear=True)
    @patch("work_ocr.requests.post")
    def test_transcription_and_timeout(self, post):
        post.return_value = Mock()
        post.return_value.json.return_value = {
            "choices": [{"message": {"content": " Hola mundo\n"}}],
        }
        self.assertEqual(work_ocr.read(self.image), "Hola mundo")
        args, kwargs = post.call_args
        self.assertEqual(args[0], "http://laboratorio/v1/chat/completions")
        self.assertEqual(kwargs["headers"], {"Authorization": "Bearer prueba"})
        self.assertEqual(kwargs["timeout"], 3)
        self.assertEqual(kwargs["json"]["model"], "vision")
        content = kwargs["json"]["messages"][0]["content"]
        self.assertTrue(content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,"))
        post.side_effect = requests.Timeout
        self.assertEqual(work_ocr.read(self.image), "")


if __name__ == "__main__":
    unittest.main()
