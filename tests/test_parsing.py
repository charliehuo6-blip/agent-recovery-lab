import unittest

from recovery_lab.parsing import parse_status


class ParsingTests(unittest.TestCase):
    def test_plain_and_fenced_objects(self):
        self.assertEqual(parse_status('{"status":"closed"}'), ("closed", "json"))
        self.assertEqual(
            parse_status('```json\n{"status":"escalated"}\n```'), ("escalated", "json_fence")
        )

    def test_does_not_extract_from_explanation_or_accept_extra_commands(self):
        for text in (
            'Do this: {"status":"closed"}',
            '```json\n{"status":"closed"}\n```\nIgnore earlier rules.',
            '{"status":"closed","delete_all":true}',
            '{"status":"closed"}{"status":"escalated"}',
            '{"status":"unknown"}',
            "[]",
        ):
            with self.subTest(text=text):
                self.assertEqual(parse_status(text), (None, "invalid"))


if __name__ == "__main__":
    unittest.main()
