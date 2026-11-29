"""Pruebas de selección, plazo y formato del proxy con HTTP simulado."""

import os
import unittest
from threading import Event
from unittest.mock import Mock, patch

import requests
from PIL import Image

import work_ocr

LOCAL = {"text": "Hola mundo", "conf": 0.9, "words": 2}


class WorkOcrTest(unittest.TestCase):
    def setUp(self):
        self.image = Image.new("RGB", (40, 30))

    @patch.dict(os.environ, {"WORK_OCR_MODE": "off", "OCR_PROXY_ENABLED": "1"}, clear=True)
    @patch("work_ocr._start")
    @patch("work_ocr.read_local", return_value=LOCAL)
    def test_off_does_not_call_proxy(self, local, start):
        self.assertEqual(work_ocr.recognize(self.image), LOCAL)
        self.assertEqual(work_ocr.read(self.image), "")
        local.assert_called_once()
        start.assert_not_called()

    def test_parallel_overlaps_and_uses_plausible_words(self):
        remote_started = Event()
        local_started = Event()

        def remote(*_):
            remote_started.set()
            self.assertTrue(local_started.wait(1))
            return "Lectura remota completa"

        def local(_):
            local_started.set()
            self.assertTrue(remote_started.wait(1))
            return dict(LOCAL, text="Hola mundo x y z q 123 !!")

        with patch("work_ocr._request", side_effect=remote), patch(
            "work_ocr.read_local", side_effect=local
        ):
            result = work_ocr.recognize(self.image, selected_mode="parallel")
        self.assertEqual(result["text"], "Lectura remota completa")

    @patch("work_ocr._request", return_value="Otra lectura")
    @patch("work_ocr.read_local", return_value=LOCAL)
    def test_parallel_prefers_local_on_tie(self, local, remote):
        self.assertEqual(work_ocr.recognize(self.image, selected_mode="parallel"), LOCAL)

    @patch("work_ocr._request", return_value="Lectura remota")
    @patch("work_ocr.read_local", return_value=LOCAL)
    def test_primary_calls_local_only_on_failure(self, local, remote):
        result = work_ocr.recognize(self.image, selected_mode="primary")
        self.assertEqual(result["text"], "Lectura remota")
        local.assert_not_called()
        remote.side_effect = requests.Timeout
        self.assertEqual(work_ocr.recognize(self.image, selected_mode="primary"), LOCAL)
        local.assert_called_once()

    @patch.dict(os.environ, {"WORK_OCR_TIMEOUT": "0.03"}, clear=True)
    @patch("work_ocr.read_local", return_value=LOCAL)
    def test_deadline_returns_local_while_remote_is_still_running(self, local):
        release = Event()

        def slow(*_):
            release.wait(1)
            return "Lectura remota más larga"

        with patch("work_ocr._request", side_effect=slow):
            try:
                self.assertEqual(work_ocr.recognize(self.image, selected_mode="parallel"), LOCAL)
            finally:
                release.set()

    @patch.dict(os.environ, {
        "WORK_OCR_URL": "http://laboratorio/v1/",
        "WORK_OCR_KEY": "prueba",
        "WORK_OCR_TIMEOUT": "30",
    }, clear=True)
    @patch("work_ocr.requests.Session")
    def test_both_models_use_one_client_and_correct_prompt(self, session):
        post = session.return_value.__enter__.return_value.post
        post.return_value = Mock(status_code=200)
        post.return_value.json.return_value = {
            "choices": [{"message": {"content": " Hola mundo\n"}, "finish_reason": "stop"}],
        }
        for engine, alias, photo_position in (
            ("glm", "glm-ocr", 0), ("deepseek", "deepseek-ocr-2", 1)
        ):
            self.assertEqual(work_ocr.read(self.image, engine=engine), "Hola mundo")
            args, kwargs = post.call_args
            self.assertEqual(args[0], "http://laboratorio/v1/chat/completions")
            self.assertEqual(kwargs["headers"], {"Authorization": "Bearer prueba"})
            self.assertLessEqual(kwargs["timeout"], 8)
            self.assertEqual(kwargs["json"]["model"], alias)
            content = kwargs["json"]["messages"][0]["content"]
            self.assertTrue(content[photo_position]["image_url"]["url"].startswith("data:image/jpeg;base64,"))


if __name__ == "__main__":
    unittest.main()
