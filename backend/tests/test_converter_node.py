import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import patch

from app.services import (
    file_conversion_service,
    ocr_service,
    speech_to_text_service,
    text_to_speech_service,
)
from app.services.node_execution.base import NodeExecutionContext
from app.services.node_execution.nodes import converter_node
from app.services.workflow_dsl_prompt import WORKFLOW_DSL_SYSTEM_PROMPT
from app.services.workflow_executor import WorkflowExecutor

_FILE_UUID = uuid.UUID("11111111-2222-3333-4444-555555555555")
_NEW_FILE_UUID = uuid.UUID("22222222-3333-4444-5555-666666666666")
_OWNER_UUID = uuid.UUID("99999999-8888-7777-6666-555555555555")
_WORKFLOW_UUID = uuid.UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")


class _FakeSession:
    """Stand-in for the executor's synchronous SQLAlchemy session."""

    def __enter__(self) -> "_FakeSession":
        return self

    def __exit__(self, *_exc: object) -> bool:
        return False

    def commit(self) -> None:
        pass


def _ctx(node_data: dict, source_value: object) -> NodeExecutionContext:
    # The handler resolves `source` via the executor; the stub returns the
    # provided value regardless of the template, and also serves as the
    # first-visible-input fallback when `source` is empty.
    executor = SimpleNamespace(
        resolve_expression=lambda _expr, *_a, **_k: source_value,
        _first_visible_input=lambda _inputs: source_value,
        evaluate_message_template=lambda expr, *_a, **_k: expr.replace("$pages", "2-4"),
    )
    return NodeExecutionContext(
        executor=executor,
        node_id="conv_1",
        inputs={},
        allow_branch_skip=False,
        start_time=0.0,
        node={"id": "conv_1"},
        node_type="converter",
        node_data=node_data,
        node_label="conv1",
    )


class CsvToJsonTests(unittest.TestCase):
    def test_header_rows_become_dicts(self) -> None:
        output = converter_node.execute(
            _ctx({"conversion": "csvToJson", "source": "$in"}, "name,age\nAda,36\nGrace,45")
        )

        self.assertEqual(output["conversion"], "csvToJson")
        self.assertEqual(
            output["result"],
            [{"name": "Ada", "age": "36"}, {"name": "Grace", "age": "45"}],
        )

    def test_without_header_returns_lists(self) -> None:
        output = converter_node.execute(
            _ctx({"conversion": "csvToJson", "hasHeader": False}, "Ada,36\nGrace,45")
        )

        self.assertEqual(output["result"], [["Ada", "36"], ["Grace", "45"]])

    def test_quoted_field_with_delimiter(self) -> None:
        output = converter_node.execute(
            _ctx({"conversion": "csvToJson"}, 'name,note\n"Smith, Jr.",hi')
        )

        self.assertEqual(output["result"], [{"name": "Smith, Jr.", "note": "hi"}])

    def test_quoted_field_with_embedded_newline(self) -> None:
        output = converter_node.execute(
            _ctx({"conversion": "csvToJson"}, 'name,note\nAda,"line1\nline2"')
        )

        self.assertEqual(output["result"], [{"name": "Ada", "note": "line1\nline2"}])

    def test_crlf_is_preserved_in_quoted_field(self) -> None:
        output = converter_node.execute(
            _ctx({"conversion": "csvToJson"}, 'name,note\r\nAda,"line1\r\nline2"\r\n')
        )

        self.assertEqual(output["result"], [{"name": "Ada", "note": "line1\r\nline2"}])

    def test_carriage_return_separates_records_and_is_preserved_in_quotes(self) -> None:
        output = converter_node.execute(
            _ctx({"conversion": "csvToJson"}, 'name,note\rAda,"line1\rline2"\rGrace,hi\r')
        )

        self.assertEqual(
            output["result"],
            [{"name": "Ada", "note": "line1\rline2"}, {"name": "Grace", "note": "hi"}],
        )

    def test_custom_delimiter(self) -> None:
        output = converter_node.execute(
            _ctx({"conversion": "csvToJson", "delimiter": ";"}, "name;age\nAda;36")
        )

        self.assertEqual(output["result"], [{"name": "Ada", "age": "36"}])

    def test_ragged_row_fills_missing_with_empty_string(self) -> None:
        output = converter_node.execute(_ctx({"conversion": "csvToJson"}, "name,age\nAda"))

        self.assertEqual(output["result"], [{"name": "Ada", "age": ""}])

    def test_empty_input_returns_empty_list(self) -> None:
        output = converter_node.execute(_ctx({"conversion": "csvToJson"}, ""))

        self.assertEqual(output["result"], [])

    def test_csv_to_json_is_the_default_conversion(self) -> None:
        output = converter_node.execute(_ctx({}, "name\nAda"))

        self.assertEqual(output["conversion"], "csvToJson")
        self.assertEqual(output["result"], [{"name": "Ada"}])

    def test_leading_utf8_bom_is_stripped(self) -> None:
        output = converter_node.execute(_ctx({"conversion": "csvToJson"}, "\ufeffname,age\nAda,36"))

        # The first key is "name", not the BOM-prefixed variant.
        self.assertEqual(output["result"], [{"name": "Ada", "age": "36"}])

    def test_duplicate_headers_are_made_unique(self) -> None:
        output = converter_node.execute(_ctx({"conversion": "csvToJson"}, "a,a\n1,2"))

        self.assertEqual(output["result"], [{"a": "1", "a_2": "2"}])

    def test_dedupe_does_not_collide_with_existing_column(self) -> None:
        # The generated suffix must skip a real "a_2" column so no value is lost.
        output = converter_node.execute(_ctx({"conversion": "csvToJson"}, "a,a,a_2\n1,2,3"))

        self.assertEqual(output["result"], [{"a": "1", "a_3": "2", "a_2": "3"}])

    def test_tab_delimiter_via_escape(self) -> None:
        output = converter_node.execute(
            _ctx({"conversion": "csvToJson", "delimiter": "\\t"}, "name\tage\nAda\t36")
        )

        self.assertEqual(output["result"], [{"name": "Ada", "age": "36"}])

    def test_trim_values_default_strips_whitespace(self) -> None:
        output = converter_node.execute(_ctx({"conversion": "csvToJson"}, "name, age\nAda , 36"))

        # Header keys and cell values are trimmed by default.
        self.assertEqual(output["result"], [{"name": "Ada", "age": "36"}])

    def test_trim_values_false_keeps_whitespace(self) -> None:
        output = converter_node.execute(
            _ctx({"conversion": "csvToJson", "trimValues": False}, "name, age\nAda , 36")
        )

        self.assertEqual(output["result"], [{"name": "Ada ", " age": " 36"}])


