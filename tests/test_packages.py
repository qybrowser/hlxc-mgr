import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path

from core.catalog import APPS, Catalog
from tools.modules import install, pack


class PackageTest(unittest.TestCase):
    def test_replace_one_module_and_rollback(self):
        with tempfile.TemporaryDirectory() as folder:
            cwd = Path(folder)
            root = cwd / "apps"
            source = cwd / "src"
            backup = cwd / "backups"
            shutil.copytree(APPS, root)
            shutil.copytree(APPS, source)
            old = Catalog.scan(root)
            original = pack("pdd.orders", cwd, source)
            path = source / "pdd/orders/app.json"
            path.write_text(path.read_text("utf-8").replace("1.0.0", "1.1.0"), "utf-8")
            upgrade = pack("pdd.orders", cwd, source)
            _, saved = install(upgrade, root, backup)
            self.assertTrue((saved / "app.json").is_file())
            changed = Catalog.scan(root)
            self.assertEqual([key for key, rev in old.capabilities.items() if changed.capabilities[key]!=rev],
                             ["pdd.orders"])
            with self.assertRaises(ValueError):
                install(original,root,backup)
            install(original,root,backup,rollback=True)
            self.assertEqual(Catalog.scan(root).capabilities, old.capabilities)
            with zipfile.ZipFile(upgrade,"a") as archive:
                archive.writestr("../other.py","")
            with self.assertRaises(ValueError):
                install(upgrade,root,backup)
            self.assertEqual(Catalog.scan(root).capabilities, old.capabilities)
