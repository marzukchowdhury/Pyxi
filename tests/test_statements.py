"""Statements: a bank or card statement file read into Penny's rows.

Every file here is made up: invented shops beside a few well-known ones, no real person,
account number or address. The CSVs are written to a temporary folder, the text PDF is drawn
with reportlab in the test, and the PDF line reader is also tested straight from text.

No network, no model.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pyxi.agents.statements import (
    Statement,
    StatementError,
    clean_merchant,
    read_statement,
    read_statement_text,
)


def _csv(tmp_path: Path, text: str, name: str = "statement.csv", bom: bool = False) -> Statement:
    path = tmp_path / name
    path.write_bytes((b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8"))
    return read_statement(path)


def _seen(st: Statement) -> list[tuple[str, str, float]]:
    return [(r.day, r.merchant, r.amount) for r in st.rows]


# ------------------------------------------------------------------------------ merchant names
@pytest.mark.parametrize(
    ("line", "name"),
    [
        ("UBER *TRIP HELP.UBER.COM", "Uber"),
        ("UBER   *EATS PENDING", "Uber Eats"),
        ("UBEREATS TORONTO ON", "Uber Eats"),
        ("AMZN Mktp CA*2K4LX0QZ3", "Amazon"),
        ("AMAZON.CA*RT4XY11Z0 AMAZON.CA ON", "Amazon"),
        ("SQ *BLUE DOOR CAFE VANCOUVER BC", "Blue Door Cafe"),
        ("POS PURCHASE - TIM HORTONS #1234", "Tim Hortons"),
        ("NETFLIX.COM 866-579-7172", "Netflix"),
        ("APPLE.COM/BILL 866-712-7753 ON", "Apple"),
        ("GOOGLE *YouTubePremium", "Google"),
        ("TST* MAPLE LEAF DINER NEW WESTMINSTER BC", "Maple Leaf Diner"),
        ("PAYPAL *LANTERNBOOKS 4029357733", "Lanternbooks"),
        ("VISA DEBIT PURCHASE - EXAMPLESHOP.COM 800-555-0100", "Exampleshop"),
        ("INTERAC PURCHASE - CVS PHARMACY #0042", "CVS Pharmacy"),
        ("REFUND - TIM HORTONS #0987", "Tim Hortons"),
    ],
)
def test_clean_merchant(line: str, name: str) -> None:
    assert clean_merchant(line) == name


def test_one_merchant_one_name() -> None:
    """Totals group on the name: another store number or city must not make another merchant."""
    lines = [
        "TIM HORTONS #1234",
        "POS PURCHASE - TIM HORTONS #0987 BURNABY BC",
        "tim hortons #22",
        "INTERAC TIM HORTONS 4411",
    ]
    assert {clean_merchant(line) for line in lines} == {"Tim Hortons"}


# ------------------------------------------------------------------------------ CSV
BANK = """Date,Description,Amount,Balance
2026-11-02,POS PURCHASE - TIM HORTONS #1234,-4.75,1995.25
2026-11-03,UBER *TRIP HELP.UBER.COM,-18.40,1976.85
2026-11-05,"SQ *BLUE DOOR CAFE VANCOUVER, BC",-12.00,1964.85
2026-11-06,NETFLIX.COM 866-579-7172,"-1,020.99",943.86
2026-11-14,PAYROLL DEPOSIT NORTHWIND LTD,2400.00,3343.86
2026-11-20,MONTHLY ACCOUNT FEE,-4.00,3339.86
"""


def test_header_and_signed_amount_spending_negative(tmp_path: Path) -> None:
    st = _csv(tmp_path, BANK)
    assert _seen(st) == [
        ("2026-11-02", "Tim Hortons", 4.75),
        ("2026-11-03", "Uber", 18.40),
        ("2026-11-05", "Blue Door Cafe", 12.00),
        ("2026-11-06", "Netflix", 1020.99),  # quoted, with a thousands separator
        ("2026-11-20", "Monthly Account Fee", 4.00),
    ]
    assert (st.first, st.last, st.skipped, st.source) == (
        "2026-11-02",
        "2026-11-20",
        0,
        "statement.csv",
    )
    uber = st.rows[1]
    assert uber.subject == "UBER *TRIP HELP.UBER.COM"
    assert (uber.email_id, uber.order_no, uber.category) == ("", "", "Transport")
    assert st.rows[0].category == "Eating out"


def test_payroll_deposit_is_not_a_refund(tmp_path: Path) -> None:
    st = _csv(tmp_path, BANK)
    assert not [r for r in st.rows if "PAYROLL" in r.subject]
    assert all(r.amount > 0 for r in st.rows)


def test_fees_and_interest_are_kept_as_spending(tmp_path: Path) -> None:
    st = _csv(
        tmp_path,
        "Date,Description,Amount\n"
        "2026-11-03,UBER *TRIP,-10.00\n"
        "2026-11-20,MONTHLY ACCOUNT FEE,-4.00\n"
        "2026-11-21,OVERDRAFT INTEREST,-1.13\n",
    )
    assert [(r.amount, r.category) for r in st.rows[1:]] == [
        (4.00, "Bills and utilities"),
        (1.13, "Bills and utilities"),
    ]


CARD = """Transaction Date,Posted Date,Description,Amount
11/02/2026,11/03/2026,AMZN Mktp CA*2K4LX0QZ3,$54.20
11/04/2026,11/05/2026,UBER *EATS PENDING,$31.10
11/07/2026,11/08/2026,SQ *BLUE DOOR CAFE VANCOUVER BC,$6.50
11/09/2026,11/10/2026,PAYMENT - THANK YOU,-$500.00
11/11/2026,11/12/2026,AMZN Mktp CA*7HH2PP0L1,($20.00)
11/12/2026,11/13/2026,PAYMENT RECEIVED,-$10.00
11/15/2026,11/16/2026,AUTOPAY 5512,-$25.00
11/18/2026,11/19/2026,INTEREST CHARGE ON PURCHASES,$3.21
"""


def test_header_and_signed_amount_spending_positive(tmp_path: Path) -> None:
    st = _csv(tmp_path, CARD)
    assert _seen(st) == [
        ("2026-11-02", "Amazon", 54.20),
        ("2026-11-04", "Uber Eats", 31.10),
        ("2026-11-07", "Blue Door Cafe", 6.50),
        ("2026-11-11", "Amazon", -20.00),
        ("2026-11-18", "Interest Charge On Purchases", 3.21),
    ]
    assert st.currency == "$"
    assert st.rows[1].category == "Eating out"
    assert st.rows[-1].category == "Bills and utilities"


def test_card_payments_are_skipped(tmp_path: Path) -> None:
    st = _csv(tmp_path, CARD)
    assert not [r for r in st.rows if "PAYMENT" in r.subject or "AUTOPAY" in r.subject]
    assert st.skipped == 0  # left out on purpose, not unreadable


def test_refund_from_a_merchant_already_paid_is_negative(tmp_path: Path) -> None:
    """The Amazon credit says nothing about a refund; it matches the earlier Amazon charge."""
    st = _csv(tmp_path, CARD)
    back = [r for r in st.rows if r.amount < 0]
    assert [(r.merchant, r.amount, r.category) for r in back] == [("Amazon", -20.00, "Shopping")]


def test_refund_that_says_so_is_negative(tmp_path: Path) -> None:
    st = _csv(
        tmp_path,
        "Date,Details,Amount\n"
        "2026-10-02,LANTERN BOOKS 0091,-40.00\n"
        "2026-10-03,CORNER HARDWARE,-15.00\n"
        "2026-10-09,REFUND - PINE OUTFITTERS,25.00\n"
        "2026-10-10,CRA TAX REFUND,310.00\n",
    )
    assert _seen(st)[-1] == ("2026-10-09", "Pine Outfitters", -25.00)
    assert len(st.rows) == 3  # the tax refund is income


def test_debit_and_credit_columns(tmp_path: Path) -> None:
    st = _csv(
        tmp_path,
        "Posting Date,Payee,Withdrawals,Deposits,Balance\n"
        "2026-11-02,TIM HORTONS #1234,4.75,,995.25\n"
        "2026-11-03,LANTERN BOOKS 0091,40.00,,955.25\n"
        "2026-11-06,LANTERN BOOKS 0091 RETURN,,40.00,995.25\n"
        "2026-11-14,PAYROLL NORTHWIND LTD,,2400.00,3395.25\n"
        "2026-11-15,TRANSFER TO SAVINGS,500.00,,2895.25\n"
        "2026-11-16,INTERAC E-TRANSFER TO PIANO LESSONS,60.00,,2835.25\n",
    )
    assert _seen(st) == [
        ("2026-11-02", "Tim Hortons", 4.75),
        ("2026-11-03", "Lantern Books", 40.00),
        ("2026-11-06", "Lantern Books", -40.00),
        ("2026-11-16", "E-Transfer To Piano Lessons", 60.00),
    ]


def test_amount_with_cr_and_dr_marks(tmp_path: Path) -> None:
    st = _csv(
        tmp_path,
        "Date,Transaction,Amount\n"
        "2026-11-02,CORNER HARDWARE,15.00 DR\n"
        "2026-11-03,CORNER HARDWARE REFUND,15.00 CR\n"
        "2026-11-04,PAYROLL NORTHWIND LTD,900.00CR\n",
    )
    assert _seen(st) == [
        ("2026-11-02", "Corner Hardware", 15.00),
        ("2026-11-03", "Corner Hardware", -15.00),
    ]


def test_no_header(tmp_path: Path) -> None:
    """Date, description, money out, money in, balance: told apart by what the cells hold."""
    st = _csv(
        tmp_path,
        "11/02/2026,TIM HORTONS #1234,4.75,,995.25\n"
        "11/03/2026,UBER *TRIP HELP.UBER.COM,18.40,,976.85\n"
        "11/06/2026,UBER *TRIP HELP.UBER.COM,,18.40,995.25\n"
        "11/14/2026,PAYROLL NORTHWIND LTD,,2400.00,3395.25\n"
        "11/20/2026,CORNER HARDWARE,15.00,,3380.25\n",
    )
    assert _seen(st) == [
        ("2026-11-02", "Tim Hortons", 4.75),
        ("2026-11-03", "Uber", 18.40),
        ("2026-11-06", "Uber", -18.40),
        ("2026-11-20", "Corner Hardware", 15.00),
    ]
    assert st.currency == ""


def test_no_header_amount_then_balance(tmp_path: Path) -> None:
    st = _csv(
        tmp_path,
        "20261102,TIM HORTONS #1234,-4.75,995.25\n"
        "20261103,CORNER HARDWARE,-15.00,980.25\n"
        "20261114,PAYROLL NORTHWIND LTD,2400.00,3380.25\n",
    )
    assert _seen(st) == [
        ("2026-11-02", "Tim Hortons", 4.75),
        ("2026-11-03", "Corner Hardware", 15.00),
    ]


def test_preamble_lines_and_bom(tmp_path: Path) -> None:
    st = _csv(
        tmp_path,
        "Account,Everyday Chequing\n"
        "From,2026-11-01\n"
        "To,2026-11-30\n"
        "\n"
        "Date,Description,Amount (CAD)\n"
        "2026-11-02,TIM HORTONS #1234,-4.75\n"
        "2026-11-03,CORNER HARDWARE,-15.00\n"
        "pending,CORNER HARDWARE,\n"
        "2026-11-09,LANTERN BOOKS 0091,\n",
        bom=True,
    )
    assert _seen(st) == [
        ("2026-11-02", "Tim Hortons", 4.75),
        ("2026-11-03", "Corner Hardware", 15.00),
    ]
    assert st.currency == "CAD"
    assert st.skipped == 1  # the line with a date and no amount


def test_day_first_dates(tmp_path: Path) -> None:
    """25/11 can only be a day, so 03/11 in the same file is the 3rd of November."""
    st = _csv(
        tmp_path,
        "Date,Description,Amount\n"
        "03/11/2026,CORNER HARDWARE,-15.00\n"
        "25/11/2026,LANTERN BOOKS 0091,-40.00\n",
    )
    assert [r.day for r in st.rows] == ["2026-11-03", "2026-11-25"]


def test_month_first_is_the_default(tmp_path: Path) -> None:
    st = _csv(
        tmp_path,
        "Date,Description,Amount\n"
        "03/11/2026,CORNER HARDWARE,-15.00\n"
        "04/12/2026,LANTERN BOOKS 0091,-40.00\n",
    )
    assert [r.day for r in st.rows] == ["2026-03-11", "2026-04-12"]


@pytest.mark.parametrize(
    "written",
    ["2026-11-03", "11/03/2026", '"Nov 3, 2026"', "03 Nov 2026", "20261103", "3-Nov-26"],
)
def test_date_spellings(tmp_path: Path, written: str) -> None:
    st = _csv(tmp_path, f"Date,Description,Amount\n{written},CORNER HARDWARE,-15.00\n")
    assert [r.day for r in st.rows] == ["2026-11-03"]


def test_rows_come_out_oldest_first(tmp_path: Path) -> None:
    st = _csv(
        tmp_path,
        "Date,Description,Amount\n"
        "2026-11-20,CORNER HARDWARE,-15.00\n"
        "2026-11-03,LANTERN BOOKS 0091,-40.00\n",
    )
    assert [r.day for r in st.rows] == ["2026-11-03", "2026-11-20"]


def test_semicolons_and_decimal_commas(tmp_path: Path) -> None:
    st = _csv(
        tmp_path,
        "Date;Description;Amount\n"
        "03.11.2026;CORNER HARDWARE;-15,50\n"
        "25.11.2026;LANTERN BOOKS;-1.240,00\n",
    )
    assert _seen(st) == [
        ("2026-11-03", "Corner Hardware", 15.50),
        ("2026-11-25", "Lantern Books", 1240.00),
    ]


# ------------------------------------------------------------------------------ PDF
CARD_PDF_LINES = [
    "Example Bank Rewards Card",
    "Statement period Oct 4, 2026 to Nov 3, 2026",
    "Trans date Post date Description Amount",
    "Oct 05 Oct 06 UBER *TRIP HELP.UBER.COM $18.40",
    "Oct 09 Oct 10 SQ *BLUE DOOR CAFE VANCOUVER BC $6.50",
    "Oct 12 Oct 13 PAYMENT - THANK YOU -$500.00",
    "Oct 20 Oct 21 AMZN Mktp CA*2K4LX0QZ3 $1,054.20",
    "Oct 25 Oct 26 AMZN Mktp CA*9ZZ1QK2M4 $20.00 CR",
    "Nov 01 Nov 02 FOREIGN CURRENCY CONVERSION",
    "Total new charges 1,079.10",
]
CARD_PDF_ROWS = [
    ("2026-10-05", "Uber", 18.40),
    ("2026-10-09", "Blue Door Cafe", 6.50),
    ("2026-10-20", "Amazon", 1054.20),
    ("2026-10-25", "Amazon", -20.00),
]


def test_pdf_lines_from_text() -> None:
    st = read_statement_text("\n".join(CARD_PDF_LINES), "card.pdf")
    assert _seen(st) == CARD_PDF_ROWS
    assert st.skipped == 1  # starts with a date, has no amount
    assert (st.currency, st.source) == ("$", "card.pdf")


def test_text_pdf_drawn_with_reportlab(tmp_path: Path) -> None:
    """A real PDF file with a text layer, read through pypdf."""
    canvas = pytest.importorskip("reportlab.pdfgen.canvas")
    path = tmp_path / "card.pdf"
    page = canvas.Canvas(str(path))
    for i, line in enumerate(CARD_PDF_LINES):
        page.drawString(40, 780 - 18 * i, line)
    page.save()
    st = read_statement(path)
    assert _seen(st) == CARD_PDF_ROWS
    assert (st.skipped, st.source) == (1, "card.pdf")


def test_pdf_bank_statement_uses_the_running_balance() -> None:
    """Money out and money in look the same in the text; the balance says which is which."""
    st = read_statement_text(
        "Everyday Chequing 2026-11-01 to 2026-11-30\n"
        "2026-11-01 Opening balance 1,000.00\n"
        "2026-11-02 TIM HORTONS #1234 4.75 995.25\n"
        "2026-11-03 LANTERN BOOKS 0091 40.00 955.25\n"
        "2026-11-06 LANTERN BOOKS 0091 40.00 995.25\n"
        "2026-11-14 PAYROLL NORTHWIND LTD 2,400.00 3,395.25\n"
        "2026-11-20 CORNER HARDWARE 15.00 3,380.25\n"
    )
    assert _seen(st) == [
        ("2026-11-02", "Tim Hortons", 4.75),
        ("2026-11-03", "Lantern Books", 40.00),
        ("2026-11-06", "Lantern Books", -40.00),
        ("2026-11-20", "Corner Hardware", 15.00),
    ]


def test_pdf_dates_without_a_year_over_new_year() -> None:
    st = read_statement_text(
        "Statement period Dec 4, 2026 to Jan 3, 2027\n"
        "12/28 CORNER HARDWARE 15.00\n"
        "01/02 LANTERN BOOKS 0091 40.00\n"
    )
    assert [r.day for r in st.rows] == ["2026-12-28", "2027-01-02"]


def test_scanned_pdf(tmp_path: Path) -> None:
    """A page with no text on it, the way a scan comes."""
    from pypdf import PdfWriter

    path = tmp_path / "scan.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    with path.open("wb") as fh:
        writer.write(fh)
    with pytest.raises(StatementError, match=r"scanned statement.*CSV"):
        read_statement(path)


def test_not_really_a_pdf(tmp_path: Path) -> None:
    path = tmp_path / "broken.pdf"
    path.write_bytes(b"this is not a pdf at all")
    with pytest.raises(StatementError, match="doesn't open as a PDF"):
        read_statement(path)


# ------------------------------------------------------------------------------ errors
def _plain(message: str) -> bool:
    return message.isascii() and "\n" not in message and len(message) < 200


def test_unknown_extension(tmp_path: Path) -> None:
    path = tmp_path / "statement.xlsx"
    path.write_bytes(b"PK")
    with pytest.raises(StatementError, match="CSV or a PDF") as err:
        read_statement(path)
    assert _plain(str(err.value))


@pytest.mark.parametrize("content", [b"", b"  \r\n\r\n"])
def test_empty_file(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "statement.csv"
    path.write_bytes(content)
    with pytest.raises(StatementError, match="is empty") as err:
        read_statement(path)
    assert _plain(str(err.value))


@pytest.mark.parametrize(
    "text",
    [
        "these are my notes\nnothing to see here\n",
        "Date,Description,Amount\n",
        "Name,Email\nSam Example,sam@example.com\n",
    ],
)
def test_no_transactions(tmp_path: Path, text: str) -> None:
    path = tmp_path / "notes.csv"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(StatementError, match="couldn't find any transactions") as err:
        read_statement(path)
    assert _plain(str(err.value))


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(StatementError, match="can't open"):
        read_statement(tmp_path / "gone.csv")


def test_pdf_text_with_no_transactions() -> None:
    with pytest.raises(StatementError, match="couldn't find any transactions"):
        read_statement_text("Thank you for banking with us.\nSee you next month.\n", "x.pdf")