class CsvBlankLineTests(unittest.TestCase):
    """A blank line is no row, as csv.DictReader treats it."""

    ROWS = [{"name": "Ada", "age": "36"}, {"name": "Bob", "age": "40"}]

    def _rows(self, text: str, **data: object) -> object:
        return converter_node.execute(_ctx({"conversion": "csvToJson", **data}, text))["result"]

    def test_blank_lines_between_and_after_rows_are_skipped(self) -> None:
        self.assertEqual(self._rows("name,age\nAda,36\n\nBob,40\n\n"), self.ROWS)
        self.assertEqual(self._rows("name,age\r\nAda,36\r\n\r\nBob,40\r\n"), self.ROWS)

    def test_a_blank_first_line_does_not_become_the_header(self) -> None:
        self.assertEqual(self._rows("\nname,age\nAda,36\nBob,40"), self.ROWS)

    def test_without_a_header_blank_lines_are_skipped(self) -> None:
        self.assertEqual(
            self._rows("Ada,36\n\nBob,40\n", hasHeader=False), [["Ada", "36"], ["Bob", "40"]]
        )

    def test_a_row_of_empty_cells_is_kept(self) -> None:
        self.assertEqual(
            self._rows("name,age\n,\nBob,40"),
            [{"name": "", "age": ""}, {"name": "Bob", "age": "40"}],
        )


class JsonToCsvCellTests(unittest.TestCase):
    """Cells hold the JSON the input holds, not Python's repr of it."""

    def _csv(self, value: object) -> object:
        return converter_node.execute(_ctx({"conversion": "jsonToCsv"}, value))["result"]

    def test_booleans_objects_and_lists_are_written_as_json(self) -> None:
        self.assertEqual(
            self._csv([{"paid": True, "void": False, "meta": {"x": 1}, "tags": [1, "é"]}]),
            'paid,void,meta,tags\ntrue,false,"{""x"": 1}","[1, ""é""]"',
        )

    def test_list_rows_are_written_as_json_too(self) -> None:
        self.assertEqual(self._csv([[True, {"x": 1}], [None, 2.5]]), 'true,"{""x"": 1}"\n,2.5')

    def test_text_numbers_and_null_are_unchanged(self) -> None:
        self.assertEqual(self._csv([{"a": "x", "b": 3, "c": None}]), "a,b,c\nx,3,")


