"""``heym_docs``: Markdown parsing and the writers behind Chat's ``create_file``."""

import csv
import importlib.util
import tempfile
import unittest
from pathlib import Path

from docx import Document
from openpyxl import load_workbook
from PIL import Image

from app.services.file_sandbox import docs_writer
from app.services.file_sandbox.docs_writer import (
    Block,
    create,
    local_url_allowed,
    output_name,
    parse_inline,
    parse_markdown,
    render_html,
)

_HAS_WEASYPRINT = importlib.util.find_spec("weasyprint") is not None

_REPORT = """# Aylık Rapor

Bu belge **Türkçe** _karakterleri_ gösterir.
İkinci satır.

| Bölge | Tutar |
| --- | --- |
| İstanbul | 1250 |
| İzmir | 980.5 |

- Bir
  - Alt
- İki

1. Adım bir
2. Adım iki
"""


class MarkdownTests(unittest.TestCase):
    def test_blocks_of_a_report(self) -> None:
        blocks = parse_markdown(_REPORT)
        self.assertEqual(
            [block.kind for block in blocks],
            ["heading", "paragraph", "table", "list", "list"],
        )
        self.assertEqual(
            blocks[1].text, "Bu belge **Türkçe** _karakterleri_ gösterir.\nİkinci satır."
        )
        self.assertEqual(blocks[2].rows[1], ["İstanbul", "1250"])
        self.assertEqual(blocks[3].items, [(0, "Bir"), (1, "Alt"), (0, "İki")])
        self.assertFalse(blocks[3].ordered)
        self.assertTrue(blocks[4].ordered)

    def test_code_quote_rule_and_image_blocks(self) -> None:
        blocks = parse_markdown("```\nx = 1\n```\n\n> alıntı\n\n---\n\n![Fatura](scan.png)")
        self.assertEqual([b.kind for b in blocks], ["code", "quote", "rule", "image"])
        self.assertEqual(blocks[0].text, "x = 1")
        self.assertEqual((blocks[3].text, blocks[3].src), ("Fatura", "scan.png"))

    def test_inline_marks_and_unsafe_links(self) -> None:
        runs = parse_inline("**kalın** ve *eğik* `kod` [site](https://heym.run) [x](javascript:1)")
        marked = [(r.text, r.bold, r.italic, r.code, r.href) for r in runs if r.text.strip()]
        self.assertIn(("kalın", True, False, False, None), marked)
        self.assertIn(("eğik", False, True, False, None), marked)
        self.assertIn(("kod", False, False, True, None), marked)
        self.assertIn(("site", False, False, False, "https://heym.run"), marked)
        self.assertIn(("x", False, False, False, None), marked)

    def test_snake_case_is_not_italic(self) -> None:
        self.assertEqual([r.italic for r in parse_inline("file_name_here")], [False])

    def test_html_escapes_raw_markup(self) -> None:
        page = render_html(parse_markdown('<img src="http://169.254.169.254/">'))
        self.assertNotIn("<img", page)
        self.assertIn("&lt;img", page)


class OutputNameTests(unittest.TestCase):
    def test_extension_follows_the_format(self) -> None:
        self.assertEqual(output_name("Rapor Ağustos.docx", "pdf"), "Rapor Ağustos.pdf")
        self.assertEqual(output_name("../../etc/passwd", "txt"), "passwd.txt")
        self.assertEqual(output_name("a:b?.csv", "csv"), "a b.csv")
        self.assertEqual(output_name("", "xlsx"), "document.xlsx")

    def test_format_aliases(self) -> None:
        self.assertEqual(docs_writer.normalize_format("Word"), "docx")
        self.assertEqual(docs_writer.normalize_format(".xls"), "xlsx")
        with self.assertRaises(ValueError):
            docs_writer.normalize_format("exe")


class WriterTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.out = self.dir / "out"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _image(self, name: str, size: tuple[int, int]) -> str:
        path = self.dir / name
        Image.new("RGB", size, "teal").save(path)
        return str(path)

    def test_docx_round_trip(self) -> None:
        photo = self._image("foto.jpg", (1600, 1200))
        result = create(
            {
                "format": "docx",
                "filename": "rapor",
                "title": "Başlık",
                "content": _REPORT,
                "images": [photo],
            },
            self.out,
        )
        document = Document(str(self.out / result["name"]))
        texts = [p.text for p in document.paragraphs]
        self.assertIn("Başlık", texts)
        self.assertIn("Bu belge Türkçe karakterleri gösterir.\nİkinci satır.", texts)
        self.assertEqual(document.tables[0].cell(1, 0).text, "İstanbul")
        self.assertTrue(document.tables[0].cell(0, 0).paragraphs[0].runs[0].bold)
        self.assertEqual(len(document.inline_shapes), 1)

    def test_xlsx_from_sheets_keeps_ids_as_text_and_numbers_as_numbers(self) -> None:
        result = create(
            {
                "format": "xlsx",
                "filename": "liste",
                "sheets": [
                    {
                        "name": "Müşteriler",
                        "rows": [{"ad": "Ayşe", "tutar": "1200", "posta": "01234"}],
                    },
                    {"name": "Müşteriler", "columns": ["x"], "rows": [[1.5]]},
                ],
            },
            self.out,
        )
        workbook = load_workbook(self.out / result["name"])
        self.assertEqual(workbook.sheetnames, ["Müşteriler", "Müşteriler (2)"])
        sheet = workbook["Müşteriler"]
        self.assertEqual(
            [[c.value for c in row] for row in sheet.iter_rows()],
            [["ad", "tutar", "posta"], ["Ayşe", 1200, "01234"]],
        )
        self.assertEqual(sheet.freeze_panes, "A2")
        self.assertTrue(sheet["A1"].font.bold)

    def test_xlsx_from_markdown_tables(self) -> None:
        result = create({"format": "xlsx", "filename": "t", "content": _REPORT}, self.out)
        sheet = load_workbook(self.out / result["name"]).active
        self.assertEqual(sheet["A3"].value, "İzmir")
        self.assertEqual(sheet["B3"].value, 980.5)

    def test_csv_is_excel_readable_and_holds_one_table(self) -> None:
        result = create(
            {
                "format": "csv",
                "filename": "t",
                "sheets": [{"columns": ["ad"], "rows": [["Iğdır"]]}],
            },
            self.out,
        )
        raw = (self.out / result["name"]).read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        with open(self.out / result["name"], encoding="utf-8-sig") as handle:
            self.assertEqual(list(csv.reader(handle)), [["ad"], ["Iğdır"]])
        with self.assertRaises(ValueError):
            create({"format": "csv", "sheets": [{"rows": [[1]]}, {"rows": [[2]]}]}, self.out)

    def test_text_html_and_markdown(self) -> None:
        text = create({"format": "txt", "filename": "a", "content": _REPORT}, self.out)
        body = (self.out / text["name"]).read_text(encoding="utf-8")
        self.assertIn("Bu belge Türkçe karakterleri gösterir.", body)
        self.assertNotIn("**", body)
        page = create({"format": "html", "filename": "a", "content": _REPORT}, self.out)
        self.assertIn("<table>", (self.out / page["name"]).read_text(encoding="utf-8"))
        md = create({"format": "md", "filename": "a", "title": "T", "content": "metin"}, self.out)
        self.assertEqual((self.out / md["name"]).read_text(encoding="utf-8"), "# T\n\nmetin\n")

    def test_empty_and_missing_inputs_are_refused(self) -> None:
        with self.assertRaises(ValueError):
            create({"format": "pdf", "filename": "a"}, self.out)
        with self.assertRaises(ValueError):
            create({"format": "xlsx", "content": "no table"}, self.out)
        with self.assertRaises(ValueError):
            create({"format": "txt", "source": "/etc/passwd"}, self.out)

    def test_source_is_read_from_the_workspace(self) -> None:
        page = self.dir / "page.md"
        page.write_text("# Kaynak\n\nSayfa metni.", encoding="utf-8")
        result = create({"format": "txt", "filename": "a", "source": str(page)}, self.out)
        self.assertIn("Sayfa metni.", (self.out / result["name"]).read_text(encoding="utf-8"))

    def test_images_are_turned_upright(self) -> None:
        path = self.dir / "rotated.jpg"
        image = Image.new("RGB", (400, 200), "red")
        exif = image.getexif()
        exif[0x0112] = 6
        image.save(path, exif=exif)
        prepared = docs_writer.prepare_image(str(path))
        self.assertEqual((prepared.width, prepared.height), (200, 400))

    def test_a_file_that_is_not_an_image_is_refused(self) -> None:
        path = self.dir / "fake.png"
        path.write_bytes(b"not an image")
        with self.assertRaises(ValueError):
            docs_writer.prepare_image(str(path))

    def test_markdown_image_outside_the_mounts_is_not_read(self) -> None:
        page = render_html([Block("image", text="secret", src="file:///etc/passwd")])
        self.assertIn("missing-image", page)
        self.assertNotIn("data:", page)

    def test_local_urls_only(self) -> None:
        inside = self.dir / "img.png"
        inside.write_bytes(b"x")
        self.assertTrue(local_url_allowed(inside.as_uri()))
        self.assertTrue(local_url_allowed("data:image/png;base64,AAAA"))
        self.assertFalse(local_url_allowed("file:///etc/passwd"))
        self.assertFalse(local_url_allowed("http://169.254.169.254/latest/meta-data/"))
        self.assertFalse(local_url_allowed("https://example.com/a.png"))

    @unittest.skipUnless(_HAS_WEASYPRINT, "WeasyPrint is installed only in the sandbox image")
    def test_pdf_keeps_turkish_text(self) -> None:
        from pypdf import PdfReader

        result = create({"format": "pdf", "filename": "r", "content": _REPORT}, self.out)
        text = PdfReader(str(self.out / result["name"])).pages[0].extract_text()
        self.assertIn("Aylık Rapor", text)
        self.assertIn("İstanbul", text)


if __name__ == "__main__":
    unittest.main()
