"""
Tests for the deterministic template layer (the app/services/patterns/
package: one module per pattern, discovered dynamically) and its
routing integration in services/excel_gen.py.

The templates exist because models hand-writing formula lattices emit
refs that don't match the rendered layout (off by 1..N rows) — see the
round-3 user report (interest reading the balance three rows back,
starting balance on an empty cell → negative-balance spiral). These
tests pin down:
  • param coercion (quoted/currency/percent strings from classifiers)
  • builder layout math — every formula references the row the
    converter will actually render (title rows included!)
  • routing: classifier → template with the AI path skipped; every
    failure mode falls back to the AI path without raising
  • the new validation warning that flags the off-by-N class
  • the heal no longer false-positives on cross-sheet qualified refs
"""

import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services.artifacts import excel_gen as eg  # noqa: E402
from app.services import patterns as ep  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

# ── Param coercion ───────────────────────────────────────────────────


class TestCoercion:
    def test_to_number_handles_strings(self):
        assert ep.to_number("25000") == 25000.0
        assert ep.to_number("$25,000") == 25000.0
        assert ep.to_number("25 000 €") == 25000.0
        assert ep.to_number("6.5") == 6.5
        assert ep.to_number(7) == 7.0
        assert ep.to_number("abc") is None
        assert ep.to_number(None) is None
        assert ep.to_number(True) is None

    def test_to_rate_percent_semantics(self):
        assert ep.to_rate("6.5%") == 0.065
        assert ep.to_rate(6.5) == 0.065  # bare > 1 → percent
        assert ep.to_rate(0.065) == 0.065  # decimal stays
        assert ep.to_rate("0.065") == 0.065
        assert ep.to_rate(0) == 0.0
        assert ep.to_rate(None) is None

    def test_to_int(self):
        assert ep.to_int("36") == 36
        assert ep.to_int(3.0) == 3
        assert ep.to_int(3.5) is None

    def test_to_iso_date(self):
        assert ep.to_iso_date("2026-09-01") == "2026-09-01"
        assert ep.to_iso_date("2026-9-1") == "2026-09-01"
        assert ep.to_iso_date("2026-13-01") is None
        assert ep.to_iso_date("sept 2026") is None

    def test_amortization_params_aliases_and_defaults(self):
        p = ep.coerce_amortization_params(
            {"principal": "$25,000", "interest_rate": "6.5%", "term_years": 3}
        )
        assert p["loan_amount"] == 25000.0
        assert p["annual_rate"] == 0.065
        assert p["term_months"] == 36
        assert p["payment"] is None

    def test_amortization_params_missing_raise(self):
        with pytest.raises(ValueError):
            ep.coerce_amortization_params({"loan_amount": 25000})
        with pytest.raises(ValueError):
            ep.coerce_amortization_params(
                {"loan_amount": -5, "annual_rate": 0.05, "term_months": 12}
            )


# ── Amortization builder: layout math is the contract ────────────────


