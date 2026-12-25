import hashlib
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from apps.backend.storage import DocumentStore


class DocumentStoreTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name) / "documents"
        self.store = DocumentStore(self.directory)

    def test_preserves_chinese_text_bom_crlf_combining_character_and_emoji(self):
        content = "\ufeff 中文\r\ne\u0301🙂 "
        expected_bytes = (
            b"\xef\xbb\xbf \xe4\xb8\xad\xe6\x96\x87\r\ne\xcc\x81\xf0\x9f\x99\x82 "
        )
        expected_hash = hashlib.sha256(expected_bytes).hexdigest()

        self.assertEqual(self.store.put(content), expected_hash)
        self.assertEqual((self.directory / expected_hash).read_bytes(), expected_bytes)
        self.assertEqual(self.store.put(content), expected_hash)
        self.assertEqual(len(list(self.directory.iterdir())), 1)

        normalized = content.replace("\r\n", "\n").replace("e\u0301", "é")
        self.assertNotEqual(self.store.put(normalized), expected_hash)

    def test_corrupted_existing_object_is_not_accepted(self):
        digest = self.store.put("中文内容")
        stored = self.directory / digest
        stored.write_bytes(b"corrupted")
        with self.assertRaises(OSError):
            self.store.put("中文内容")
        self.assertEqual(stored.read_bytes(), b"corrupted")

    def test_failed_atomic_publish_removes_temporary_file(self):
        with patch.object(Path, "replace", side_effect=OSError("test failure")):
            with self.assertRaises(OSError):
                self.store.put("不应留下临时文件")
        self.assertEqual(list(self.directory.iterdir()), [])