class JsonToCsvTests(unittest.TestCase):
    def test_dicts_become_csv_with_header(self) -> None:
        output = converter_node.execute(
            _ctx(
                {"conversion": "jsonToCsv"},
                [{"name": "Ada", "age": 36}, {"name": "Grace", "age": 45}],
            )
        )

        self.assertEqual(output["result"], "name,age\nAda,36\nGrace,45")

    def test_include_header_false_omits_header(self) -> None:
        output = converter_node.execute(
            _ctx(
                {"conversion": "jsonToCsv", "includeHeader": False},
                [{"name": "Ada", "age": 36}],
            )
        )

        self.assertEqual(output["result"], "Ada,36")

    def test_explicit_column_order(self) -> None:
        output = converter_node.execute(
            _ctx(
                {"conversion": "jsonToCsv", "converterColumns": "age, name"},
                [{"name": "Ada", "age": 36}],
            )
        )

        self.assertEqual(output["result"], "age,name\n36,Ada")

    def test_values_needing_quotes_are_escaped(self) -> None:
        output = converter_node.execute(
            _ctx(
                {"conversion": "jsonToCsv"},
                [{"note": 'He said "hi", loudly'}],
            )
        )

        self.assertEqual(output["result"], 'note\n"He said ""hi"", loudly"')

    def test_list_of_lists(self) -> None:
        output = converter_node.execute(_ctx({"conversion": "jsonToCsv"}, [["a", "b"], ["c", "d"]]))

        self.assertEqual(output["result"], "a,b\nc,d")

    def test_json_string_input_is_parsed(self) -> None:
        output = converter_node.execute(_ctx({"conversion": "jsonToCsv"}, '[{"name": "Ada"}]'))

        self.assertEqual(output["result"], "name\nAda")

    def test_single_dict_becomes_one_row(self) -> None:
        output = converter_node.execute(
            _ctx({"conversion": "jsonToCsv"}, {"name": "Ada", "age": 36})
        )

        self.assertEqual(output["result"], "name,age\nAda,36")

    def test_empty_list_returns_empty_string(self) -> None:
        output = converter_node.execute(_ctx({"conversion": "jsonToCsv"}, []))

        self.assertEqual(output["result"], "")

    def test_inferred_columns_merge_unique_keys_across_rows(self) -> None:
        output = converter_node.execute(
            _ctx(
                {"conversion": "jsonToCsv"},
                [{"name": "Ada", "age": 36}, {"name": "Grace", "title": "Admiral"}],
            )
        )

        self.assertEqual(output["result"], "name,age,title\nAda,36,\nGrace,,Admiral")

    def test_list_of_scalars(self) -> None:
        output = converter_node.execute(_ctx({"conversion": "jsonToCsv"}, ["first", "second"]))

        self.assertEqual(output["result"], "first\nsecond")

    def test_explicit_columns_filter_and_pad_missing_fields(self) -> None:
        output = converter_node.execute(
            _ctx(
                {"conversion": "jsonToCsv", "converterColumns": "role, age"},
                [{"name": "Ada", "age": 36}],
            )
        )

        self.assertEqual(output["result"], "role,age\n,36")

    def test_custom_delimiter(self) -> None:
        output = converter_node.execute(
            _ctx(
                {"conversion": "jsonToCsv", "delimiter": ";"},
                [{"name": "Ada", "age": 36}],
            )
        )

        self.assertEqual(output["result"], "name;age\nAda;36")

    def test_empty_string_input_returns_empty_string(self) -> None:
        output = converter_node.execute(_ctx({"conversion": "jsonToCsv"}, ""))

        self.assertEqual(output["result"], "")

    def test_a_leading_bom_is_stripped_before_parsing(self) -> None:
        output = converter_node.execute(_ctx({"conversion": "jsonToCsv"}, '\ufeff[{"a": 1}]'))

        self.assertEqual(output["result"], "a\n1")

    def test_a_json_scalar_fails_instead_of_an_empty_csv(self) -> None:
        for value in ('"text"', "123", "true", 123, True, "plain words"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    converter_node.execute(_ctx({"conversion": "jsonToCsv"}, value))

    def test_the_dsl_says_bad_json_text_fails_the_run(self) -> None:
        line = next(
            line for line in WORKFLOW_DSL_SYSTEM_PROMPT.splitlines() if "`jsonToCsv` source" in line
        )

        self.assertIn("fails the run", line)

    def test_no_source_still_gives_an_empty_csv(self) -> None:
        output = converter_node.execute(_ctx({"conversion": "jsonToCsv"}, None))

        self.assertEqual(output["result"], "")

    def test_text_that_is_not_json_fails_instead_of_an_empty_csv(self) -> None:
        # NDJSON, as export APIs return it, and a trailing comma lost every row.
        for text in ('{"a": 1}\n{"a": 2}', '[{"a": 1},]'):
            with self.subTest(text=text):
                with self.assertRaisesRegex(ValueError, "invalid JSON input"):
                    converter_node.execute(_ctx({"conversion": "jsonToCsv"}, text))


class JsonToCsvInternalTests(unittest.TestCase):
    def test_infer_fieldnames_preserves_order_and_skips_non_dicts(self) -> None:
        rows = [{"a": 1, "b": 2}, "not-a-dict", {"b": 3, "c": 4}, {"a": 5}]
        self.assertEqual(converter_node._infer_fieldnames(rows), ["a", "b", "c"])

    def test_infer_fieldnames_empty_for_no_dicts(self) -> None:
        self.assertEqual(converter_node._infer_fieldnames([]), [])
        self.assertEqual(converter_node._infer_fieldnames(["a", 1]), [])


class XmlToJsonTests(unittest.TestCase):
    def test_xml_with_attributes_and_repeated_elements_becomes_an_object(self) -> None:
        output = converter_node.execute(
            _ctx(
                {"conversion": "xmlToJson"},
                '<catalog><book id="1"><title>Ada</title></book>'
                '<book id="2"><title>Grace</title></book></catalog>',
            )
        )

        self.assertEqual(output["conversion"], "xmlToJson")
        self.assertEqual(
            output["result"],
            {
                "catalog": {
                    "book": [
                        {"@id": "1", "title": "Ada"},
                        {"@id": "2", "title": "Grace"},
                    ]
                }
            },
        )

    def test_malformed_xml_raises_a_clear_error(self) -> None:
        with self.assertRaisesRegex(ValueError, "invalid XML input"):
            converter_node.execute(_ctx({"conversion": "xmlToJson"}, "<catalog><book></catalog>"))

    def test_empty_xml_raises_a_clear_error(self) -> None:
        with self.assertRaisesRegex(ValueError, "XML input cannot be empty"):
            converter_node.execute(_ctx({"conversion": "xmlToJson"}, "  \n  "))


class JsonToXmlTests(unittest.TestCase):
    def test_object_becomes_xml(self) -> None:
        value = {
            "catalog": {
                "book": [
                    {"@id": "1", "title": "Ada"},
                    {"@id": "2", "title": "Grace"},
                ]
            }
        }

        output = converter_node.execute(_ctx({"conversion": "jsonToXml"}, value))
        parsed = converter_node.execute(_ctx({"conversion": "xmlToJson"}, output["result"]))

        self.assertEqual(output["conversion"], "jsonToXml")
        self.assertTrue(output["result"].startswith('<?xml version="1.0" encoding="utf-8"?>'))
        self.assertEqual(parsed["result"], value)

    def test_json_string_input_is_parsed(self) -> None:
        output = converter_node.execute(
            _ctx({"conversion": "jsonToXml"}, '{"person": {"name": "Ada"}}')
        )

        self.assertIn("<person><name>Ada</name></person>", output["result"])

    def test_malformed_json_raises_a_clear_error(self) -> None:
        with self.assertRaisesRegex(ValueError, "invalid JSON input"):
            converter_node.execute(_ctx({"conversion": "jsonToXml"}, '{"person":'))

    def test_json_without_one_root_element_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "exactly one root element"):
            converter_node.execute(_ctx({"conversion": "jsonToXml"}, {"first": {}, "second": {}}))


class ConverterRoundTripTests(unittest.TestCase):
    def test_build_then_parse_round_trip(self) -> None:
        rows = [{"name": "Ada", "age": "36"}, {"name": "Grace", "age": "45"}]

        csv_out = converter_node.execute(_ctx({"conversion": "jsonToCsv"}, rows))
        parsed = converter_node.execute(_ctx({"conversion": "csvToJson"}, csv_out["result"]))

        self.assertEqual(parsed["result"], rows)