class TestAmortizationBuilder:
    def setup_method(self):
        self.spec = ep.build_amortization_spec(
            dict(
                loan_amount=25000,
                annual_rate=0.065,
                term_months=36,
                start_date="2026-09-01",
            )
        )
        self.norm = eg._normalize_spec(self.spec)

    def test_spec_validates_clean(self):
        errors, warnings = eg.validate_workbook_spec(self.spec)
        assert errors == []
        assert not [w for w in warnings if "above the table" in w]

    def test_geometry_and_formula_lattice(self):
        sched = self.norm["sheets"][0]
        assert sched["name"] == "Amortization"
        table = sched["tables"][0]
        # start A7, no table title → header row 7, data 8..43, total 44
        assert table["start_cell"] == "A7"
        assert len(table["rows"]) == 36
        first, second = table["rows"][0], table["rows"][1]
        # every ref points at the row the converter actually renders.
        # NO ROUND() — display rounding is the number format's job
        # (formula-level rounding accumulates cent drift: a final
        # balance of 0.14 instead of 0).
        assert first[1] == "=$B$5"
        assert first[2] == "=B8-D8"
        assert first[3] == "=$B$2*$B$3/12"
        assert first[4] == "=$B$2-C8"
        assert second[3] == "=E8*$B$3/12"
        assert second[4] == "=E8-C9"
        # params blocks populate B2..B5 above the table
        blocks = {b["cell"]: b for b in sched["text_blocks"]}
        assert blocks["B2"]["text"] == 25000.0
        assert blocks["B3"]["text"] == 0.065
        assert blocks["B4"]["text"] == 36
        assert blocks["B5"]["text"] == "=-PMT(B3/12,B4,B2)"
        # B5 (Monthly Payment) carries the currency format so it reads
        # as money like the schedule columns, not a raw float
        assert blocks["B5"]["number_format"] == "#,##0.00"

    def test_summary_sheet_cross_refs(self):
        summary = self.norm["sheets"][1]
        assert summary["name"] == "Summary"
        rows = summary["tables"][0]["rows"]
        refs = {r[0]: r[1] for r in rows}
        assert refs["Loan Amount"] == "=Amortization!$B$2"
        # 36 data rows: 8..43 → totals row 44
        assert refs["Total Paid"] == "=Amortization!$B$44"
        assert refs["Total Interest"] == "=Amortization!$D$44"
        assert refs["Final Balance"] == "=Amortization!$E$43"

    def test_chart_ranges_match_layout(self):
        chart = self.norm["sheets"][0]["charts"][0]
        assert chart["categories_range"] == "Amortization!A8:A43"
        assert chart["series"][0]["values_range"] == "Amortization!E8:E43"

    def test_built_workbook_formulas(self, tmp_path):
        out = tmp_path / "amort.xlsx"
        eg._build_xlsx(self.norm, out)
        wb = load_workbook(out)
        ws = wb["Amortization"]
        assert ws["B5"].value == "=-PMT(B3/12,B4,B2)"
        assert ws["B2"].value == 25000
        assert ws["B3"].value == 0.065
        assert ws["D9"].value == "=E8*$B$3/12"
        assert ws["E9"].value == "=E8-C9"
        assert ws["D43"].value == "=E42*$B$3/12"
        # total row: placeholders expanded to the real data rows
        assert ws["B44"].value == "=SUM(B8:B43)"
        assert ws["D44"].value == "=SUM(D8:D43)"

    def test_b5_monthly_payment_uses_currency_format(self, tmp_path):
        # B5 must render with the requested currency's format, exactly
        # like the schedule's money columns
        spec = ep.build_amortization_spec(
            dict(
                loan_amount=25000,
                annual_rate=0.065,
                term_months=36,
                currency="USD",
            )
        )
        norm = eg._normalize_spec(spec)
        out = tmp_path / "amort.xlsx"
        eg._build_xlsx(norm, out)
        ws = load_workbook(out)["Amortization"]
        assert ws["B5"].number_format == '"$"#,##0.00'
        # and the default (no currency param) still gets money format
        out2 = tmp_path / "a2.xlsx"
        eg._build_xlsx(
            eg._normalize_spec(
                ep.build_amortization_spec(
                    dict(loan_amount=1000, annual_rate=0.05, term_months=12)
                )
            ),
            out2,
        )
        assert load_workbook(out2)["Amortization"]["B5"].number_format == "#,##0.00"

    def test_heal_never_fires_on_template(self):
        # the normalized spec must be unchanged by a second heal pass —
        # formulas never reference the header row (row 7)
        before = [r for t in self.norm["sheets"][0]["tables"] for r in t["rows"]]
        eg._heal_off_by_one_formula_rows(self.norm)
        after = [r for t in self.norm["sheets"][0]["tables"] for r in t["rows"]]
        assert before == after


# ── Invoice builder ──────────────────────────────────────────────────


