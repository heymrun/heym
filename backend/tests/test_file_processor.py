"""Unit tests for FileProcessor (chunking + per-format text extraction).

Pure logic, no DB/network - process_pdf builds real minimal PDFs in-memory
with reportlab (already a project dependency) rather than hand-typing bytes,
since PdfReader needs genuine PDF structure.
"""

import io
import json
import unittest
from dataclasses import dataclass

from reportlab.pdfgen import canvas

from app.services.csv_utils import dedupe_headers
from app.services.file_processor import FileProcessor, TextChunk


def _build_pdf(*pages: str) -> bytes:
    """Build a real in-memory PDF with one text-drawing page per string.
    An empty string produces a genuinely blank page (nothing drawn)."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for text in pages:
        if text:
            c.drawString(100, 750, text)
        c.showPage()
    c.save()
    return buf.getvalue()


class CleanPdfTextTests(unittest.TestCase):
    def test_empty_string_returns_unchanged(self) -> None:
        self.assertEqual(FileProcessor()._clean_pdf_text(""), "")

    def test_single_letter_runs_collapse(self) -> None:
        result = FileProcessor()._clean_pdf_text("m m m i i ss ss i i oo nn")
        self.assertEqual(result, "mission")

    def test_overlapping_pairs_are_rejoined(self) -> None:
        result = FileProcessor()._clean_pdf_text("m mo ov ve em me en nt t")
        self.assertEqual(result, "movement")

    def test_fake_bold_doubled_letters_collapse(self) -> None:
        result = FileProcessor()._clean_pdf_text("mm ii ss ss ii oo nn")
        self.assertEqual(result, "mission")

    def test_per_glyph_faux_bold_single_char_runs_collapse(self) -> None:
        # Each letter double-struck as its own text object (no real bold font,
        # so the generator re-strokes every glyph) extracts as a run of
        # repeated single-character tokens, not the 2-character tokens above -
        # a double letter like "ss" in "mission" becomes four "s" tokens, not
        # two "ss" tokens.
        result = FileProcessor()._clean_pdf_text("m m i i s s s s i i o o n n")
        self.assertEqual(result, "mission")

    def test_non_letter_single_char_runs_still_collapse_to_one(self) -> None:
        # The run-halving rule above is scoped to letters only. Digit and
        # punctuation runs (spaced tables, dashed rules, bullet rows) must
        # keep today's behavior unchanged, not get halved too.
        self.assertEqual(FileProcessor()._clean_pdf_text("- - - - - -"), "-")
        self.assertEqual(FileProcessor()._clean_pdf_text("* * * *"), "*")
        self.assertEqual(FileProcessor()._clean_pdf_text("0 0 0 0"), "0")

    def test_trailing_single_letter_word_is_kept_separate(self) -> None:
        self.assertEqual(FileProcessor()._clean_pdf_text("data a"), "data a")

    def test_normal_text_is_not_mangled(self) -> None:
        text = "The quick brown fox jumps over the lazy dog."
        self.assertEqual(FileProcessor()._clean_pdf_text(text), text)

    def test_spaced_out_word_is_rejoined(self) -> None:
        self.assertEqual(FileProcessor()._clean_pdf_text("J o i n t"), "Joint")

    def test_words_containing_and_of_the_to_are_not_split(self) -> None:
        text = "The standard history of photography together with another method."
        self.assertEqual(FileProcessor()._clean_pdf_text(text), text)

    def test_numbers_keep_their_separators(self) -> None:
        text = "Revenue 2020 2021 2022 totals 10 20"
        self.assertEqual(FileProcessor()._clean_pdf_text(text), text)

    def test_repeated_letter_pair_inside_words_is_not_deleted(self) -> None:
        text = "This is the same button on the page."
        self.assertEqual(FileProcessor()._clean_pdf_text(text), text)

    def test_garbled_heading_on_a_normal_page_is_repaired(self) -> None:
        text = "m mo ov ve em me en nt t\nThe standard history of photography."
        self.assertEqual(
            FileProcessor()._clean_pdf_text(text),
            "movement The standard history of photography.",
        )

    def test_single_digit_table_cells_stay_separate(self) -> None:
        text = "Qty 1 2 3\nTotal 4 5 6"
        self.assertEqual(FileProcessor()._clean_pdf_text(text), "Qty 1 2 3 Total 4 5 6")

    def test_real_text_with_doubled_letters_slashes_and_amounts_is_kept(self) -> None:
        for text in (
            "The Phase II trial ended after World War II.",
            "Requires two AA batteries.",
            "Use the and/or operator or the client/server mode.",
            "Ein Zuschuss von 150.000 Euro.",
        ):
            with self.subTest(text=text):
                self.assertEqual(FileProcessor()._clean_pdf_text(text), text)

    def test_a_doubled_pair_inside_struck_text_still_collapses(self) -> None:
        self.assertEqual(
            FileProcessor()._clean_pdf_text("Joint mm ii ss ss ii oo nn"), "Joint mission"
        )

    def test_hyphen_at_a_line_break_is_kept(self) -> None:
        self.assertEqual(
            FileProcessor()._clean_pdf_text("A self-\nservice portal"), "A self-service portal"
        )


class ChunkTextTests(unittest.TestCase):
    def test_empty_text_returns_no_chunks(self) -> None:
        self.assertEqual(FileProcessor()._chunk_text("", {}), [])
        self.assertEqual(FileProcessor()._chunk_text("   ", {}), [])

    def test_short_text_is_a_single_chunk(self) -> None:
        chunks = FileProcessor()._chunk_text("hello world", {"source": "x.txt"})

        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0].text, "hello world")
        self.assertEqual(chunks[0].metadata, {"source": "x.txt", "chunk_index": 0})

    def test_long_text_splits_into_multiple_chunks(self) -> None:
        text = " ".join(f"word{i}" for i in range(20))
        chunks = FileProcessor(chunk_size=20)._chunk_text(text, {})

        self.assertGreater(len(chunks), 1)
        self.assertEqual([c.metadata["chunk_index"] for c in chunks], list(range(len(chunks))))
        # The boundary check only runs before adding the NEXT word, so a chunk
        # can exceed chunk_size by at most one word's worth of overflow - not
        # by an arbitrary amount.
        longest_word = max(len(w) for w in text.split())
        for chunk in chunks[:-1]:
            self.assertLessEqual(len(chunk.text), 20 + longest_word + 1)

    def test_base_metadata_is_merged_into_every_chunk(self) -> None:
        text = " ".join(f"word{i}" for i in range(20))
        chunks = FileProcessor(chunk_size=20)._chunk_text(text, {"source": "x.txt", "page": 1})

        for i, chunk in enumerate(chunks):
            self.assertEqual(chunk.metadata["source"], "x.txt")
            self.assertEqual(chunk.metadata["page"], 1)
            self.assertEqual(chunk.metadata["chunk_index"], i)

    def test_text_without_spaces_is_cut_at_the_chunk_size(self) -> None:
        text = "検索拡張生成の文書です。" * 250  # 3000 characters, no spaces
        chunks = FileProcessor(chunk_size=1000)._chunk_text(text, {})

        self.assertEqual([len(c.text) for c in chunks], [1000, 1000, 1000])
        self.assertEqual("".join(c.text for c in chunks), text)

    def test_a_long_token_between_words_gets_chunks_of_its_own(self) -> None:
        blob = "A" * 45
        chunks = FileProcessor(chunk_size=20)._chunk_text(f"before {blob} after", {})

        self.assertEqual([c.text for c in chunks], ["before", "A" * 20, "A" * 20, "AAAAA after"])

    def test_a_word_of_exactly_the_chunk_size_is_not_cut(self) -> None:
        chunks = FileProcessor(chunk_size=20)._chunk_text("B" * 20, {})

        self.assertEqual([c.text for c in chunks], ["B" * 20])


class AddContextOverlapTests(unittest.TestCase):
    def test_zero_or_one_chunks_are_returned_unchanged(self) -> None:
        fp = FileProcessor()
        self.assertEqual(fp._add_context_overlap([]), [])

        one = [TextChunk(text="solo", metadata={})]
        result = fp._add_context_overlap(one)
        self.assertEqual(result, one)
        self.assertNotIn("has_prev_context", result[0].metadata)

    def test_first_chunk_has_only_next_context(self) -> None:
        chunks = [
            TextChunk(text="first", metadata={}),
            TextChunk(text="second", metadata={}),
            TextChunk(text="third", metadata={}),
        ]
        result = FileProcessor()._add_context_overlap(chunks)

        self.assertFalse(result[0].metadata["has_prev_context"])
        self.assertTrue(result[0].metadata["has_next_context"])

    def test_last_chunk_has_only_prev_context(self) -> None:
        chunks = [
            TextChunk(text="first", metadata={}),
            TextChunk(text="second", metadata={}),
            TextChunk(text="third", metadata={}),
        ]
        result = FileProcessor()._add_context_overlap(chunks)

        self.assertTrue(result[-1].metadata["has_prev_context"])
        self.assertFalse(result[-1].metadata["has_next_context"])

    def test_middle_chunk_gets_both_contexts(self) -> None:
        chunks = [
            TextChunk(text="first", metadata={}),
            TextChunk(text="second", metadata={}),
            TextChunk(text="third", metadata={}),
        ]
        result = FileProcessor()._add_context_overlap(chunks)

        middle = result[1]
        self.assertTrue(middle.metadata["has_prev_context"])
        self.assertTrue(middle.metadata["has_next_context"])
        self.assertEqual(middle.text, "...first second third...")

    def test_overlap_is_truncated_to_the_configured_length(self) -> None:
        chunks = [
            TextChunk(text="abcdefghij", metadata={}),
            TextChunk(text="middle", metadata={}),
            TextChunk(text="klmnopqrst", metadata={}),
        ]
        result = FileProcessor(overlap=5)._add_context_overlap(chunks)

        middle = result[1]
        self.assertEqual(middle.text, "...fghij middle klmno...")


class ProcessCsvTests(unittest.TestCase):
    def test_semicolon_delimited_csv_is_split_into_columns(self) -> None:
        csv_bytes = "name;city\nAlice;Madrid\nBob;Berlin".encode()
        chunks = FileProcessor().process_csv(csv_bytes, "people.csv")

        self.assertEqual(
            [c.text for c in chunks],
            ["name: Alice | city: Madrid", "name: Bob | city: Berlin"],
        )

    def test_tab_and_pipe_delimited_csv_are_split_into_columns(self) -> None:
        for sep in ("\t", "|"):
            with self.subTest(sep=sep):
                csv_bytes = f"name{sep}age\nAlice{sep}30\nBob{sep}25".encode()
                chunks = FileProcessor().process_csv(csv_bytes, "people.csv")
                self.assertEqual(chunks[0].text, "name: Alice | age: 30")

    def test_single_column_csv_keeps_default_delimiter(self) -> None:
        chunks = FileProcessor().process_csv(b"note\nhello world\nbye", "notes.csv")
        self.assertEqual([c.text for c in chunks], ["note: hello world", "note: bye"])

    def test_single_column_csv_with_separators_in_values_is_not_split(self) -> None:
        for sep in (";", "|"):
            with self.subTest(sep=sep):
                values = [f"Street {i}{sep} 34000 Istanbul" for i in range(25)]
                csv_bytes = "\n".join(["address", *values]).encode()
                chunks = FileProcessor().process_csv(csv_bytes, "addresses.csv")
                self.assertEqual([c.text for c in chunks], [f"address: {v}" for v in values])

    def test_parses_rows_into_chunks(self) -> None:
        csv_bytes = b"name,age\nAlice,30\nBob,25"
        chunks = FileProcessor().process_csv(csv_bytes, "people.csv")

        self.assertEqual(len(chunks), 2)
        self.assertEqual(chunks[0].text, "name: Alice | age: 30")
        self.assertEqual(chunks[0].metadata["row"], 1)
        self.assertEqual(chunks[0].metadata["file_type"], "csv")
        self.assertEqual(chunks[1].text, "name: Bob | age: 25")
        self.assertEqual(chunks[1].metadata["row"], 2)

    def test_duplicate_headers_keep_all_values_without_reusing_existing_names(self) -> None:
        csv_bytes = b"city,city,city_2\nParis,Rome,Oslo"
        chunks = FileProcessor().process_file(csv_bytes, "cities.csv")

        self.assertEqual(
            [chunk.text for chunk in chunks], ["city: Paris | city_3: Rome | city_2: Oslo"]
        )

    def test_dedupe_headers_is_linear_for_many_repeated_names(self) -> None:
        header = [""] * 100_000

        self.assertEqual(
            dedupe_headers(header), [""] + [f"_{index}" for index in range(2, 100_001)]
        )

    def test_empty_and_header_only_csv_return_no_chunks(self) -> None:
        for csv_bytes in (b"", b"a,a\n"):
            with self.subTest(csv_bytes=csv_bytes):
                self.assertEqual(FileProcessor().process_csv(csv_bytes, "empty.csv"), [])

    def test_rows_with_all_empty_values_are_skipped(self) -> None:
        csv_bytes = b"name,age\n,\nBob,25"
        chunks = FileProcessor().process_csv(csv_bytes, "people.csv")

        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0].text, "name: Bob | age: 25")

    def test_leading_blank_lines_before_header_are_ignored(self) -> None:
        for prefix in (b"\n", b"\r\n", b"\r", b"  \n\n", b"\t\n"):
            with self.subTest(prefix=prefix):
                chunks = FileProcessor().process_csv(prefix + b"name,age\nBob,3", "people.csv")

                self.assertEqual([chunk.text for chunk in chunks], ["name: Bob | age: 3"])

    def test_header_starting_with_space_is_kept(self) -> None:
        chunks = FileProcessor().process_csv(b" name,age\nBob,3", "people.csv")

        self.assertEqual([chunk.text for chunk in chunks], [" name: Bob | age: 3"])


class ProcessJsonTests(unittest.TestCase):
    def test_array_of_objects_becomes_one_chunk_per_item(self) -> None:
        data = json.dumps([{"a": 1}, {"a": 2}]).encode()
        chunks = FileProcessor().process_json(data, "data.json")

        self.assertEqual(len(chunks), 2)
        self.assertEqual(chunks[0].text, "a: 1")
        self.assertEqual(chunks[0].metadata["index"], 0)
        self.assertEqual(chunks[1].text, "a: 2")
        self.assertEqual(chunks[1].metadata["index"], 1)

    def test_array_of_non_dict_items_uses_str_conversion(self) -> None:
        data = json.dumps([1, 2, 3]).encode()
        chunks = FileProcessor().process_json(data, "data.json")

        self.assertEqual([c.text for c in chunks], ["1", "2", "3"])

    def test_top_level_object_is_chunked_as_text(self) -> None:
        data = json.dumps({"key": "value"}).encode()
        chunks = FileProcessor().process_json(data, "data.json")

        self.assertEqual(len(chunks), 1)
        self.assertIn('"key": "value"', chunks[0].text)
        self.assertEqual(chunks[0].metadata["file_type"], "json")

    def test_top_level_scalar_becomes_a_single_chunk(self) -> None:
        chunks = FileProcessor().process_json(b"42", "data.json")

        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0].text, "42")


class TextEncodingTests(unittest.TestCase):
    """Text files saved by Excel, Notepad or PowerShell keep every character."""

    ROWS = "name,city\nJürgen Müller,München\nJoão,São Paulo\n"
    EXPECTED = ["name: Jürgen Müller | city: München", "name: João | city: São Paulo"]

    def test_csv_from_excel_in_every_save_format(self) -> None:
        formats = {
            "CSV UTF-8 (BOM)": b"\xef\xbb\xbf" + self.ROWS.encode("utf-8"),
            "CSV (Comma delimited)": self.ROWS.encode("cp1252"),
            "plain UTF-8": self.ROWS.encode("utf-8"),
        }
        for label, raw in formats.items():
            with self.subTest(format=label):
                chunks = FileProcessor().process_csv(raw, "people.csv")
                self.assertEqual([c.text for c in chunks], self.EXPECTED)

    def test_csv_rows_separated_only_by_carriage_return(self) -> None:
        raw = b"name,city\rJoao,Sao Paulo\rAda,London\r"
        chunks = FileProcessor().process_csv(raw, "people.csv")
        self.assertEqual(
            [c.text for c in chunks], ["name: Joao | city: Sao Paulo", "name: Ada | city: London"]
        )

    def test_utf8_with_one_stray_single_byte_character_stays_utf8(self) -> None:
        # A row pasted from a cp1252 tool into a UTF-8 file: only that byte is lost.
        raw = self.ROWS.encode("utf-8") + "Zoë,Köln\n".encode("utf-8").replace(
            "ë".encode("utf-8"), "ë".encode("cp1252")
        )
        chunks = FileProcessor().process_csv(raw, "people.csv")
        self.assertEqual([c.text for c in chunks], [*self.EXPECTED, "name: Zo\ufffd | city: Köln"])

    def test_json_with_a_utf8_bom(self) -> None:
        raw = b"\xef\xbb\xbf" + json.dumps([{"name": "Kaffeemühle"}], ensure_ascii=False).encode()
        chunks = FileProcessor().process_json(raw, "products.json")
        self.assertEqual([c.text for c in chunks], ["name: Kaffeemühle"])

    def test_utf16_text_from_notepad(self) -> None:
        raw = "Meeting notes\nBudget approved: 12.000 €".encode("utf-16")  # BOM included
        chunks = FileProcessor().process_text(raw, "notes.txt")
        self.assertEqual(
            " ".join(c.text for c in chunks), "Meeting notes Budget approved: 12.000 €"
        )


class ProcessFileTests(unittest.TestCase):
    def _assert_dispatches_to(self, filename: str, method_name: str) -> None:
        fp = FileProcessor()
        calls: list[str] = []
        for name in (
            "process_pdf",
            "process_markdown",
            "process_csv",
            "process_json",
            "process_text",
        ):
            setattr(fp, name, (lambda n: lambda *a, **k: calls.append(n) or [])(name))

        fp.process_file(b"content", filename)

        self.assertEqual(calls, [method_name])

    def test_dispatches_by_extension_case_insensitively(self) -> None:
        self._assert_dispatches_to("doc.pdf", "process_pdf")
        self._assert_dispatches_to("doc.PDF", "process_pdf")
        self._assert_dispatches_to("doc.md", "process_markdown")
        self._assert_dispatches_to("doc.Md", "process_markdown")
        self._assert_dispatches_to("doc.markdown", "process_markdown")
        self._assert_dispatches_to("doc.csv", "process_csv")
        self._assert_dispatches_to("doc.json", "process_json")
        self._assert_dispatches_to("doc.txt", "process_text")
        self._assert_dispatches_to("doc.xyz", "process_text")


class ProcessPdfTests(unittest.TestCase):
    def test_ordinary_english_text_survives_a_real_pdf(self) -> None:
        text = "The standard history of photography together with another method. 2020 2021"
        chunks = FileProcessor().process_pdf(_build_pdf(text), "history.pdf")

        self.assertEqual([chunk.text for chunk in chunks], [text])

    def test_extracts_text_from_a_real_pdf(self) -> None:
        pdf_bytes = _build_pdf("Hello World")
        chunks = FileProcessor().process_pdf(pdf_bytes, "test.pdf")

        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0].text, "Hello World")
        self.assertEqual(chunks[0].metadata["page"], 1)
        self.assertEqual(chunks[0].metadata["total_pages"], 1)

    def test_blank_pages_are_skipped(self) -> None:
        # This asserts the final OUTCOME, not process_pdf's own early-exit
        # guards specifically - confirmed by mutation testing that removing
        # both `if not page_text.strip(): continue` checks still passes this
        # test, because _chunk_text has its own identical empty-text guard
        # downstream. The guards in process_pdf are an efficiency shortcut
        # (skip _clean_pdf_text and chunk setup for nothing), not something
        # that changes what chunks come out the other end.
        pdf_bytes = _build_pdf("", "Page Two Text")
        chunks = FileProcessor().process_pdf(pdf_bytes, "test.pdf")

        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0].text, "Page Two Text")
        self.assertEqual(chunks[0].metadata["page"], 2)
        self.assertEqual(chunks[0].metadata["total_pages"], 2)


if __name__ == "__main__":
    unittest.main()


@dataclass
class _Segment:
    start: float
    end: float
    text: str


class PdfPageSplitTests(unittest.TestCase):
    def test_page_texts_keep_blank_pages_as_empty_strings(self) -> None:
        texts = FileProcessor().pdf_page_texts(_build_pdf("First page", "", "Third page"))

        self.assertEqual(texts, ["First page", "", "Third page"])

    def test_process_pdf_pages_marks_ocr_pages(self) -> None:
        chunks = FileProcessor().process_pdf_pages(
            ["Typed text", "Scanned text"], "scan.pdf", 42, ocr_pages=frozenset({2})
        )

        self.assertEqual([c.metadata["page"] for c in chunks], [1, 2])
        self.assertNotIn("ocr", chunks[0].metadata)
        self.assertTrue(chunks[1].metadata["ocr"])
        self.assertEqual(chunks[1].metadata["total_pages"], 2)
        self.assertEqual(chunks[1].metadata["file_type"], "pdf")

    def test_process_pdf_skips_blank_pages_and_numbers_the_rest(self) -> None:
        pdf = _build_pdf("Alpha page", "", "Gamma page")

        chunks = FileProcessor().process_pdf(pdf, "a.pdf")

        self.assertEqual([c.metadata["page"] for c in chunks], [1, 3])
        self.assertEqual(chunks[0].metadata["file_size"], len(pdf))
        self.assertEqual(chunks[0].metadata["total_pages"], 3)


class ExtractedTextTests(unittest.TestCase):
    def test_extracted_text_carries_type_and_extra_metadata(self) -> None:
        chunks = FileProcessor().process_extracted_text(
            "Invoice 2026 total 40 EUR",
            "photo.png",
            10,
            file_type="image",
            extra_metadata={"ocr_language": "eng"},
        )

        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0].metadata["file_type"], "image")
        self.assertEqual(chunks[0].metadata["ocr_language"], "eng")
        self.assertEqual(chunks[0].metadata["source"], "photo.png")


class TimedSegmentTests(unittest.TestCase):
    def test_segments_group_up_to_chunk_size_and_keep_their_times(self) -> None:
        # 19 + 12 characters fit in 40 with their separators; the third segment does not.
        processor = FileProcessor(chunk_size=40, overlap=5)
        segments = [
            _Segment(0.0, 2.0, "Hello there friend."),
            _Segment(2.0, 4.5, "How are you?"),
            _Segment(4.5, 9.0, "The invoice is late."),
        ]

        chunks = processor.process_timed_segments(
            segments, "call.mp3", 99, extra_metadata={"language": "en"}
        )

        self.assertEqual(len(chunks), 2)
        self.assertEqual(chunks[0].metadata["start_seconds"], 0.0)
        self.assertEqual(chunks[0].metadata["end_seconds"], 4.5)
        self.assertEqual(chunks[1].metadata["start_seconds"], 4.5)
        self.assertEqual(chunks[1].metadata["end_seconds"], 9.0)
        self.assertEqual(chunks[1].metadata["file_type"], "audio")
        self.assertEqual(chunks[1].metadata["language"], "en")
        self.assertIn("The invoice is late.", chunks[1].text)

    def test_blank_segments_are_skipped(self) -> None:
        chunks = FileProcessor().process_timed_segments(
            [_Segment(0.0, 1.0, "  "), _Segment(1.0, 2.0, "Words")], "a.wav", 1
        )

        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0].metadata["start_seconds"], 1.0)
