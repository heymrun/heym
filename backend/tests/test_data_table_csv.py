"""A data table's CSV export can be imported back, JSON columns included."""

import io
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import HTTPException, UploadFile

from app.api import data_tables

COLUMNS = [
    {"id": "c1", "name": "name", "type": "string", "order": 0},
    {"id": "c2", "name": "score", "type": "number", "order": 1},
    {"id": "c3", "name": "meta", "type": "json", "order": 2},
]


def _rows_result(rows: list[dict]) -> MagicMock:
    result = MagicMock()
    result.scalars.return_value.all.return_value = [SimpleNamespace(data=data) for data in rows]
    return result


class DataTableCsvRoundTripTests(unittest.IsolatedAsyncioTestCase):
    async def _export(self, rows: list[dict]) -> str:
        table = SimpleNamespace(id=uuid.uuid4(), name="Customers", columns=COLUMNS)
        db = AsyncMock()
        db.execute.return_value = _rows_result(rows)
        with (
            patch.object(data_tables, "_get_data_table_with_access", AsyncMock(return_value=table)),
            patch.object(data_tables, "audit"),
        ):
            response = await data_tables.export_csv(table.id, SimpleNamespace(id=uuid.uuid4()), db)
        chunks = [chunk async for chunk in response.body_iterator]
        return "".join(c.decode() if isinstance(c, bytes) else c for c in chunks)

    async def _import(
        self, csv_text: str, table: SimpleNamespace | None = None, db: AsyncMock | None = None
    ) -> tuple[list[dict], list]:
        table = table or SimpleNamespace(id=uuid.uuid4(), name="Customers", columns=COLUMNS)
        db = db or AsyncMock()
        db.add = MagicMock()
        upload = UploadFile(file=io.BytesIO(csv_text.encode()), filename="customers.csv")
        with (
            patch.object(data_tables, "_get_data_table_with_access", AsyncMock(return_value=table)),
            patch.object(data_tables, "audit"),
        ):
            result = await data_tables.import_csv(
                table.id, upload, SimpleNamespace(id=uuid.uuid4()), db
            )
        stored = [call.args[0].data for call in db.add.call_args_list]
        return stored, result.errors

    async def test_json_cells_are_exported_as_json(self) -> None:
        csv_text = await self._export([{"name": "Ada", "meta": {"plan": "pro", "seats": 3}}])
        self.assertIn('"{""plan"": ""pro"", ""seats"": 3}"', csv_text)
        self.assertNotIn("'plan'", csv_text)

    async def test_an_exported_table_imports_back_unchanged(self) -> None:
        rows = [
            {"name": "Ada", "score": 42, "meta": {"plan": "pro", "seats": 3}},
            {"name": "Bob", "score": 1.5, "meta": ["a", "b"]},
            {"name": "Cem", "score": 7, "meta": "free text"},
            {"name": "Dee", "score": 0, "meta": {"city": "Zürich"}},
        ]
        stored, errors = await self._import(await self._export(rows))
        self.assertEqual(errors, [])
        self.assertEqual(stored, rows)

    async def test_an_empty_json_cell_stays_empty(self) -> None:
        csv_text = await self._export([{"name": "Ada", "score": 1, "meta": None}, {"name": "Bob"}])
        self.assertEqual(csv_text.splitlines()[1:], ["Ada,1,", "Bob,,"])

    async def test_numbers_in_exponent_notation_are_imported_as_numbers(self) -> None:
        stored, errors = await self._import("name,score\nA,1e-05\nB,1E+15\nC,2e3\nD,42\nE,1.5\n")
        self.assertEqual(errors, [])
        self.assertEqual([row["score"] for row in stored], [1e-05, 1e15, 2000.0, 42, 1.5])
        self.assertIsInstance(stored[3]["score"], int)

    async def test_spaces_around_a_header_name_still_match_the_column(self) -> None:
        # The import dialog trims headers and shows " name " as matched; the import
        # used to keep no cell and store an empty row.
        stored, errors = await self._import("name , score\nAda,42\n")
        self.assertEqual(errors, [])
        self.assertEqual(stored, [{"name": "Ada", "score": 42}])

    async def test_a_column_name_with_a_leading_space_still_matches_exactly(self) -> None:
        table = SimpleNamespace(
            id=uuid.uuid4(),
            name="Contacts",
            columns=[
                {"id": "c1", "name": "name", "type": "string", "order": 0},
                {"id": "c2", "name": " city", "type": "string", "order": 1},
            ],
        )
        stored, errors = await self._import("name, city\nAda,Lyon\n", table=table)
        self.assertEqual(errors, [])
        self.assertEqual(stored, [{"name": "Ada", " city": "Lyon"}])

    async def test_a_header_that_matches_no_column_is_still_ignored(self) -> None:
        stored, errors = await self._import("name,Score\nAda,42\n")
        self.assertEqual(errors, [])
        self.assertEqual(stored, [{"name": "Ada"}])

    async def test_conflicting_csv_headers_are_rejected_before_writing_rows(self) -> None:
        table = SimpleNamespace(
            id=uuid.uuid4(), name="Cities", columns=[{"name": "city", "type": "string"}]
        )
        for csv_text, positions in [
            ("city,city\nParis,Rome\n", "1 and 2"),
            ("city, city\nParis,Rome\n", "1 and 2"),
            ("city,city\nParis,\n", "1 and 2"),
            ("other,city,,city\n", "2 and 4"),
        ]:
            with self.subTest(csv_text=csv_text):
                db = AsyncMock()
                with self.assertRaises(HTTPException) as caught:
                    await self._import(csv_text, table, db)
                self.assertEqual(caught.exception.status_code, 400)
                self.assertEqual(
                    caught.exception.detail, f"CSV headers {positions} both map to column 'city'."
                )
                db.add.assert_not_called()

    async def test_repeated_unmatched_and_empty_headers_are_ignored(self) -> None:
        stored, errors = await self._import("name,other,other,,\nAda,a,b,,\n")
        self.assertEqual(errors, [])
        self.assertEqual(stored, [{"name": "Ada"}])

    async def test_exact_matches_keep_columns_that_differ_by_a_space_distinct(self) -> None:
        table = SimpleNamespace(
            id=uuid.uuid4(),
            name="Cities",
            columns=[{"name": "city", "type": "string"}, {"name": " city", "type": "string"}],
        )
        stored, errors = await self._import("city, city\nParis,Rome\n", table)
        self.assertEqual(errors, [])
        self.assertEqual(stored, [{"city": "Paris", " city": "Rome"}])

    async def test_empty_or_blank_csv_imports_no_rows(self) -> None:
        for csv_text in ("", " \r\n\t\n"):
            with self.subTest(csv_text=csv_text):
                self.assertEqual(await self._import(csv_text), ([], []))

    async def test_rows_separated_only_by_carriage_return_are_imported(self) -> None:
        # Old Mac and some Excel exports end each row with a bare "\r".
        stored, errors = await self._import("name,score\rAda,42\rBob,7\r")
        self.assertEqual(errors, [])
        self.assertEqual([row["name"] for row in stored], ["Ada", "Bob"])

    async def test_blank_records_before_the_header_are_skipped(self) -> None:
        cases = {
            "crlf": "\r\nname,score\r\nAda,42\r\n",
            "lf": "\n\nname,score\nAda,42\n",
            "cr": "\rname,score\rAda,42\r",
            "spaces": "   \r\nname,score\r\nAda,42\r\n",
            "tabs": "\t \n\nname,score\nAda,42\n",
        }
        for label, csv_text in cases.items():
            with self.subTest(label):
                stored, errors = await self._import(csv_text)
                self.assertEqual(errors, [])
                self.assertEqual(stored, [{"name": "Ada", "score": 42}])

    async def test_a_leading_space_in_the_first_header_is_kept(self) -> None:
        table = SimpleNamespace(
            id=uuid.uuid4(),
            name="Contacts",
            columns=[
                {"id": "c1", "name": " name", "type": "string", "order": 0},
                {"id": "c2", "name": "city", "type": "string", "order": 1},
            ],
        )
        stored, errors = await self._import("\n name,city\nAda,Lyon\n", table=table)
        self.assertEqual(errors, [])
        self.assertEqual(stored, [{" name": "Ada", "city": "Lyon"}])

    async def test_import_keeps_blank_lines_inside_quoted_fields(self) -> None:
        stored, errors = await self._import('\r\n\r\nname,score\r\n"Ada\r\n\r\nLovelace",42\r\n')
        self.assertEqual(errors, [])
        self.assertEqual(stored, [{"name": "Ada\r\n\r\nLovelace", "score": 42}])


class NumberCellTests(unittest.TestCase):
    COLUMNS = [{"name": "n", "type": "number"}]

    def test_exponent_notation_is_a_number(self) -> None:
        for text, number in (("1e-05", 1e-05), ("1E+15", 1e15), ("-2.5e3", -2500.0)):
            with self.subTest(text=text):
                self.assertEqual(
                    data_tables._coerce_row_data({"n": text}, self.COLUMNS), ({"n": number}, [])
                )

    def test_integers_stay_integers(self) -> None:
        data, errors = data_tables._coerce_row_data({"n": " 42 "}, self.COLUMNS)
        self.assertEqual((data, errors), ({"n": 42}, []))
        self.assertIsInstance(data["n"], int)

    def test_text_and_non_finite_values_are_rejected(self) -> None:
        for text in ("abc", "1,5", "nan", "inf", "1e999", "1.5e999"):
            with self.subTest(text=text):
                _, errors = data_tables._coerce_row_data({"n": text}, self.COLUMNS)
                self.assertEqual(len(errors), 1)


if __name__ == "__main__":
    unittest.main()