class TestInvoiceBuilder:
    @staticmethod
    def _blocks_by_text(sheet):
        return {b["text"]: b["cell"] for b in sheet["text_blocks"]}

    def test_layout_and_totals(self):
        spec = ep.build_invoice_spec(
            dict(
                seller="Acme\n12 Rue",
                client="Client SARL",
                invoice_number="INV-1",
                date="2026-02-10",
                due_date="2026-03-12",
                items=[
                    {"description": "Logo", "quantity": 1, "unit_price": 1200},
                    {"description": "Consulting", "quantity": 7.5, "unit_price": 90},
                ],
                tax_rate=0.2,
            )
        )
        errors, _ = eg.validate_workbook_spec(spec)
        assert errors == []
        sheet = eg._normalize_spec(spec)["sheets"][0]
        table = sheet["tables"][0]
        # Number and dates in rows 3-4, blank 5, the two parties side by
        # side in rows 6-8, blank 9 → items table starts at row 10
        items_start = 10
        first_data = items_start + 1
        assert table["start_cell"] == f"A{items_start}"
        assert table["rows"][0][3] == f"=B{first_data}*C{first_data}"
        assert table["rows"][1][3] == f"=B{first_data + 1}*C{first_data + 1}"
        assert table["total_row"][3] == "=SUM(D{first_row}:D{last_row})"
        blocks = {b["text"]: b["cell"] for b in sheet["text_blocks"]}
        subtotal_row = first_data + 2  # data 11-12 → total row 13
        # professional party blocks
        assert (blocks["Invoice #"], blocks["Date"], blocks["Due Date"]) == ("A3", "B3", "D3")
        assert blocks["INV-1"] == "A4"
        assert blocks["From"] == "A6"
        assert blocks["Acme"] == "A7"
        assert blocks["12 Rue"] == "A8"
        assert blocks["Bill To"] == "B6"
        assert blocks["Client SARL"] == "B7"
        # totals: tax on the full subtotal when there is no discount
        assert blocks["Tax (20%)"] == f"C{subtotal_row + 1}"  # label col C
        assert blocks["TOTAL DUE"] == f"C{subtotal_row + 2}"
        by_cell = {b["cell"]: b for b in sheet["text_blocks"]}
        assert by_cell[f"D{subtotal_row + 1}"]["text"] == f"=D{subtotal_row}*0.2"
        assert (
            by_cell[f"D{subtotal_row + 2}"]["text"]
            == f"=D{subtotal_row}+D{subtotal_row + 1}"
        )

    def test_discount_percentage_applied_before_tax(self):
        # "10% discount then 20% tax": discount = -subtotal*10%,
        # tax computed on the DISCOUNTED subtotal, total sums all three
        spec = ep.build_invoice_spec(
            dict(
                items=[
                    {"description": "A", "quantity": 1, "unit_price": 100},
                    {"description": "B", "quantity": 2, "unit_price": 50},
                ],
                tax_rate=0.2,
                discount=10,
                discount_type="percent",
            )
        )
        sheet = eg._normalize_spec(spec)["sheets"][0]
        by_cell = {b["cell"]: b for b in sheet["text_blocks"]}
        # no meta/parties → items at row 3, data 4-5, subtotal 6,
        # discount 7, tax 8, TOTAL DUE 9
        assert by_cell["C7"]["text"] == "Discount (10%)"
        assert by_cell["D7"]["text"] == "=-D6*0.1"
        assert by_cell["C8"]["text"] == "Tax (20%)"
        # tax base = subtotal + (negative) discount
        assert by_cell["D8"]["text"] == "=(D6+D7)*0.2"
        assert by_cell["D9"]["text"] == "=D6+D7+D8"

    def test_discount_percentage_detected_from_percent_string(self):
        spec = ep.build_invoice_spec(
            dict(
                items=[{"description": "A", "quantity": 1, "unit_price": 200}],
                tax_rate=0.2,
                discount="10%",
            )
        )
        sheet = eg._normalize_spec(spec)["sheets"][0]
        by_cell = {b["cell"]: b for b in sheet["text_blocks"]}
        # items 4, data 5, subtotal 6, discount 7, tax 8, total 9
        assert by_cell["D6"]["text"] == "=-D5*0.1"
        assert by_cell["D7"]["text"] == "=(D5+D6)*0.2"

    def test_discount_fixed_amount_tax_on_discounted_subtotal(self):
        spec = ep.build_invoice_spec(
            dict(
                items=[{"description": "A", "quantity": 1, "unit_price": 100}],
                tax_rate=0.1,
                discount=30,
            )
        )
        sheet = eg._normalize_spec(spec)["sheets"][0]
        by_cell = {b["cell"]: b for b in sheet["text_blocks"]}
        # items 4, data 5, subtotal 6, discount 7, tax 8, total 9
        assert by_cell["C6"]["text"] == "Discount"
        assert by_cell["D6"]["text"] == "=-30"
        assert by_cell["D7"]["text"] == "=(D5+D6)*0.1"
        assert by_cell["D8"]["text"] == "=D5+D6+D7"

    def test_structured_seller_and_client_blocks(self):
        spec = ep.build_invoice_spec(
            dict(
                seller={
                    "name": "Acme Corp",
                    "address": "12 Rue des Fleurs, Casablanca 20250",
                    "phone": "+212 600 000 000",
                    "fax": "+212 500 000 000",
                    "email": "billing@acme.com",
                },
                client={
                    "name": "Client SARL",
                    "id": "ICE-12345",
                    "address": "45 Ave Hassan II, Rabat 10100",
                    "phone": "+212 611 111 111",
                    "email": "ap@client.ma",
                },
                items=[{"description": "Work", "quantity": 1, "unit_price": 10}],
            )
        )
        sheet = eg._normalize_spec(spec)["sheets"][0]
        texts = {b["cell"]: b["text"] for b in sheet["text_blocks"]}
        # no meta rows → seller block starts right after the title:
        # heading 3, bold name 4, then the optional detail lines
        assert texts["A3"] == "From"
        assert texts["A4"] == "Acme Corp"
        assert texts["A5"] == "12 Rue des Fleurs, Casablanca 20250"
        assert texts["A6"] == "Phone: +212 600 000 000"
        assert texts["A7"] == "Fax: +212 500 000 000"
        assert texts["A8"] == "Email: billing@acme.com"
        # client block next to it, with ID line
        assert texts["B3"] == "Bill To"
        assert texts["B4"] == "Client SARL"
        assert texts["B5"] == "ID: ICE-12345"
        assert texts["B6"] == "45 Ave Hassan II, Rabat 10100"
        assert texts["B7"] == "Phone: +212 611 111 111"
        assert texts["B8"] == "Email: ap@client.ma"

    def test_notes_terms_section_rendered(self):
        spec = ep.build_invoice_spec(
            dict(
                items=[{"description": "A", "quantity": 1, "unit_price": 100}],
                notes="Payment due within 30 days.\nLate payments accrue 2% monthly interest.",
            )
        )
        sheet = eg._normalize_spec(spec)["sheets"][0]
        texts = {b["cell"]: b["text"] for b in sheet["text_blocks"]}
        # items 3, data 4, subtotal 5, TOTAL DUE 6 (no tax/discount)
        # → notes section starts 2 rows below the total
        assert texts["A8"] == "Notes / Terms & Conditions"
        assert texts["A9"] == "Payment due within 30 days."
        assert texts["A10"] == "Late payments accrue 2% monthly interest."

    def test_tax_zero_discount_positive_no_row_collision(self):
        # regression: tax=0 + discount>0 must not stack Discount and
        # TOTAL DUE on the same row
        spec = ep.build_invoice_spec(
            dict(
                items=[{"description": "A", "quantity": 1, "unit_price": 100}],
                discount=10,
            )
        )
        sheet = eg._normalize_spec(spec)["sheets"][0]
        by_cell = {b["cell"]: b for b in sheet["text_blocks"]}
        disc_row = int(
            next(c for c, b in by_cell.items() if b["text"] == "Discount")[1:]
        )  # label C6
        total_row = int(
            next(c for c, b in by_cell.items() if b["text"] == "TOTAL DUE")[1:]
        )
        assert total_row == disc_row + 1
        assert by_cell[f"D{total_row}"]["text"] == f"=D{disc_row - 1}+D{disc_row}"

    def test_missing_items_raise(self):
        with pytest.raises(ValueError):
            ep.build_invoice_spec({"seller": "x"})


