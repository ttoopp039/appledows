"""Exercise the normal startup path with a real Qt lock in a temporary directory."""
import sys
from unittest.mock import Mock

from PySide6.QtCore import QLockFile

import main


def test_single_instance_lock_lifetime(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["PodDesk"])
    monkeypatch.setattr(main, "QStandardPaths", Mock())
    main.QStandardPaths.writableLocation.return_value = str(tmp_path)
    monkeypatch.setattr(main, "QApplication", Mock())
    monkeypatch.setattr(main, "icon", Mock())
    monkeypatch.setattr(main, "Desktop", Mock())
    monkeypatch.setattr(main, "QMessageBox", Mock())
    other = QLockFile(str(tmp_path / "instance.lock"))

    def run_loop():
        assert not other.tryLock(0)
        return 0

    main.QApplication.return_value.exec.side_effect = run_loop
    assert main.main() == 0
    main.Desktop.return_value.stop.assert_called_once()
    main.QMessageBox.information.assert_not_called()

    assert other.tryLock(0)
    try:
        assert main.main() == 0
        main.QMessageBox.information.assert_called_once()
        main.Desktop.assert_called_once()
    finally:
        other.unlock()