class FileIdExtractionTests(unittest.TestCase):
    def test_plain_uuid_string(self) -> None:
        self.assertEqual(
            converter_node._extract_file_id("  " + str(_FILE_UUID) + " "),
            _FILE_UUID,
        )

    def test_uuid_inside_a_download_url(self) -> None:
        url = f"https://heym.example.com/api/files/{_FILE_UUID}/download"
        self.assertEqual(converter_node._extract_file_id(url), _FILE_UUID)

    def test_file_object_from_the_upload_trigger(self) -> None:
        payload = {"file": {"id": str(_FILE_UUID), "name": "scan.png"}, "uploaded_at": "now"}
        self.assertEqual(converter_node._extract_file_id(payload), _FILE_UUID)

    def test_drive_node_output_shape(self) -> None:
        self.assertEqual(
            converter_node._extract_file_id({"id": str(_FILE_UUID), "filename": "a.pdf"}),
            _FILE_UUID,
        )

    def test_first_item_of_a_list(self) -> None:
        self.assertEqual(
            converter_node._extract_file_id([{"id": str(_FILE_UUID)}]),
            _FILE_UUID,
        )

    def test_unusable_values_return_none(self) -> None:
        for value in (None, "", "not-a-file", 42, {}, {"file": {}}, []):
            self.assertIsNone(converter_node._extract_file_id(value))

    def test_direct_uuid_instance(self) -> None:
        self.assertEqual(converter_node._extract_file_id(_FILE_UUID), _FILE_UUID)

    def test_all_supported_id_keys(self) -> None:
        for key in ("file_id", "fileId", "fileID"):
            with self.subTest(key=key):
                self.assertEqual(
                    converter_node._extract_file_id({key: str(_FILE_UUID)}),
                    _FILE_UUID,
                )

    def test_supported_wrapper_keys(self) -> None:
        for key in ("result", "data"):
            with self.subTest(key=key):
                self.assertEqual(
                    converter_node._extract_file_id({key: {"id": str(_FILE_UUID)}}),
                    _FILE_UUID,
                )

    def test_id_keys_take_precedence_over_wrapper_keys(self) -> None:
        other_uuid = uuid.uuid4()
        payload = {"id": str(_FILE_UUID), "file": str(other_uuid)}
        self.assertEqual(converter_node._extract_file_id(payload), _FILE_UUID)

    def test_invalid_higher_precedence_key_falls_through(self) -> None:
        payload = {"id": "not-a-uuid", "file": str(_FILE_UUID)}
        self.assertEqual(converter_node._extract_file_id(payload), _FILE_UUID)

    def test_depth_limit_returns_none_when_exceeded(self) -> None:
        within_limit = {"file": {"file": {"file": str(_FILE_UUID)}}}
        self.assertEqual(converter_node._extract_file_id(within_limit), _FILE_UUID)

        exceeded_limit = {"file": {"file": {"file": {"file": str(_FILE_UUID)}}}}
        self.assertIsNone(converter_node._extract_file_id(exceeded_limit))

    def test_parse_uuid_helper(self) -> None:
        self.assertEqual(converter_node._parse_uuid(str(_FILE_UUID)), _FILE_UUID)
        self.assertEqual(
            converter_node._parse_uuid(f"https://example.com/{_FILE_UUID}"),
            _FILE_UUID,
        )
        self.assertIsNone(converter_node._parse_uuid(""))
        self.assertIsNone(converter_node._parse_uuid("not-a-uuid"))