# ── Budget builder ───────────────────────────────────────────────────


def key_numbers(sheet):
    """Label → formula of the key numbers in rows 3 and 4."""
    blocks = {block["cell"]: block["text"] for block in sheet["text_blocks"]}
    return {text: blocks[f"{cell[0]}4"] for cell, text in blocks.items() if cell[1:] == "3"}


class TestBudgetBuilder:
    def test_title_row_math(self):
        # regression: tables have title fields — data starts TWO rows
        # below the anchor, the total row right after the data
        spec = ep.build_budget_spec(
            dict(
                period="monthly",
                income=[
                    {"source": "Salary", "amount": 6500},
                    {"source": "Freelance", "amount": 800},
                ],
                expenses=[
                    {"category": "Rent", "amount": 1800},
                    {"category": "Food", "amount": 550},
                    {"category": "Bus", "amount": 220},
                ],
            )
        )
        errors, _ = eg.validate_workbook_spec(spec)
        assert errors == []
        sheet = eg._normalize_spec(spec)["sheets"][0]
        income_t, expenses_t = sheet["tables"]
        # Income anchored at 6 with title → data 8-9, total 10
        assert income_t["start_cell"] == "A6"
        assert income_t["total_row"][0] == "Total Income"
        # Expenses anchored at 12 → data 14-16, total 17
        assert expenses_t["start_cell"] == "A12"
        # Key numbers on top, each below its label, referencing B10 / B17
        rows = key_numbers(sheet)
        assert rows["Total Income"] == "=B10"
        assert rows["Total Expenses"] == "=B17"
        assert rows["Net (Income - Expenses)"] == "=B10-B17"
        assert '(B10-B17)/B10,"n/a")' in rows["Savings Rate"]

    def test_no_freeze_panes_budget_scrolls_freely(self):
        # budgets are meant to be scrolled — nothing stays pinned
        spec = ep.build_budget_spec(
            dict(
                income=[{"source": "Salary", "amount": 6500}],
                expenses=[{"category": "Rent", "amount": 1800}],
            )
        )
        sheet = eg._normalize_spec(spec)["sheets"][0]
        assert "freeze_panes" not in sheet or sheet.get("freeze_panes") is None

    def test_pie_chart_next_to_tables_visualizes_expenses(self, tmp_path):
        spec = ep.build_budget_spec(
            dict(
                period="monthly",
                income=[{"source": "Salary", "amount": 6500}],
                expenses=[
                    {"category": "Rent", "amount": 1800},
                    {"category": "Food", "amount": 550},
                    {"category": "Bus", "amount": 220},
                ],
            )
        )
        sheet = eg._normalize_spec(spec)["sheets"][0]
        charts = sheet.get("charts") or []
        assert len(charts) == 1
        pie = charts[0]
        assert pie["type"] == "pie"
        assert pie["title"] == "Monthly Expenses"
        # anchored in column D — next to the A/B table band
        assert pie["anchor"] == "D6"
        # one slice per expense row: 1 income line → Income table 6-9,
        # Expenses anchored at row 11 (title) → data rows 13-15
        assert pie["categories_range"] == "Budget!A13:A15"
        assert pie["series"][0]["values_range"] == "Budget!B13:B15"
        # real workbook: the pie chart object must exist on the sheet
        out = tmp_path / "budget.xlsx"
        eg._build_xlsx(eg._normalize_spec(spec), out)
        ws = load_workbook(out)["Budget"]
        assert len(ws._charts) == 1
        assert ws.freeze_panes is None

    def test_income_only_budget_has_no_pie(self):
        # nothing to slice — no expenses, no pie
        spec = ep.build_budget_spec(dict(income=[{"source": "Salary", "amount": 6500}]))
        sheet = eg._normalize_spec(spec)["sheets"][0]
        assert not sheet.get("charts")

    def test_expenses_only_budget(self):
        spec = ep.build_budget_spec(
            dict(expenses=[{"category": "Rent", "amount": 1000}])
        )
        sheet = eg._normalize_spec(spec)["sheets"][0]
        rows = key_numbers(sheet)
        assert rows["Total Income"] == "=0"
        assert rows["Net (Income - Expenses)"].startswith("=0-")

    def test_no_lines_raise(self):
        with pytest.raises(ValueError):
            ep.build_budget_spec({"period": "monthly"})


# ── Routing integration ──────────────────────────────────────────────


def _classify_response(payload):
    import json

    async def fake_llm(messages, model=None, **_):
        assert "route spreadsheet requests" in messages[0]["content"]
        return json.dumps(payload)

    return fake_llm


