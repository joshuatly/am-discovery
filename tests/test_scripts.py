"""Tests for the helper scripts in scripts/. Network is always blocked."""

import contextlib
import io
import os
import runpy
import unittest
from unittest.mock import patch

_SCRIPTS = os.path.join(os.path.dirname(__file__), "..", "scripts")


class TestBackfillAltNames(unittest.TestCase):
    def test_refuses_to_run_without_a_server_address(self):
        """It changes data on that server, so it must never pick one by itself."""
        stderr = io.StringIO()
        with (
            patch("sys.argv", ["backfill_alt_names.py"]),
            patch("urllib.request.urlopen", side_effect=AssertionError("tried to contact a server")) as urlopen,
            contextlib.redirect_stderr(stderr),
            self.assertRaises(SystemExit) as stopped,
        ):
            runpy.run_path(os.path.join(_SCRIPTS, "backfill_alt_names.py"), run_name="__main__")
        self.assertEqual(stopped.exception.code, 2)
        self.assertIn("--api-base", stderr.getvalue())
        urlopen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
