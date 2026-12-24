import unittest

from app.services.spoken_text import detect_language, plain_text, spell_out
from app.services.text_to_speech_service import LANGUAGES


class PlainTextTests(unittest.TestCase):
    def test_markdown_marks_are_dropped_and_words_stay(self) -> None:
        text = "## Özet\n\n**Satışlar** _arttı_, bkz. [rapor](https://x.y/a_b).\n\n- Ocak\n* Şubat\n---\n> son"
        self.assertEqual(
            plain_text(text).split("\n"),
            ["Özet", "", "Satışlar arttı, bkz. rapor.", "", "Ocak", "Şubat", "", "son"],
        )

    def test_snake_case_and_arithmetic_keep_their_characters(self) -> None:
        self.assertEqual(plain_text("the field order_id is 3 - 2"), "the field order_id is 3 - 2")

    def test_code_blocks_are_not_spoken(self) -> None:
        self.assertEqual(plain_text("Before.\n```py\nprint(1)\n```\nAfter."), "Before.\n\nAfter.")

    def test_a_text_that_is_one_code_block_is_spoken(self) -> None:
        self.assertEqual(plain_text("```\nHello there.\n```"), "Hello there.")


class DetectLanguageTests(unittest.TestCase):
    def test_sentences_are_recognized(self) -> None:
        for code, text in {
            "tr": "Bu hafta satışlar arttı ve toplam ciro beklenenin üzerinde oldu.",
            "de": "Die Besprechung beginnt morgen um fünfzehn Uhr im großen Saal.",
            "en": "The meeting starts tomorrow at three in the afternoon.",
        }.items():
            with self.subTest(code=code):
                self.assertEqual(detect_language(text, LANGUAGES), code)

    def test_short_unsupported_and_wordless_texts_are_left_open(self) -> None:
        for text in (
            "Alles klar.",
            "Done.",
            "12345",
            "",
            "今天天气很好，我们下午三点在会议室开会讨论这个项目。",
        ):
            with self.subTest(text=text):
                self.assertEqual(detect_language(text, LANGUAGES), "")


class SpellOutTests(unittest.TestCase):
    def _check(self, language: str, cases: dict[str, str]) -> None:
        for text, spoken in cases.items():
            with self.subTest(language=language, text=text):
                self.assertEqual(spell_out(text, language), spoken)

    def test_amounts_follow_the_marks_of_the_language(self) -> None:
        self._check(
            "tr",
            {
                "₺1.250": "binikiyüzelli lira",
                "1.500,00 TL": "binbeşyüz TL",
                "$300": "üçyüz dolar",
                "%20 arttı": "yüzde 20 arttı",
            },
        )
        self._check("de", {"1.250 €": "eintausendzweihundertfünfzig euro"})
        self._check(
            "en",
            {
                "$1,250.75": "one thousand two hundred and fifty point seven five dollars",
                "in 1995": "in nineteen ninety-five",
            },
        )

    def test_a_space_groups_digits_only_where_that_is_written(self) -> None:
        self._check("fr", {"12 500 euros": "douze mille cinq cents euros"})
        self._check("en", {"room 12 500 people": "room 12 five hundred people"})

    def test_what_the_model_reads_well_stays_as_digits(self) -> None:
        unchanged = ("42 files", "15:30", "24.12.2026", "2026-12-24", "1.2.3", "A100", "100-200")
        self._check("en", {text: text for text in unchanged})

    def test_an_unclear_mark_is_left_alone(self) -> None:
        # 1,250 in a German text is either 1.25 or an English thousand.
        self._check("de", {"1,250": "1,250"})

    def test_phone_numbers_are_read_digit_by_digit(self) -> None:
        self._check("en", {"0301234": "0 3 0 1 2 3 4", "12345678901": "1 2 3 4 5 6 7 8 9 0 1"})

    def test_a_language_without_number_words_keeps_its_digits(self) -> None:
        self._check("bg", {"1250 лева": "1250 лева"})


if __name__ == "__main__":
    unittest.main()