class TestPatternRouting:
    @pytest.mark.asyncio
    async def test_amortization_routes_to_template(self, tmp_path, monkeypatch):
        monkeypatch.setattr(
            eg,
            "_call_llm",
            _classify_response(
                {
                    "pattern": "amortization",
                    "params": {
                        "loan_amount": 25000,
                        "annual_rate": 0.065,
                        "term_months": 36,
                        "start_date": "2026-09-01",
                    },
                }
            ),
        )

        async def must_not_run(brief, requirements, model=None, **_):
            raise AssertionError("AI path must not run when pattern matches")

        monkeypatch.setattr(eg, "_generate_workbook_json", must_not_run)
        monkeypatch.setattr(eg, "_get_reports_dir", lambda: tmp_path)
        result = await eg.generate_spreadsheet("loan amortization $25,000 6.5% 3 years")
        assert result["pattern"] == "amortization"
        assert result["sheet_count"] == 2
        assert (tmp_path / f"{result['report_id']}.xlsx").exists()
        # workbook summary returned to the agent (report/pptx contract)
        assert result["sheet_names"] == ["Amortization", "Summary"]
        assert result["table_count"] == 2
        assert result["chart_count"] == 1
        assert result["formula_count"] > 100  # 36 rows x 4 + totals + PMT
        assert "2 sheets" in result["summary"]
        assert "amortization template" in result["summary"]

    @pytest.mark.asyncio
    async def test_none_falls_back(self, tmp_path, monkeypatch):
        import json

        async def fake_llm(messages, model=None, **_):
            return json.dumps({"pattern": "none", "params": {}})

        async def fake_ai(brief, requirements, model=None, **_):
            return eg._normalize_spec(
                {
                    "sheets": [
                        {
                            "name": "Data",
                            "tables": [
                                {"start_cell": "A1", "headers": ["A"], "rows": [[1]]}
                            ],
                        }
                    ]
                }
            )

        monkeypatch.setattr(eg, "_call_llm", fake_llm)
        monkeypatch.setattr(eg, "_generate_workbook_json", fake_ai)
        monkeypatch.setattr(eg, "_get_reports_dir", lambda: tmp_path)
        result = await eg.generate_spreadsheet("compile budget data")
        assert result["pattern"] is None

    @pytest.mark.asyncio
    async def test_gate_skips_classifier(self, tmp_path, monkeypatch):
        async def must_not_run_llm(messages, model=None, **_):
            raise AssertionError("classifier must be skipped without keywords/digits")

        async def fake_ai(brief, requirements, model=None, **_):
            return eg._normalize_spec(
                {
                    "sheets": [
                        {
                            "name": "S",
                            "tables": [
                                {"start_cell": "A1", "headers": ["A"], "rows": [[1]]}
                            ],
                        }
                    ]
                }
            )

        monkeypatch.setattr(eg, "_call_llm", must_not_run_llm)
        monkeypatch.setattr(eg, "_generate_workbook_json", fake_ai)
        monkeypatch.setattr(eg, "_get_reports_dir", lambda: tmp_path)
        result = await eg.generate_spreadsheet("grocery list")
        assert result["pattern"] is None

    @pytest.mark.asyncio
    async def test_insufficient_params_fall_back(self, tmp_path, monkeypatch):
        async def fake_ai(brief, requirements, model=None, **_):
            return eg._normalize_spec(
                {
                    "sheets": [
                        {
                            "name": "S",
                            "tables": [
                                {"start_cell": "A1", "headers": ["A"], "rows": [[1]]}
                            ],
                        }
                    ]
                }
            )

        monkeypatch.setattr(
            eg,
            "_call_llm",
            _classify_response(
                {"pattern": "amortization", "params": {"loan_amount": 25000}}
            ),
        )
        monkeypatch.setattr(eg, "_generate_workbook_json", fake_ai)
        monkeypatch.setattr(eg, "_get_reports_dir", lambda: tmp_path)
        result = await eg.generate_spreadsheet("loan request")
        assert result["pattern"] is None

    @pytest.mark.asyncio
    async def test_garbage_classifier_falls_back(self, tmp_path, monkeypatch):
        async def fake_llm(messages, model=None, **_):
            return "I cannot answer that"

        async def fake_ai(brief, requirements, model=None, **_):
            return eg._normalize_spec(
                {
                    "sheets": [
                        {
                            "name": "S",
                            "tables": [
                                {"start_cell": "A1", "headers": ["A"], "rows": [[1]]}
                            ],
                        }
                    ]
                }
            )

        monkeypatch.setattr(eg, "_call_llm", fake_llm)
        monkeypatch.setattr(eg, "_generate_workbook_json", fake_ai)
        monkeypatch.setattr(eg, "_get_reports_dir", lambda: tmp_path)
        result = await eg.generate_spreadsheet("budget for my salary")
        assert result["pattern"] is None


# ── New off-by-N warning + heal cross-sheet fix ──────────────────────


