from datetime import date
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from openpyxl import Workbook

from desk.models import Loan, Officer, Role, User


class LoanWorkbookImportTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="cashier", password="pw-Test-12345", role=Role.CASHIER)
        officer = Officer.objects.create(name="Oscar", branch="G")
        Loan.objects.create(
            legacy_id="G1", branch="G", serial_no=1, client_name="Existing Client",
            officer=officer, date_issued=date(2026, 1, 1), due_date=date(2026, 2, 1),
            principal=100, interest=13, total_due=113)
        self.client.force_login(self.user)

    def workbook(self):
        book = Workbook()
        gulu = book.active
        gulu.title = "Gulu"
        gulu.append(["Serial No.", "Client name", "Date issued", "Repayment date",
                     "Principal Issued", "Interest charged", "Principal + Interest",
                     "Amount received", "Details", "Loan Officer", "Loan Status"])
        gulu.append([1, "Existing Client", date(2026, 1, 1), date(2026, 2, 1), 100, 13, 113, 0,
                     "Business loan", "Oscar", "Current"])
        gulu.append([2, "New Gulu Client", date(2026, 3, 1), date(2026, 4, 1), 200, 26, 226, 10,
                     "Salary loan", "Oscar", "Current"])
        arua = book.create_sheet("Arua")
        arua.append(["Report title"])
        arua.append(["S/N", "Client name", "Date issued", "Repayment date", "Principal Issued",
                     "Interest charged", "Principal + Interest", "Processing Fee",
                     "Total Amount received", "Loan Officer", "Loan Status"])
        arua.append([1, "New Arua Client", date(2026, 5, 1), date(2026, 6, 1), 300, 39, 339, 18,
                     0, "Sangai Moris", "Current"])
        output = BytesIO()
        book.save(output)
        return SimpleUploadedFile(
            "Loan Report.xlsx", output.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    def test_import_adds_new_loans_and_skips_existing(self):
        response = self.client.post(reverse("loan_import"), {"workbook": self.workbook()})

        self.assertEqual(response.status_code, 302)
        self.assertEqual(Loan.objects.count(), 3)
        self.assertTrue(Loan.objects.filter(legacy_id="G2", client_name="New Gulu Client").exists())
        self.assertTrue(Loan.objects.filter(legacy_id="A1", client_name="New Arua Client").exists())
        loan_list = self.client.get(reverse("loan_list"))
        self.assertContains(loan_list, "data-open-dialog=\"loan-import-dialog\"")
        self.assertContains(loan_list, "class=\"import-dialog\"")

    def test_import_requires_add_loan_permission(self):
        advisor = User.objects.create_user(
            username="advisor", password="pw-Test-12345", role=Role.ADVISOR)
        self.client.force_login(advisor)

        response = self.client.post(reverse("loan_import"), {"workbook": self.workbook()})

        self.assertEqual(response.status_code, 403)
