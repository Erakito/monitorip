"""Installation dans le menu Linux, dans un faux dossier personnel."""
import importlib, os, sys, tempfile, types, unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class Menu(unittest.TestCase):
    def test_install(self):
        qt = types.ModuleType("PySide6.QtWidgets")
        qt.QMessageBox = None
        fake = {"PySide6": types.ModuleType("PySide6"), "PySide6.QtWidgets": qt}
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(sys.modules, fake), \
                mock.patch.dict(os.environ, HOME=home, XDG_DATA_HOME=""):
            m = importlib.import_module("linux_menu")
            for p in m.OLD:
                os.makedirs(os.path.dirname(p), exist_ok=True)
                open(p, "w").close()
            app = os.path.join(home, "nouvelle.AppImage")
            with open(app, "w") as f:
                f.write("v2")
            with mock.patch.object(m, "refresh_desktop") as refresh:
                self.assertFalse(m.entry_is_current())
                m.install(app)
                refresh.assert_called_once()
            self.assertTrue(m.entry_is_current() and m.same_file(app, m.TARGET) and os.access(m.TARGET, os.X_OK))
            self.assertFalse(any(map(os.path.exists, m.OLD)))
            icon = next(l[5:] for l in m.entry_text().splitlines() if l.startswith("Icon="))
            self.assertTrue(icon.startswith(home) and os.path.getsize(icon) > 1000)


if __name__ == "__main__":
    unittest.main()