class TestOffByNDetection:
    def _sheet_with_formula(self, formula, blocks=None):
        return {
            "name": "S",
            "text_blocks": blocks or [],
            "tables": [
                {
                    "start_cell": "A2",
                    "title": "T",
                    "headers": ["A", "B"],
                    "rows": [[1, formula]],
                }
            ],
        }

    def test_unpopulated_above_header_ref_warns(self):
        # column B is inside the table band (headers A,B); B2 sits on
        # the title row — only the anchor A2 holds text, so B2 renders
        # empty and the formula silently reads 0
        spec = {"sheets": [self._sheet_with_formula("=B2*0.5")]}
        _errors, warnings = eg.validate_workbook_spec(spec)
        assert any("above the table" in w for w in warnings)

    def test_populated_ref_does_not_warn(self):
        spec = {
            "sheets": [
                self._sheet_with_formula(
                    "=$B$1*0.5", blocks=[{"cell": "B1", "text": 25000}]
                )
            ]
        }
        _errors, warnings = eg.validate_workbook_spec(spec)
        assert not [w for w in warnings if "above the table" in w]

    def test_cross_sheet_qualified_ref_does_not_warn(self):
        # a qualified ref targets another sheet — not our header row
        spec = {"sheets": [self._sheet_with_formula("=Other!$B$2*0.5")]}
        _errors, warnings = eg.validate_workbook_spec(spec)
        assert not [w for w in warnings if "above the table" in w]

    def test_heal_ignores_cross_sheet_refs_to_own_header_row(self):
        # regression (found via the template Summary sheet): a table on
        # "Summary" whose formulas reference Amortization!$B$4 must NOT
        # be detected as "references own header row 4"
        spec = {
            "sheets": [
                {
                    "name": "Amortization",
                    "tables": [
                        {
                            "start_cell": "A7",
                            "headers": ["M", "P"],
                            "rows": [[1, 2]],
                        }
                    ],
                },
                {
                    "name": "Summary",
                    "tables": [
                        {
                            "start_cell": "A3",
                            "title": "Loan Summary",
                            "headers": ["Item", "Value"],
                            "rows": [
                                ["Term", "=Amortization!$B$7"],
                                [
                                    "X",
                                    "=Amortization!$B$4",
                                ],  # row 4 = Summary's header row
                            ],
                        }
                    ],
                },
            ]
        }
        norm = eg._normalize_spec(spec)
        summary_rows = norm["sheets"][1]["tables"][0]["rows"]
        # heal must not shift the cross-sheet refs (no false positive)
        assert summary_rows[1][1] == "=Amortization!$B$4"


# ── Habit tracker ─────────────────────────────────────────────────────


def _current_month_first() -> date:
    t = date.today()
    return date(t.year, t.month, 1)


def _days_in_month(y: int, m: int) -> int:
    import calendar

    return calendar.monthrange(y, m)[1]


class TestHabitTrackerCoercion:
    def test_habits_from_strings_pad_to_ten(self):
        p = ep.coerce_habit_tracker_params({"habits": ["Meditate", "Gym"]})
        assert len(p["habits"]) == 10
        assert p["habits"][0]["name"] == "Meditate"
        assert p["habits"][0]["active"] is True
        # filler rows are inactive so daily scores only count real habits
        assert p["habits"][2]["active"] is False
        assert p["habits"][2]["name"] == "Habit 3"

    def test_habit_objects_normalized(self):
        p = ep.coerce_habit_tracker_params(
            {
                "habits": [
                    {"name": " Run ", "target": "weekdays", "active": False},
                    {"name": "Read", "target": "sometimes", "start_date": "2026-09-01"},
                ]
            }
        )
        assert p["habits"][0]["name"] == "Run"
        assert p["habits"][0]["target"] == "Weekdays"
        assert p["habits"][0]["active"] is False
        # unknown target → Daily; active defaults to True
        assert p["habits"][1]["target"] == "Daily"
        assert p["habits"][1]["active"] is True
        assert p["habits"][1]["start_date"] == "2026-09-01"

    def test_no_habits_gives_ten_active_slots(self):
        p = ep.coerce_habit_tracker_params({})
        assert len(p["habits"]) == 10
        assert all(h["active"] for h in p["habits"])
        assert p["habits"][0]["name"] == "Habit 1"
        assert p["month_start"] == _current_month_first()

    def test_month_start_clamped_when_far_away(self):
        p = ep.coerce_habit_tracker_params({"month_start": "2018-01-01"})
        assert p["month_start"] == _current_month_first()

    def test_bad_params_raise(self):
        with pytest.raises(ValueError):
            ep.coerce_habit_tracker_params("nope")
        with pytest.raises(ValueError):
            ep.coerce_habit_tracker_params({"habits": "Meditate"})


