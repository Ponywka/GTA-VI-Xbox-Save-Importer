import hashlib
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import import_saves as importer


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.export = root / "export"
        self.export.mkdir()
        self.provider = (
            root / "7952987A" / "saves" / "0009000000000001"
            / "00000000-0000-0000-0000-00007952987a"
        )
        self.provider.mkdir(parents=True)
        self.original = self.provider / "Player~333dc56ddffd8ea0" / "v1"
        self.original.mkdir(parents=True)
        (self.original / "0").write_bytes(b"existing progress")
        raw = self.export / "raw_atoms"
        raw.mkdir()
        self.data = b"story save"
        (raw / "data.bin").write_bytes(self.data)
        self.index = {
            "title_id": importer.TITLE_ID,
            "scid": self.provider.name,
            "xuid": str(int(self.provider.parent.name, 16)),
            "blobs": [{
                "file_name": "SARC0015,savedgame",
                "display_name": "SARC0015",
                "atoms": [{
                    "atom_name": "Save Game Data",
                    "raw_relative_path": "raw_atoms/data.bin",
                    "size_bytes": len(self.data),
                    "sha256": hashlib.sha256(self.data).hexdigest(),
                }],
            }],
        }
        self.save_index()

    def save_index(self):
        (self.export / "export_manifest.json").write_text(json.dumps(self.index), encoding="utf-8")

    def test_hash_matches_existing_container(self):
        self.assertEqual(importer.folder_name("Player"), "Player~333dc56ddffd8ea0")
        self.assertEqual(
            importer.folder_name("SettingsProfileSettings"),
            "SettingsProfileSettings~0b4e25fca06268d0",
        )

    def test_import_keeps_current_saves_and_skips_existing_slot(self):
        pending = importer.plan_import(self.export, self.provider, apply=False, cross_profile=False)
        self.assertEqual(len(pending), 1)
        with patch.object(importer, "console_running", return_value=False):
            backup = importer.apply_import(self.provider, pending)
        self.assertEqual((backup / self.original.relative_to(self.provider.parent.parent) / "0").read_bytes(),
                         b"existing progress")
        self.assertEqual((self.original / "0").read_bytes(), b"existing progress")
        version = pending[0].target / "v1"
        self.assertEqual((version / "0").read_bytes(), self.data)
        self.assertEqual((version / "blobs").read_bytes(), struct.pack("<I", 1))
        self.assertEqual(
            (version / "manifest").read_bytes(),
            importer.manifest_bytes("SARC0015", "SARC0015", pending[0].atoms),
        )
        self.assertEqual(
            importer.plan_import(self.export, self.provider, apply=False, cross_profile=False), []
        )

    def test_cross_profile_needs_explicit_permission(self):
        self.index["xuid"] = "2535420935406046"
        self.save_index()
        with self.assertRaisesRegex(ValueError, "allow-cross-profile"):
            importer.plan_import(self.export, self.provider, apply=True, cross_profile=False)

    def test_rejects_modified_atom(self):
        (self.export / "raw_atoms" / "data.bin").write_bytes(b"modified")
        with self.assertRaisesRegex(ValueError, "size or hash mismatch"):
            importer.plan_import(self.export, self.provider, apply=False, cross_profile=False)

    def test_running_console_does_not_create_backup(self):
        pending = importer.plan_import(self.export, self.provider, apply=False, cross_profile=False)
        with patch.object(importer, "console_running", return_value=True):
            with self.assertRaisesRegex(RuntimeError, "Close Mystical Console"):
                importer.apply_import(self.provider, pending)
        self.assertEqual(list(self.provider.parent.parent.parent.glob("saves-backup-*")), [])


if __name__ == "__main__":
    unittest.main()
