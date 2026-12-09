"""Import Loan Report workbooks into the loan database.

The supplied report has slightly different column layouts on the Gulu and
Arua sheets. Columns are matched by their headers and existing loans are
skipped so the import can safely be repeated.
"""
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import re

from django.db import transaction
from openpyxl import load_workbook

from . import rules
from .models import Loan, Officer


class LoanWorkbookError(ValueError):
    """Raised when an uploaded workbook is not a supported Loan Report."""


def _header_key(value):
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


def _text(value, max_length=None):
    if value is None:
        return ""
    value = str(value).strip()
    return value[:max_length] if max_length else value


def _number(value, default=0):
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return int(value)
    try:
        if isinstance(value, (int, float, Decimal)):
            return int(round(value))
        cleaned = str(value).replace(",", "").replace(" ", "").strip()
        if cleaned in ("", "-"):
            return default
        return int(Decimal(cleaned))
    except (InvalidOperation, TypeError, ValueError):
        return default


def _date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raw = _text(value)
    if not raw:
        return None
    parsed = rules.parse_date(raw)
    if parsed:
        return parsed
    for fmt in ("%m/%d/%Y", "%d/%m/%Y", "%m-%d-%Y", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


HEADER_ALIASES = {
    "serial_no": {"serialno", "sn"},
    "client_name": {"clientname"},
    "date_issued": {"dateissued"},
    "due_date": {"repaymentdate"},
    "payment_date_text": {"daterepaymentreceived", "datepaymentreceived"},
    "principal": {"principalissued"},
    "interest": {"interestcharged"},
    "total_due": {"principalinterest"},
    "processing_fee": {"processingfee"},
    "amount_received": {"amountreceived", "totalamountreceived"},
    "penalty": {"penaltyamount"},
    "loan_type": {"details"},
    "receipt_no": {"voucherreceiptno"},
    "received_by": {"receivedby"},
    "client_contact": {"clientcontact"},
    "guarantor_contact": {"guarantorcontact"},
    "officer": {"officer", "loanofficer"},
    "remarks": {"remarks"},
    "status": {"loanstatus"},
}


def _find_headers(rows):
    for row_number, row in enumerate(rows, start=1):
        keys = {_header_key(value) for value in row}
        if "clientname" in keys and ("dateissued" in keys or "repaymentdate" in keys):
            return row_number, {
                field: index for index, value in enumerate(row)
                for field, aliases in HEADER_ALIASES.items()
                if _header_key(value) in aliases
            }
    raise LoanWorkbookError("No loan table headers were found in a workbook sheet.")


def _cell(row, columns, field):
    index = columns.get(field)
    return row[index] if index is not None and index < len(row) else None


def _natural_key(branch, values):
    serial = _number(values.get("serial_no"), default=None)
    if serial is not None:
        return branch, "serial", serial
    return (branch, "loan", _text(values.get("client_name")).casefold(),
            values.get("date_issued"), values.get("due_date"), values.get("total_due", 0))


def _officer_for(name, branch, officers):
    cleaned = rules.clean_officer(name, branch)
    if cleaned == "Unassigned":
        return None
    key = (branch, cleaned.casefold())
    if key not in officers:
        officer = Officer.objects.filter(branch=branch, name__iexact=cleaned).first()
        if officer is None:
            officer = Officer.objects.create(branch=branch, name=rules.proper(cleaned))
        officers[key] = officer
    return officers[key]


@transaction.atomic
def import_loan_workbook(uploaded_file, created_by=None):
    """Import an uploaded Loan Report workbook and return import statistics."""
    try:
        workbook = load_workbook(uploaded_file, read_only=True, data_only=True)
    except Exception as exc:
        raise LoanWorkbookError("The uploaded file is not a readable Excel workbook.") from exc

    existing_keys = set()
    for loan in Loan.objects.only("branch", "legacy_id", "serial_no", "client_name",
                                  "date_issued", "due_date", "total_due"):
        if loan.legacy_id:
            legacy_serial = loan.legacy_id[1:]
            existing_keys.add((loan.branch, "serial", int(legacy_serial)
                               if legacy_serial.isdigit() else legacy_serial))
        if loan.serial_no is not None:
            existing_keys.add((loan.branch, "serial", loan.serial_no))
        existing_keys.add(_natural_key(loan.branch, {
            "client_name": loan.client_name, "date_issued": loan.date_issued,
            "due_date": loan.due_date, "total_due": loan.total_due,
        }))

    officers = {(o.branch, o.name.casefold()): o for o in Officer.objects.all()}
    batch = []
    created = skipped = invalid = sheets = 0
    seen = set(existing_keys)

    try:
        for sheet in workbook.worksheets:
            title = sheet.title.strip().lower()
            branch = "A" if title.startswith("arua") else "G" if title.startswith("gulu") else None
            if branch is None:
                continue
            rows = sheet.iter_rows(values_only=True)
            _, columns = _find_headers(rows)
            sheets += 1
            for row in rows:
                client_name = _text(_cell(row, columns, "client_name"), 120)
                if not client_name or client_name.upper() in {"NOTE", "TOTAL"}:
                    continue
                issued = _date(_cell(row, columns, "date_issued"))
                due = _date(_cell(row, columns, "due_date"))
                principal = _number(_cell(row, columns, "principal"))
                interest = _number(_cell(row, columns, "interest"))
                total_due = _number(_cell(row, columns, "total_due"), principal + interest)
                amount_received = _number(_cell(row, columns, "amount_received"))
                serial = _number(_cell(row, columns, "serial_no"), default=None)
                values = {"serial_no": serial, "client_name": client_name,
                          "date_issued": issued, "due_date": due, "total_due": total_due}
                key = _natural_key(branch, values)
                if key in seen:
                    skipped += 1
                    continue
                if not issued and not due and not principal and not total_due:
                    invalid += 1
                    continue
                raw_issued = _cell(row, columns, "date_issued")
                raw_due = _cell(row, columns, "due_date")
                notes = []
                if raw_issued and not issued:
                    notes.append(f"Date issued as entered: {raw_issued}")
                if raw_due and not due:
                    notes.append(f"Repayment date as entered: {raw_due}")
                out = max(0, total_due - amount_received)
                batch.append(Loan(
                    legacy_id=f"{branch}{serial}" if serial is not None else "",
                    branch=branch, serial_no=serial, client_name=client_name,
                    officer=_officer_for(_cell(row, columns, "officer"), branch, officers),
                    date_issued=issued, due_date=due, principal=principal, interest=interest,
                    total_due=total_due,
                    processing_fee=_number(_cell(row, columns, "processing_fee"), default=None),
                    amount_received=amount_received,
                    penalty=_number(_cell(row, columns, "penalty"), default=None),
                    loan_type=_text(_cell(row, columns, "loan_type"), 80),
                    client_contact=_text(_cell(row, columns, "client_contact"), 100),
                    guarantor_contact=_text(_cell(row, columns, "guarantor_contact"), 100),
                    status=rules.clean_status(_cell(row, columns, "status"), out),
                    remarks=_text(_cell(row, columns, "remarks"), 200),
                    receipt_no=_text(_cell(row, columns, "receipt_no"), 40),
                    received_by=_text(_cell(row, columns, "received_by"), 80),
                    payment_date_text=_text(_cell(row, columns, "payment_date_text"), 80),
                    import_note="; ".join(notes), created_by=created_by,
                ))
                seen.add(key)
                if len(batch) >= 500:
                    Loan.objects.bulk_create(batch)
                    created += len(batch)
                    batch = []
    finally:
        workbook.close()

    if not sheets:
        raise LoanWorkbookError("The workbook must contain a Gulu or Arua loan sheet.")
    if batch:
        Loan.objects.bulk_create(batch)
        created += len(batch)
    return {"created": created, "skipped": skipped, "invalid": invalid, "sheets": sheets}
