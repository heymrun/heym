"""Half an emoji in a JSON value: stored as the replacement character, everything else untouched."""

import json
import unittest

from app.db.json_codec import dump_json, load_json, replace_lone_surrogates


class JsonCodecTests(unittest.TestCase):
    def test_a_lone_surrogate_becomes_the_replacement_character(self) -> None:
        for broken, repaired in (
            ("\ud800", "\ufffd"),
            ("cut \ud83d", "cut \ufffd"),
            ("\ude00 tail", "\ufffd tail"),
            ("\ud83d\ud83d\ude00", "\ufffd\U0001f600"),
            ("\ude00\ud83d", "\ufffd\ufffd"),
        ):
            with self.subTest(broken=ascii(broken)):
                stored = dump_json({broken: [broken]})
                self.assertEqual(json.loads(stored), {repaired: [repaired]})
                self.assertEqual(load_json(json.dumps({broken: [broken]})), {repaired: [repaired]})
                self.assertEqual(replace_lone_surrogates(broken), repaired)

    def test_valid_text_is_stored_as_before(self) -> None:
        for value in (
            "caf\u00e9 \U0001f600\U0001f44d\U0001f3fd",
            "a literal \\ud800 in text",
            'C:\\ud83d\\new "quoted"\n\t\x00',
            {"n": 1.5, "big": 10**30, "none": None, "flag": True, "list": []},
        ):
            with self.subTest(value=ascii(value)):
                self.assertEqual(dump_json(value), json.dumps(value))
                self.assertEqual(load_json(json.dumps(value)), value)
        self.assertEqual(replace_lone_surrogates("ok \U0001f600"), "ok \U0001f600")


if __name__ == "__main__":
    unittest.main()
