"""Regression coverage for Qt CLI output under the bridge's locale."""
import json
import os
import sys
import unittest
from unittest.mock import patch

import backend


class CommandLocale(unittest.TestCase):
    def test_json_commands_use_deterministic_utf8_locale(self):
        # Exercise a real child, including a hostile inherited locale. Qt's
        # ASCII-locale warning otherwise precedes the JSON on stdout.
        script = ('import json, locale, os; '
                  'print(json.dumps({"locale": os.environ["LC_ALL"], '
                  '"encoding": locale.nl_langinfo(locale.CODESET), '
                  '"prompt": os.environ["GIT_TERMINAL_PROMPT"]}))')
        with patch.dict(os.environ, {"LC_ALL": "C", "LANG": "C"}):
            result = json.loads(backend.run([sys.executable, "-c", script]))
        self.assertEqual(result["locale"], "C.UTF-8")
        self.assertEqual(result["encoding"], "UTF-8")
        self.assertEqual(result["prompt"], "0")


if __name__ == "__main__":
    unittest.main()