class TestHabitTrackerBuilder:
    def setup_method(self):
        self.spec = ep.build_habit_tracker_spec(
            {"habits": ["Morning Run", "Read 20 Pages", "Meditate"]}
        )
        self.norm = eg._normalize_spec(self.spec)
        first = _current_month_first()
        y2, m2 = (
            (first.year + 1, 1) if first.month == 12 else (first.year, first.month + 1)
        )
        self.n_m1 = _days_in_month(first.year, first.month)
        self.n_m2 = _days_in_month(y2, m2)
        self.n_days = self.n_m1 + self.n_m2
        self.r0 = 5
        self.rM1 = 4 + self.n_m1
        self.rN = 4 + self.n_days
        self.S = self.rN + 3

    def _sheet(self, name: str) -> dict:
        return next(s for s in self.norm["sheets"] if s["name"] == name)

    def test_spec_validates_clean(self):
        errors, warnings = eg.validate_workbook_spec(self.spec)
        assert errors == []
        assert not [w for w in warnings if "above the table" in w]

    def test_sheet_order_and_hidden_calc(self):
        assert [s["name"] for s in self.norm["sheets"]] == [
            "Tracker",
            "Dashboard",
            "Habits",
            "Instructions",
            "Calc",
        ]
        assert self.norm["sheets"][4].get("hidden") is True
        assert self.norm["sheets"][0].get("hidden") is None

    def test_tracker_geometry_and_formula_lattice(self):
        tracker = self._sheet("Tracker")
        table = tracker["tables"][0]
        assert table["start_cell"] == "A4"
        assert len(table["rows"]) == self.n_days
        first, second = table["rows"][0], table["rows"][1]
        # weekday from the row's own date; score over the active flags
        assert (
            first[1]
            == '=CHOOSE(WEEKDAY(A5,2),"Mon","Tue","Wed","Thu","Fri","Sat","Sun")'
        )
        assert first[12] == '=SUMPRODUCT((C5:L5="✓")*Calc!$C$1:$L$1)'
        assert first[13] == "=IF(Calc!$N$1=0,0,M5/Calc!$N$1)"
        assert second[12] == '=SUMPRODUCT((C6:L6="✓")*Calc!$C$1:$L$1)'
        # habit headers are LIVE refs to the Habits sheet names
        assert table["headers"][2] == "=Habits!$A$5"
        assert table["headers"][11] == "=Habits!$A$14"
        assert tracker["freeze_panes"] == "C5"
        # marks + notes editable, dates/day/scores locked
        assert tracker["protect"]["unlocked"] == [
            f"C{self.r0}:L{self.rN}",
            f"O{self.r0}:O{self.rN}",
        ]
        assert len(tracker["data_validation"]) == 1
        assert tracker["data_validation"][0]["values"] == ["✓", "x"]
        # ✓ / x rules carry stop_if_true so today's gold row can't repaint them
        cf = {c["range"]: c for c in tracker["conditional_formats"]}
        assert cf[f"C{self.r0}:L{self.rN}"]["rules"][0]["stop_if_true"] is True
        assert cf[f"A{self.r0}:O{self.rN}"]["rules"][0]["value"] == "$A5=TODAY()"

    def test_calc_helpers_and_stats_formulas(self):
        calc = self._sheet("Calc")
        helpers = calc["tables"][0]
        assert helpers["start_cell"] == "C4"
        assert len(helpers["rows"]) == self.n_days  # 1:1 with Tracker rows
        assert helpers["rows"][0][0] == '=IF(Tracker!C5="✓",1,0)'
        assert helpers["rows"][1][0] == '=IF(Tracker!C6="✓",C5+1,0)'
        assert helpers["rows"][0][9] == '=IF(Tracker!L5="✓",1,0)'
        # anchors
        blocks = {b["cell"]: b["text"] for b in calc["text_blocks"]}
        assert blocks["N1"] == "=SUM(C1:L1)"
        assert blocks["P1"] == (
            f"=IFERROR(MATCH(TODAY(),Tracker!$A$5:$A${self.rN},1),0)"
        )
        assert blocks["P2"] == (f'=COUNTIF(Tracker!$A$5:$A${self.rM1},"<="&TODAY())')
        assert blocks["C1"] == '=IF(Habits!$C$5="Yes",1,0)'
        # stats table: one row per habit, every ref from THIS layout
        stats = calc["tables"][1]
        assert stats["start_cell"] == f"A{self.S}"
        row1 = stats["rows"][0]
        assert row1[0] == "=Habits!$A$5"
        assert row1[1] == (
            "=IF($P$1=0,0,"
            "IF(ISTEXT(INDEX(Tracker!C$5:C${rN},$P$1)),"
            "INDEX(C$5:C${rN},$P$1),"
            "IF($P$1=1,0,INDEX(C$5:C${rN},$P$1-1))))"
        ).format(rN=self.rN)
        assert row1[2] == f"=MAX(C5:C{self.rN})"
        assert row1[3] == f'=COUNTIF(Tracker!C5:C{self.rN},"✓")'
        assert row1[4] == f'=COUNTIF(Tracker!C5:C{self.rM1},"✓")'
        assert row1[5] == f"=IF($P$2=0,0,E{self.S + 1}/$P$2)"
        assert row1[6] == f'=IF(Habits!$C$5="Yes",F{self.S + 1},9)'

    def test_habits_sheet_stats_are_calc_references(self):
        habits = self._sheet("Habits")
        table = habits["tables"][0]
        assert table["start_cell"] == "A4"
        assert len(table["rows"]) == 10
        row1 = table["rows"][0]
        assert row1[0] == "Morning Run"
        assert row1[2] == "Yes"
        assert row1[4] == f"=Calc!$B${self.S + 1}"
        assert row1[5] == f"=Calc!$C${self.S + 1}"
        assert row1[6] == f"=Calc!$D${self.S + 1}"
        assert row1[7] == f"=Calc!$F${self.S + 1}"
        # filler habits beyond the three given are inactive
        assert table["rows"][3][0] == "Habit 4"
        assert table["rows"][3][2] == "No"
        # dropdowns for Target and Active
        ranges = {dv["range"] for dv in habits["data_validation"]}
        assert ranges == {"B5:B14", "C5:C14"}
        # name/target/active/start/color editable — stats locked
        assert habits["protect"]["unlocked"] == [
            "A5:A14",
            "B5:B14",
            "C5:C14",
            "D5:D14",
            "I5:I14",
        ]

    def test_dashboard_stats_streak_table_and_charts(self):
        dash = self._sheet("Dashboard")
        blocks = {b["cell"]: b["text"] for b in dash["text_blocks"]}
        assert blocks["B3"] == "=TODAY()"
        assert blocks["B7"] == (
            "=IF((Calc!$P$2*Calc!$N$1)=0,0,"
            f'COUNTIF(Tracker!$C$5:$L${self.rM1},"✓")/(Calc!$P$2*Calc!$N$1))'
        )
        # empty-tracker guard → em dash, not #N/A from MATCH
        assert blocks["B13"].startswith("=IF(COUNTIF")
        assert '"—"' in blocks["B13"]
        # attention pick uses the inactive-mask column so unused rows
        # never win "needs attention"
        assert f"Calc!$G${self.S + 1}:$G${self.S + 10}" in blocks["B14"]
        streak = dash["tables"][0]
        assert streak["start_cell"] == "A17"
        assert len(streak["rows"]) == 10
        assert streak["rows"][0][0] == "=Habits!$A$5"
        assert streak["rows"][0][1] == f"=Calc!$B${self.S + 1}"
        assert streak["rows"][9][3] == f"=Calc!$F${self.S + 10}"
        # charts read the live table; rates render as percentages
        bar, line = dash["charts"]
        assert bar["type"] == "bar"
        assert bar["categories_range"] == "Dashboard!$A$18:$A$27"
        assert bar["series"][0]["values_range"] == "Dashboard!$D$18:$D$27"
        assert bar["value_numfmt"] == "0%"
        assert bar["show_values"] is True
        assert line["type"] == "line"
        assert line["categories_range"] == f"Tracker!$A$5:$A${self.rM1}"
        assert line["series"][0]["values_range"] == f"Tracker!$N$5:$N${self.rM1}"

    def test_converter_round_trip_structure(self, tmp_path):
        out = tmp_path / "habit.xlsx"
        eg._build_xlsx(self.norm, out)
        wb = load_workbook(out)
        assert wb.sheetnames == [
            "Tracker",
            "Dashboard",
            "Habits",
            "Instructions",
            "Calc",
        ]
        tr = wb["Tracker"]
        assert tr.freeze_panes == "C5"
        assert tr.protection.sheet is True
        assert tr["C5"].protection.locked is False  # marks editable
        assert tr["M5"].protection.locked is True  # formulas locked
        assert len(tr.data_validations.dataValidation) == 1
        assert tr.data_validations.dataValidation[0].formula1 == '"✓,x"'
        assert len(list(tr.conditional_formatting)) == 3
        assert wb["Calc"].sheet_state == "hidden"
        assert wb["Habits"].freeze_panes == "A5"
        dash = wb["Dashboard"]
        assert len(dash._charts) == 2
        assert dash.protection.sheet is True


