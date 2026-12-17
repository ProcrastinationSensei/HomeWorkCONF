import unittest

from config_language import ConfigSyntaxError, parse_config


class ConfigLanguageTests(unittest.TestCase):
    def test_number(self):
        self.assertEqual(parse_config("-12.5"), -12.5)

    def test_string(self):
        self.assertEqual(parse_config("'Hello, world!'"), "Hello, world!")

    def test_string_escapes(self):
        source = r"'Line 1\nLine 2\'s'"
        expected = "Line 1\nLine 2's"
        self.assertEqual(parse_config(source), expected)


    def test_extra_top_level_value(self):
        with self.assertRaisesRegex(ConfigSyntaxError, "after the root value"):
            parse_config("1.0 2.0")


if __name__ == "__main__":
    unittest.main(verbosity=2)
