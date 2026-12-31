import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from validate_run_config import validate


class ConfigTests(unittest.TestCase):
    def test_explicit_timeout_multiplier(self):
        validate({'agent_timeout_multiplier': 0.003125, 'verifier': {'override_timeout_sec': 90}})

    def test_silent_agent_misconfiguration(self):
        with self.assertRaisesRegex(ValueError, 'ignored'):
            validate({'agent': {'override_timeout_sec': 90}})

    def test_cli_override_conflict(self):
        with self.assertRaisesRegex(ValueError, 'override CLI'):
            validate({'agents': [{'name': 'oracle'}]})

    def test_invalid_document(self):
        with self.assertRaises(ValueError):
            validate(None)


if __name__ == '__main__':
    unittest.main()