class TestHabitTrackerRouting:
    @pytest.mark.asyncio
    async def test_habit_tracker_routes_to_template(self, tmp_path, monkeypatch):
        import json

        async def fake_llm(messages, model=None, **_):
            assert "route spreadsheet requests" in messages[0]["content"]
            return json.dumps(
                {
                    "pattern": "habit_tracker",
                    "params": {
                        "habits": [
                            {"name": "Meditation"},
                            {"name": "Morning Run"},
                            {"name": "Read 20 pages"},
                        ]
                    },
                }
            )

        async def must_not_run(brief, requirements, model=None, **_):
            raise AssertionError("AI path must not run when pattern matches")

        monkeypatch.setattr(eg, "_call_llm", fake_llm)
        monkeypatch.setattr(eg, "_generate_workbook_json", must_not_run)
        monkeypatch.setattr(eg, "_get_reports_dir", lambda: tmp_path)
        result = await eg.generate_spreadsheet(
            "habit tracker for meditation, running and reading"
        )
        assert result["pattern"] == "habit_tracker"
        assert result["sheet_count"] == 5
        assert result["sheet_names"] == [
            "Tracker",
            "Dashboard",
            "Habits",
            "Instructions",
            "Calc",
        ]
        assert result["chart_count"] == 2
        assert result["formula_count"] > 700  # helpers + stats + daily formulas
        assert "habit_tracker template" in result["summary"]
        assert (tmp_path / f"{result['report_id']}.xlsx").exists()

    def test_gate_regex_matches_habit_briefs(self):
        assert eg._PATTERN_GATE_RE.search("build me a habit tracker")
        assert eg._PATTERN_GATE_RE.search("track my daily streaks")
        assert eg._PATTERN_GATE_RE.search("morning routine spreadsheet")