class OcrConversionTests(unittest.TestCase):
    def _run(
        self,
        node_data: dict,
        *,
        file_bytes: bytes = b"\x89PNG\r\n",
        filename: str = "scan.png",
        source_value: object = None,
        ocr_result: object = None,
    ) -> tuple[dict, dict]:
        """Execute an OCR conversion with the DB and Tesseract stubbed out."""
        calls: dict = {}
        result = ocr_result or ocr_service.OcrResult(
            text="Merhaba",
            language="tur",
            encoding="utf-8",
            pages=[ocr_service.OcrPage(page=1, text="Merhaba")],
        )

        row = SimpleNamespace(
            id=_FILE_UUID,
            filename=filename,
            mime_type="image/png",
            size_bytes=len(file_bytes),
        )

        def fake_loader(_db, *, file_id, owner_id, context):
            calls["file_id"] = file_id
            calls["owner_id"] = owner_id
            return row, file_bytes

        def fake_image(data, **kwargs):
            calls["image"] = {"bytes": data, **kwargs}
            return result

        def fake_pdf(data, **kwargs):
            calls["pdf"] = {"bytes": data, **kwargs}
            return result

        ctx = _ctx(node_data, source_value)
        ctx.executor.trace_user_id = _OWNER_UUID

        with (
            patch("app.db.session.SessionLocal", return_value=_FakeSession()),
            patch("app.services.file_storage.load_readable_file_sync", side_effect=fake_loader),
            patch.object(ocr_service, "image_to_text", side_effect=fake_image),
            patch.object(ocr_service, "pdf_to_text", side_effect=fake_pdf),
        ):
            output = converter_node.execute(ctx)

        return output, calls

    def test_image_to_text_reads_the_referenced_file(self) -> None:
        output, calls = self._run(
            {
                "conversion": "imageToText",
                "converterFileId": "$Upload.file.id",
                "ocrLanguage": "tur",
            },
            source_value=str(_FILE_UUID),
        )

        self.assertEqual(calls["file_id"], _FILE_UUID)
        self.assertEqual(calls["owner_id"], _OWNER_UUID)
        self.assertEqual(calls["image"]["language"], "tur")
        self.assertEqual(output["conversion"], "imageToText")
        self.assertEqual(output["result"], "Merhaba")
        self.assertEqual(output["language"], "tur")
        self.assertEqual(output["encoding"], "utf-8")
        self.assertEqual(output["page_count"], 1)
        self.assertEqual(output["pages"], [{"page": 1, "text": "Merhaba"}])
        self.assertEqual(output["file"]["filename"], "scan.png")

    def test_language_defaults_to_auto(self) -> None:
        _, calls = self._run(
            {"conversion": "imageToText"},
            source_value={"file": {"id": str(_FILE_UUID)}},
        )

        self.assertEqual(calls["image"]["language"], "auto")
        self.assertEqual(calls["image"]["encoding"], "utf-8")
        self.assertEqual(calls["image"]["psm"], "3")
        self.assertTrue(calls["image"]["normalize_unicode"])

    def test_custom_language_option_uses_the_free_text_codes(self) -> None:
        _, calls = self._run(
            {
                "conversion": "imageToText",
                "ocrLanguage": "custom",
                "ocrLanguageCustom": "eng+tur",
            },
            source_value=str(_FILE_UUID),
        )

        self.assertEqual(calls["image"]["language"], "eng+tur")

    def test_custom_language_without_codes_falls_back_to_auto(self) -> None:
        _, calls = self._run(
            {"conversion": "imageToText", "ocrLanguage": "custom", "ocrLanguageCustom": "  "},
            source_value=str(_FILE_UUID),
        )

        self.assertEqual(calls["image"]["language"], "auto")

    def test_encoding_and_normalization_options_are_forwarded(self) -> None:
        _, calls = self._run(
            {
                "conversion": "imageToText",
                "ocrEncoding": "cp1254",
                "ocrPsm": "6",
                "ocrNormalizeUnicode": False,
            },
            source_value=str(_FILE_UUID),
        )

        self.assertEqual(calls["image"]["encoding"], "cp1254")
        self.assertEqual(calls["image"]["psm"], "6")
        self.assertFalse(calls["image"]["normalize_unicode"])

    def test_pdf_to_text_forwards_dpi_and_page_range(self) -> None:
        output, calls = self._run(
            {"conversion": "pdfToText", "ocrDpi": "150", "ocrPageRange": "2-3"},
            file_bytes=b"%PDF-1.7\n...",
            filename="invoice.pdf",
            source_value=str(_FILE_UUID),
        )

        self.assertEqual(calls["pdf"]["dpi"], 150)
        self.assertEqual(calls["pdf"]["page_range"], "2-3")
        self.assertEqual(output["conversion"], "pdfToText")

    def test_page_range_expression_is_evaluated(self) -> None:
        _, calls = self._run(
            {"conversion": "pdfToText", "ocrPageRange": "$pages"},
            file_bytes=b"%PDF-1.7\n",
            filename="doc.pdf",
            source_value=str(_FILE_UUID),
        )

        self.assertEqual(calls["pdf"]["page_range"], "2-4")

    def test_pdf_conversion_rejects_a_non_pdf_file(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            self._run(
                {"conversion": "pdfToText"},
                file_bytes=b"\x89PNG\r\n",
                source_value=str(_FILE_UUID),
            )
        self.assertIn("not a PDF", str(ctx.exception))

    def test_image_conversion_rejects_a_pdf_file(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            self._run(
                {"conversion": "imageToText"},
                file_bytes=b"%PDF-1.7\n",
                filename="doc.pdf",
                source_value=str(_FILE_UUID),
            )
        self.assertIn("pdfToText", str(ctx.exception))

    def test_missing_file_reference_raises(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            self._run({"conversion": "imageToText"}, source_value="no file here")
        self.assertIn("Heym file is required", str(ctx.exception))

    def test_missing_owner_context_raises(self) -> None:
        ctx = _ctx({"conversion": "imageToText"}, str(_FILE_UUID))
        ctx.executor.trace_user_id = None

        with self.assertRaises(ValueError) as raised:
            converter_node.execute(ctx)
        self.assertIn("owner context", str(raised.exception))

    def test_invalid_language_is_rejected_before_any_file_read(self) -> None:
        with self.assertRaises(ValueError):
            self._run(
                {"conversion": "imageToText", "ocrLanguage": "tur; rm -rf /"},
                source_value=str(_FILE_UUID),
            )


class AudioToTextTests(unittest.TestCase):
    def _run(self, node_data: dict, *, source_value: object = None) -> tuple[dict, dict]:
        """Execute a voice transcription with the DB and Whisper stubbed out."""
        calls: dict = {}
        row = SimpleNamespace(
            id=_FILE_UUID, filename="note.ogg", mime_type="audio/ogg", size_bytes=9
        )

        def fake_loader(_db, *, file_id, owner_id, context):
            calls["file_id"] = file_id
            calls["owner_id"] = owner_id
            return row, b"OggS-data"

        def fake_transcribe(data, **kwargs):
            calls["audio"] = {"bytes": data, **kwargs}
            return speech_to_text_service.SttResult(
                text="Merhaba dünya",
                language="tr",
                duration_seconds=3.5,
                segments=[speech_to_text_service.SttSegment(0.0, 3.5, "Merhaba dünya")],
            )

        ctx = _ctx(node_data, source_value)
        ctx.executor.trace_user_id = _OWNER_UUID

        with (
            patch("app.db.session.SessionLocal", return_value=_FakeSession()),
            patch("app.services.file_storage.load_readable_file_sync", side_effect=fake_loader),
            patch.object(speech_to_text_service, "audio_to_text", side_effect=fake_transcribe),
        ):
            output = converter_node.execute(ctx)

        return output, calls

    def test_audio_to_text_reads_the_referenced_file(self) -> None:
        output, calls = self._run(
            {"conversion": "audioToText", "converterFileId": "$Upload.file.id"},
            source_value=str(_FILE_UUID),
        )

        self.assertEqual(calls["file_id"], _FILE_UUID)
        self.assertEqual(calls["owner_id"], _OWNER_UUID)
        self.assertEqual(calls["audio"]["bytes"], b"OggS-data")
        self.assertEqual(calls["audio"]["filename"], "note.ogg")
        self.assertEqual(calls["audio"]["language"], "auto")
        self.assertEqual(
            output,
            {
                "result": "Merhaba dünya",
                "conversion": "audioToText",
                "language": "tr",
                "duration_seconds": 3.5,
                "segments": [{"start": 0.0, "end": 3.5, "text": "Merhaba dünya"}],
                "file": {
                    "id": str(_FILE_UUID),
                    "filename": "note.ogg",
                    "mime_type": "audio/ogg",
                    "size_bytes": 9,
                },
            },
        )

    def test_selected_language_is_forwarded(self) -> None:
        _, calls = self._run(
            {"conversion": "audioToText", "sttLanguage": "TR"},
            source_value={"file": {"id": str(_FILE_UUID)}},
        )
        self.assertEqual(calls["audio"]["language"], "tr")

    def test_custom_language_option_uses_the_free_text_code(self) -> None:
        _, calls = self._run(
            {"conversion": "audioToText", "sttLanguage": "custom", "sttLanguageCustom": "yue"},
            source_value=str(_FILE_UUID),
        )
        self.assertEqual(calls["audio"]["language"], "yue")

    def test_custom_language_without_a_code_falls_back_to_auto(self) -> None:
        _, calls = self._run(
            {"conversion": "audioToText", "sttLanguage": "custom", "sttLanguageCustom": " "},
            source_value=str(_FILE_UUID),
        )
        self.assertEqual(calls["audio"]["language"], "auto")

    def test_ocr_language_does_not_leak_into_transcription(self) -> None:
        _, calls = self._run(
            {"conversion": "audioToText", "ocrLanguage": "tur"},
            source_value=str(_FILE_UUID),
        )
        self.assertEqual(calls["audio"]["language"], "auto")

    def test_invalid_language_is_rejected_before_any_file_read(self) -> None:
        with self.assertRaises(ValueError):
            self._run(
                {"conversion": "audioToText", "sttLanguage": "tr; rm -rf /"},
                source_value=str(_FILE_UUID),
            )

    def test_missing_file_reference_raises(self) -> None:
        with self.assertRaises(ValueError) as raised:
            self._run({"conversion": "audioToText"}, source_value="not-a-file")
        self.assertIn("a Heym file is required", str(raised.exception))

    def test_missing_owner_context_raises(self) -> None:
        ctx = _ctx({"conversion": "audioToText"}, str(_FILE_UUID))
        with self.assertRaises(ValueError) as raised:
            converter_node.execute(ctx)
        self.assertIn("no owner context", str(raised.exception))


class TextToAudioTests(unittest.TestCase):
    """Runs the node in the real executor with the voice and the DB stubbed out."""

    def _run(self, *, owner: uuid.UUID | None = _OWNER_UUID, **data: object) -> tuple[object, dict]:
        calls: dict = {}

        def fake_speak(text, **kwargs):
            calls["speech"] = {"text": text, **kwargs}
            return text_to_speech_service.TtsResult(
                content=b"ID3-audio",
                mime_type="audio/mpeg",
                audio_format=kwargs["audio_format"],
                language="tr",
                voice=kwargs["voice"],
                duration_seconds=2.5,
            )

        def fake_store(_db, **kwargs):
            calls["store"] = kwargs
            return SimpleNamespace(id=_NEW_FILE_UUID), "tok_abc"

        nodes = [
            {
                "id": "set_1",
                "type": "set",
                "data": {
                    "label": "Order",
                    "mappings": [
                        {"key": "text", "value": "Siparişiniz hazır"},
                        {"key": "count", "value": "3"},
                    ],
                },
            },
            {
                "id": "conv_1",
                "type": "converter",
                "data": {"label": "speak", "conversion": "textToAudio", **data},
            },
        ]
        edges = [{"id": "e1", "source": "set_1", "target": "conv_1"}]
        executor = WorkflowExecutor(nodes=nodes, edges=edges, trace_user_id=owner)
        with (
            patch("app.db.session.SessionLocal", return_value=_FakeSession()),
            patch("app.services.file_storage.store_file_sync", side_effect=fake_store),
            patch.object(text_to_speech_service, "text_to_audio", side_effect=fake_speak),
        ):
            result = executor.execute(_WORKFLOW_UUID, {})
        return next(r for r in result.node_results if r["node_id"] == "conv_1"), calls

    def test_words_and_expressions_are_spoken_into_a_drive_file(self) -> None:
        node, calls = self._run(
            source="$Order.text, $Order.count adet.",
            ttsLanguage="tr",
            ttsVoice="M2",
            ttsFormat="mp3",
        )

        self.assertEqual(node["status"], "success", node)
        self.assertEqual(
            calls["speech"],
            {
                "text": "Siparişiniz hazır, 3 adet.",
                "language": "tr",
                "voice": "M2",
                "audio_format": "mp3",
            },
        )
        store = calls["store"]
        self.assertEqual(store["owner_id"], _OWNER_UUID)
        self.assertEqual(store["file_bytes"], b"ID3-audio")
        self.assertEqual((store["filename"], store["mime_type"]), ("speak.mp3", "audio/mpeg"))
        output = node["output"]
        self.assertEqual(output["id"], str(_NEW_FILE_UUID))
        self.assertIn("tok_abc", output["download_url"])
        self.assertEqual(output["size_bytes"], 9)
        self.assertEqual(output["result"]["id"], output["id"])
        self.assertEqual(
            (output["language"], output["voice"], output["duration_seconds"]), ("tr", "M2", 2.5)
        )

    def test_blank_fields_detect_the_language_and_use_the_first_input(self) -> None:
        node, calls = self._run(source="", ttsLanguage="", ttsVoice="", ttsFormat="")
        self.assertEqual(node["status"], "success", node)
        self.assertEqual(
            calls["speech"],
            {
                "text": "Siparişiniz hazır",
                "language": "auto",
                "voice": "F1",
                "audio_format": "mp3",
            },
        )

    def test_unknown_choices_fail_before_anything_is_spoken(self) -> None:
        for field, value in (("ttsLanguage", "zh"), ("ttsVoice", "X9"), ("ttsFormat", "ogg")):
            with self.subTest(field=field):
                node, calls = self._run(source="Hello", **{field: value})
                self.assertEqual(node["status"], "error")
                self.assertEqual(calls, {})

    def test_a_run_without_an_owner_has_no_drive_to_store_in(self) -> None:
        node, calls = self._run(owner=None, source="Hello")
        self.assertEqual(node["status"], "error")
        self.assertIn("no owner context", str(node.get("error")))
        self.assertEqual(calls, {})

    def test_the_prompt_names_every_field_and_voice(self) -> None:
        for name in ("textToAudio", "ttsLanguage", "ttsVoice", "ttsFormat", "F1", "M5"):
            self.assertIn(name, WORKFLOW_DSL_SYSTEM_PROMPT)


class FileConvertTests(unittest.TestCase):
    def _run(
        self,
        node_data: dict,
        *,
        src_bytes: bytes = b"# hello",
        src_mime: str = "text/markdown",
        filename: str = "doc.md",
        source_value: object = None,
    ) -> tuple[dict, dict]:
        """Execute a fileConvert with the DB and the conversion engines stubbed out."""
        from app.services import file_conversion_service

        calls: dict = {}
        src_row = SimpleNamespace(
            id=_FILE_UUID,
            filename=filename,
            mime_type=src_mime,
            size_bytes=len(src_bytes),
        )
        new_row = SimpleNamespace(id=_NEW_FILE_UUID)

        def fake_loader(_db, *, file_id, owner_id, context):
            calls["file_id"] = file_id
            calls["owner_id"] = owner_id
            return src_row, src_bytes

        def fake_convert(**kwargs):
            calls["convert"] = kwargs
            return file_conversion_service.ConvertedFile(
                content=b"<h1>hello</h1>",
                filename="doc.html",
                mime_type="text/html",
            )

        def fake_store(_db, **kwargs):
            calls["store"] = kwargs
            return new_row, "tok_abc"

        ctx = _ctx(node_data, source_value)
        ctx.executor.trace_user_id = _OWNER_UUID
        ctx.executor.workflow_id = _WORKFLOW_UUID
        ctx.executor._base_url = "https://heym.example.com"

        with (
            patch("app.db.session.SessionLocal", return_value=_FakeSession()),
            patch("app.services.file_storage.load_readable_file_sync", side_effect=fake_loader),
            patch("app.services.file_storage.store_file_sync", side_effect=fake_store),
            patch.object(file_conversion_service, "convert_file", side_effect=fake_convert),
        ):
            output = converter_node.execute(ctx)

        return output, calls

    def test_converts_and_stores_a_new_file(self) -> None:
        output, calls = self._run(
            {
                "conversion": "fileConvert",
                "converterFileId": "$Upload.file.id",
                "converterTargetFormat": "html",
                "label": "toHtml",
            },
            source_value=str(_FILE_UUID),
        )

        self.assertEqual(calls["file_id"], _FILE_UUID)
        self.assertEqual(calls["convert"]["target_format"], "html")
        self.assertEqual(calls["convert"]["src_mime"], "text/markdown")
        self.assertEqual(calls["convert"]["src_filename"], "doc.md")

        self.assertEqual(calls["store"]["filename"], "doc.html")
        self.assertEqual(calls["store"]["mime_type"], "text/html")
        self.assertEqual(calls["store"]["owner_id"], _OWNER_UUID)
        self.assertEqual(calls["store"]["workflow_id"], _WORKFLOW_UUID)
        self.assertEqual(calls["store"]["source_node_label"], "toHtml")

        self.assertEqual(output["conversion"], "fileConvert")
        self.assertEqual(output["status"], "success")
        self.assertEqual(output["id"], str(_NEW_FILE_UUID))
        self.assertEqual(output["filename"], "doc.html")
        self.assertEqual(output["mime_type"], "text/html")
        self.assertEqual(output["size_bytes"], len(b"<h1>hello</h1>"))
        self.assertEqual(output["download_url"], "https://heym.example.com/api/files/dl/tok_abc")
        self.assertEqual(output["result"]["id"], str(_NEW_FILE_UUID))
        self.assertEqual(output["source_file"]["filename"], "doc.md")

    def test_target_format_is_normalized(self) -> None:
        _, calls = self._run(
            {"conversion": "fileConvert", "converterTargetFormat": "  HTML  "},
            source_value=str(_FILE_UUID),
        )

        self.assertEqual(calls["convert"]["target_format"], "html")

    def test_target_format_expression_is_evaluated(self) -> None:
        _, calls = self._run(
            {"conversion": "fileConvert", "converterTargetFormat": "$pages"},
            source_value=str(_FILE_UUID),
        )

        # The stub executor rewrites "$pages" to "2-4"; only the evaluation matters here.
        self.assertEqual(calls["convert"]["target_format"], "2-4")

    def test_missing_target_format_raises(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            self._run({"conversion": "fileConvert"}, source_value=str(_FILE_UUID))
        self.assertIn("target format is required", str(ctx.exception))

    def test_missing_file_reference_raises(self) -> None:
        with self.assertRaises(ValueError) as ctx:
            self._run(
                {"conversion": "fileConvert", "converterTargetFormat": "html"},
                source_value="nothing here",
            )
        self.assertIn("Heym file is required", str(ctx.exception))

    def test_missing_owner_context_raises(self) -> None:
        ctx = _ctx({"conversion": "fileConvert", "converterTargetFormat": "html"}, str(_FILE_UUID))
        ctx.executor.trace_user_id = None

        with self.assertRaises(ValueError) as raised:
            converter_node.execute(ctx)
        self.assertIn("owner context", str(raised.exception))


class ConverterRealExecutorFileResolutionTests(unittest.TestCase):
    """End-to-end expression resolution through WorkflowExecutor for Converter inputs."""

    def _upload_trigger_node(self, node_id: str = "upload_1") -> dict:
        return {
            "id": node_id,
            "type": "fileUploadTrigger",
            "data": {
                "label": "Upload",
                "_initial_inputs": {
                    "file": {
                        "id": str(_FILE_UUID),
                        "name": "scan.png",
                        "mime": "image/png",
                        "size": 6,
                        "download_url": f"https://heym.example.com/api/files/{_FILE_UUID}",
                    },
                    "uploaded_at": "2026-12-01T00:00:00+00:00",
                },
            },
        }

    def _default_converter_data(self, **overrides: object) -> dict:
        return {
            "label": "converter",
            "conversion": "csvToJson",
            "source": "$input.text",
            "converterFileId": "",
            "converterTargetFormat": "",
            **overrides,
        }

    def _run_workflow(
        self,
        nodes: list[dict],
        edges: list[dict],
        *,
        file_bytes: bytes = b"\x89PNG\r\n",
        filename: str = "scan.png",
        mime_type: str = "image/png",
    ) -> tuple[object, dict]:
        calls: dict = {}
        src_row = SimpleNamespace(
            id=_FILE_UUID,
            filename=filename,
            mime_type=mime_type,
            size_bytes=len(file_bytes),
        )
        new_row = SimpleNamespace(id=_NEW_FILE_UUID)

        def fake_loader(_db, *, file_id, owner_id, context):
            calls["file_id"] = file_id
            calls["owner_id"] = owner_id
            return src_row, file_bytes

        def fake_image(_data, **_kwargs):
            return ocr_service.OcrResult(
                text="Hello",
                language="eng",
                encoding="utf-8",
                pages=[ocr_service.OcrPage(page=1, text="Hello")],
            )

        def fake_pdf(_data, **_kwargs):
            return ocr_service.OcrResult(
                text="PDF text",
                language="eng",
                encoding="utf-8",
                pages=[ocr_service.OcrPage(page=1, text="PDF text")],
            )

        def fake_audio(_data, **_kwargs):
            return speech_to_text_service.SttResult(
                text="Transcript",
                language="en",
                duration_seconds=1.0,
                segments=[speech_to_text_service.SttSegment(0.0, 1.0, "Transcript")],
            )

        def fake_convert(**_kwargs):
            return file_conversion_service.ConvertedFile(
                content=b"<h1>hello</h1>",
                filename="doc.html",
                mime_type="text/html",
            )

        def fake_store(_db, **_kwargs):
            return new_row, "tok_abc"

        executor = WorkflowExecutor(nodes=nodes, edges=edges, trace_user_id=_OWNER_UUID)
        with (
            patch("app.db.session.SessionLocal", return_value=_FakeSession()),
            patch("app.services.file_storage.load_readable_file_sync", side_effect=fake_loader),
            patch("app.services.file_storage.store_file_sync", side_effect=fake_store),
            patch.object(ocr_service, "image_to_text", side_effect=fake_image),
            patch.object(ocr_service, "pdf_to_text", side_effect=fake_pdf),
            patch.object(speech_to_text_service, "audio_to_text", side_effect=fake_audio),
            patch.object(file_conversion_service, "convert_file", side_effect=fake_convert),
        ):
            result = executor.execute(_WORKFLOW_UUID, {})

        return result, calls

    def test_upload_trigger_to_default_file_converter_uses_first_input_fallback(self) -> None:
        cases = [
            ("imageToText", b"\x89PNG\r\n", "scan.png", "image/png", {}),
            ("pdfToText", b"%PDF-1.7\n", "doc.pdf", "application/pdf", {}),
            ("audioToText", b"OggS-data", "note.ogg", "audio/ogg", {}),
            (
                "fileConvert",
                b"# hello",
                "doc.md",
                "text/markdown",
                {"converterTargetFormat": "html"},
            ),
        ]
        for conversion, file_bytes, filename, mime_type, extra in cases:
            with self.subTest(conversion=conversion):
                nodes = [
                    self._upload_trigger_node(),
                    {
                        "id": "conv_1",
                        "type": "converter",
                        "data": self._default_converter_data(conversion=conversion, **extra),
                    },
                ]
                edges = [{"id": "e1", "source": "upload_1", "target": "conv_1"}]
                result, calls = self._run_workflow(
                    nodes,
                    edges,
                    file_bytes=file_bytes,
                    filename=filename,
                    mime_type=mime_type,
                )

                self.assertEqual(result.status, "success")
                self.assertEqual(calls["file_id"], _FILE_UUID)
                conv_result = next(r for r in result.node_results if r["node_id"] == "conv_1")
                self.assertEqual(conv_result["status"], "success")

    def test_empty_file_field_tries_default_source_drive_link_before_first_input(self) -> None:
        link = f"https://heym.example.com/api/files/{_FILE_UUID}/download"
        nodes = [
            {
                "id": "set_1",
                "type": "set",
                "data": {
                    "label": "SourceNode",
                    "mappings": [
                        {"key": "text", "value": link},
                        {"key": "file_id", "value": str(_NEW_FILE_UUID)},
                    ],
                },
            },
            {
                "id": "conv_1",
                "type": "converter",
                "data": self._default_converter_data(conversion="imageToText"),
            },
        ]
        edges = [{"id": "e1", "source": "set_1", "target": "conv_1"}]
        result, calls = self._run_workflow(nodes, edges)

        self.assertEqual(result.status, "success")
        self.assertEqual(calls["file_id"], _FILE_UUID)

    def test_explicit_file_expression_that_resolves_to_nothing_fails(self) -> None:
        for file_expr in ("$Upload.missing", "not-a-file"):
            with self.subTest(converterFileId=file_expr):
                nodes = [
                    self._upload_trigger_node(),
                    {
                        "id": "conv_1",
                        "type": "converter",
                        "data": self._default_converter_data(
                            conversion="imageToText",
                            converterFileId=file_expr,
                        ),
                    },
                ]
                edges = [{"id": "e1", "source": "upload_1", "target": "conv_1"}]
                result, calls = self._run_workflow(nodes, edges)

                self.assertEqual(result.status, "error")
                self.assertNotIn("file_id", calls)
                conv_result = next(r for r in result.node_results if r["node_id"] == "conv_1")
                self.assertEqual(conv_result["status"], "error")
                self.assertIn("a Heym file is required", conv_result["error"])

    def test_csv_to_json_with_default_source_reads_text_input(self) -> None:
        nodes = [
            {
                "id": "set_1",
                "type": "set",
                "data": {
                    "label": "SourceNode",
                    "mappings": [{"key": "text", "value": "name,age\nAda,36"}],
                },
            },
            {
                "id": "conv_1",
                "type": "converter",
                "data": self._default_converter_data(conversion="csvToJson"),
            },
        ]
        edges = [{"id": "e1", "source": "set_1", "target": "conv_1"}]
        result, _ = self._run_workflow(nodes, edges)

        self.assertEqual(result.status, "success")
        conv_result = next(r for r in result.node_results if r["node_id"] == "conv_1")
        self.assertEqual(conv_result["output"]["result"], [{"name": "Ada", "age": "36"}])


if __name__ == "__main__":
    unittest.main()
