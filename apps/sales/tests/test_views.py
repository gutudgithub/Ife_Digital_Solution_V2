import uuid
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import PropertyMock, patch

from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.businesses.models import Branch, Business, BusinessMembership, MembershipRole
from apps.cash.services import open_cash_session
from apps.catalog.models import Product, ProductVariant, StockUnit
from apps.inventory.services import post_opening_balance
from apps.offline.services import (
    OfflineSaleDraftInput,
    OfflineSaleLineInput,
    sync_offline_sale,
)
from apps.sales.models import InternalReceipt, Sale, SaleStatus
from apps.sales.services import SaleQuantity, post_sale, save_sale_draft


class SalesViewTests(TestCase):
    owner: User
    cashier: User
    stock_employee: User
    business: Business
    branch: Branch
    other_branch: Branch
    owner_membership: BusinessMembership
    cashier_membership: BusinessMembership
    variant: ProductVariant

    def setUp(self) -> None:
        self.owner = User.objects.create_user(
            email="sales-view-owner@example.com",
            password="strong-test-password",
            full_name="Sales View Owner",
        )
        self.cashier = User.objects.create_user(
            email="sales-view-cashier@example.com",
            password="strong-test-password",
            full_name="Sales View Cashier",
        )
        self.stock_employee = User.objects.create_user(
            email="sales-view-stock@example.com",
            password="strong-test-password",
            full_name="Sales View Stock",
        )
        self.business = Business.objects.create(name="Sales View Shop", slug="sales-view-shop")
        self.branch = Branch.objects.create(
            business=self.business,
            name="Main",
            code="main",
        )
        self.other_branch = Branch.objects.create(
            business=self.business,
            name="Second",
            code="second",
        )
        self.owner_membership = BusinessMembership.objects.create(
            business=self.business,
            user=self.owner,
            assigned_branch=self.branch,
            role=MembershipRole.OWNER,
        )
        self.cashier_membership = BusinessMembership.objects.create(
            business=self.business,
            user=self.cashier,
            assigned_branch=self.branch,
            role=MembershipRole.CASHIER,
        )
        BusinessMembership.objects.create(
            business=self.business,
            user=self.stock_employee,
            assigned_branch=self.branch,
            role=MembershipRole.STOCK_EMPLOYEE,
        )
        for branch in (self.branch, self.other_branch):
            open_cash_session(
                actor=self.owner_membership,
                branch=branch,
                opening_float=Decimal("0.00"),
                idempotency_key=uuid.uuid4(),
            )
        product = Product.objects.create(business=self.business, name="Running Shoe")
        self.variant = ProductVariant.objects.create(
            business=self.business,
            product=product,
            sku="RUN-BLK-42",
            selling_price=Decimal("1800"),
            stock_unit=StockUnit.PAIR,
        )
        post_opening_balance(
            actor=self.owner_membership,
            branch=self.branch,
            variant=self.variant,
            quantity=Decimal("100"),
            unit_cost=Decimal("700"),
            idempotency_key=uuid.uuid4(),
        )

    def test_scanning_labels_and_branch_alerts(self) -> None:
        self.client.force_login(self.owner)
        other = Business.objects.create(name="Elsewhere", slug="elsewhere")
        foreign = ProductVariant.objects.create(
            business=other,
            product=Product.objects.create(business=other, name="Hidden"),
            sku="HIDDEN",
            selling_price=Decimal("22"),
            stock_unit=StockUnit.PAIR,
        )
        for name in ["catalog:labels", "sales:sale-create"]:
            page = self.client.get(reverse(name))
            self.assertContains(page, self.variant.label_code)
            self.assertNotContains(page, foreign.label_code)
            self.assertIn(
                "camera=(self)" if name.startswith("sales") else "camera=()",
                page["Permissions-Policy"],
            )
        page = self.client.get(reverse("dashboard"))
        self.assertEqual([i["branch"] for i in page.context["stock_alerts"]], ["Second"])
        self.client.force_login(self.cashier)
        self.assertEqual(self.client.get(reverse("catalog:labels")).status_code, 403)
        self.assertEqual(self.client.get(reverse("dashboard")).context["stock_alerts"], [])
        self.variant.low_stock_threshold = Decimal("100")
        self.variant.save()
        alerts = self.client.get(reverse("dashboard")).context["stock_alerts"]
        self.assertEqual([(i["branch"], i["on_hand"]) for i in alerts], [("Main", 100)])

    def _draft(
        self,
        *,
        actor: BusinessMembership | None = None,
        branch: Branch | None = None,
        sale_date: date | None = None,
    ) -> Sale:
        return save_sale_draft(
            actor=actor or self.cashier_membership,
            branch=branch or self.branch,
            sale_date=sale_date or timezone.localdate(),
            quantities=[SaleQuantity(self.variant.id, Decimal("1"))],
        )

    def _offline_draft(self) -> Sale:
        result = sync_offline_sale(
            actor=self.cashier_membership,
            draft=OfflineSaleDraftInput(
                local_draft_id=uuid.uuid4(),
                idempotency_key=uuid.uuid4(),
                business_id=self.business.id,
                branch_id=self.branch.id,
                drafted_by_id=self.cashier_membership.id,
                role_at_draft=self.cashier_membership.role,
                offline_created_at=timezone.now() - timedelta(days=3),
                payment_method="cash",
                telebirr_reference="",
                lines=(
                    OfflineSaleLineInput(
                        variant_id=self.variant.id,
                        quantity="1",
                        selling_price_snapshot="1800.00",
                        product_name_snapshot=self.variant.product.name,
                        variant_label_snapshot=str(self.variant),
                    ),
                ),
            ),
        )
        assert result.sale is not None
        return result.sale

    def test_new_sale_preselects_only_a_single_permitted_branch(self) -> None:
        self.client.force_login(self.cashier)
        response = self.client.get(reverse("sales:sale-create"))
        self.assertContains(response, f'value="{self.branch.id}" selected')
        self.assertNotContains(response, str(self.other_branch.id))
        self.client.force_login(self.owner)
        response = self.client.get(reverse("sales:sale-create"))
        self.assertContains(response, "Choose a branch")
        self.assertNotContains(response, f'value="{self.branch.id}" selected')

    def test_dashboard_shortcuts_follow_membership(self) -> None:
        self.client.force_login(self.cashier)
        response = self.client.get(reverse("dashboard"))
        self.assertContains(response, reverse("sales:sale-create"))
        self.assertNotContains(response, reverse("performance:dashboard"))
        self.client.force_login(self.stock_employee)
        response = self.client.get(reverse("dashboard"))
        self.assertNotContains(response, reverse("sales:sale-create"))
        self.assertContains(response, reverse("inventory:inventory-list"))

    def test_cashier_can_create_post_and_view_internal_receipt(self) -> None:
        self.client.force_login(self.cashier)
        create_response = self.client.post(
            reverse("sales:sale-create"),
            {
                "branch": str(self.branch.id),
                "sale_date": str(timezone.localdate()),
                "lines-TOTAL_FORMS": "1",
                "lines-INITIAL_FORMS": "0",
                "lines-MIN_NUM_FORMS": "1",
                "lines-MAX_NUM_FORMS": "1000",
                "lines-0-variant": str(self.variant.id),
                "lines-0-quantity": "2",
            },
        )

        sale = Sale.objects.get()
        self.assertRedirects(
            create_response,
            reverse("sales:sale-detail", args=[sale.id]),
        )
        self.assertEqual(sale.status, SaleStatus.DRAFT)
        post_response = self.client.post(
            reverse("sales:sale-post", args=[sale.id]),
            {
                "payment_method": "telebirr",
                "telebirr_reference": "DEMO TX 001",
                "payment_checked": "on",
                "idempotency_key": str(uuid.uuid4()),
            },
        )

        receipt = InternalReceipt.objects.get()
        self.assertRedirects(
            post_response,
            reverse("sales:receipt-detail", args=[receipt.id]),
        )
        receipt_response = self.client.get(reverse("sales:receipt-detail", args=[receipt.id]))
        self.assertContains(
            receipt_response,
            "This is an internal transaction record. It is not an official tax invoice.",
        )
        self.assertContains(receipt_response, "DEMO TX 001")
        self.assertContains(receipt_response, "ETB 3600.00")
        self.assertNotContains(receipt_response, "Public record verification")

    def test_cashier_never_sees_inventory_cost_or_value(self) -> None:
        sale = post_sale(
            actor=self.cashier_membership,
            sale=self._draft(),
            payment_method="cash",
            telebirr_reference="",
            idempotency_key=uuid.uuid4(),
        )
        self.client.force_login(self.cashier)

        response = self.client.get(reverse("sales:sale-detail", args=[sale.id]))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Assigned inventory unit cost")
        self.assertNotContains(response, "Inventory value reduction")
        self.assertNotContains(response, "700.00")

    def test_offline_backdated_sale_warns_at_posting_and_cash_session_report(
        self,
    ) -> None:
        sale = self._offline_draft()
        self.client.force_login(self.cashier)

        post_page = self.client.get(reverse("sales:sale-post", args=[sale.id]))

        self.assertContains(post_page, "Offline-origin draft")
        self.assertContains(post_page, "Cash-session date differs from the sale date")
        post_response = self.client.post(
            reverse("sales:sale-post", args=[sale.id]),
            {
                "payment_method": "cash",
                "telebirr_reference": "",
                "idempotency_key": str(uuid.uuid4()),
            },
        )
        self.assertEqual(post_response.status_code, 302)
        session = self.branch.cash_sessions.get(status="open")

        cash_page = self.client.get(reverse("cash:session-detail", args=[session.id]))

        self.assertContains(cash_page, "sale date outside this cash-session business date")
        self.assertContains(cash_page, "Sale date differs from this cash-session date")

    def test_owner_can_view_assigned_cost_without_profit_claims(self) -> None:
        sale = post_sale(
            actor=self.owner_membership,
            sale=self._draft(actor=self.owner_membership),
            payment_method="cash",
            telebirr_reference="",
            idempotency_key=uuid.uuid4(),
        )
        self.client.force_login(self.owner)

        response = self.client.get(reverse("sales:sale-detail", args=[sale.id]))

        self.assertContains(response, "Assigned inventory unit cost")
        self.assertContains(response, "Inventory value reduction")
        self.assertNotContains(response, "Profit")
        self.assertNotContains(response, "Margin")
        self.assertNotContains(response, "Income")

    def test_stock_employee_cannot_access_sales_or_receipts(self) -> None:
        client = Client()
        client.force_login(self.stock_employee)
        sale = self._draft()

        for url in (
            reverse("sales:sale-list"),
            reverse("sales:sale-detail", args=[sale.id]),
            reverse("sales:receipt-lookup"),
        ):
            self.assertEqual(client.get(url).status_code, 403)

    def test_platform_staff_status_alone_grants_no_sales_access(self) -> None:
        staff = User.objects.create_user(
            email="sales-platform-staff@example.com",
            password="strong-test-password",
            full_name="Sales Platform Staff",
            is_staff=True,
        )
        self.client.force_login(staff)

        self.assertEqual(self.client.get(reverse("sales:sale-list")).status_code, 403)

    def test_cashier_cannot_view_or_submit_another_branch(self) -> None:
        other_sale = self._draft(actor=self.owner_membership, branch=self.other_branch)
        self.client.force_login(self.cashier)

        with patch.object(
            BusinessMembership,
            "can_view_sale_cost",
            new_callable=PropertyMock,
            return_value=True,
        ):
            self.assertEqual(
                self.client.get(reverse("sales:sale-detail", args=[other_sale.id])).status_code,
                404,
            )
            response = self.client.post(
                reverse("sales:sale-create"),
                {
                    "branch": str(self.other_branch.id),
                    "sale_date": str(timezone.localdate()),
                    "lines-TOTAL_FORMS": "1",
                    "lines-INITIAL_FORMS": "0",
                    "lines-MIN_NUM_FORMS": "1",
                    "lines-MAX_NUM_FORMS": "1000",
                    "lines-0-variant": str(self.variant.id),
                    "lines-0-quantity": "1",
                },
            )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Select a valid choice")

    def test_sale_form_rejects_cross_business_variant(self) -> None:
        other_business = Business.objects.create(name="Other View", slug="other-sales-view")
        other_product = Product.objects.create(business=other_business, name="Hidden Shoe")
        other_variant = ProductVariant.objects.create(
            business=other_business,
            product=other_product,
            sku="HIDDEN-SHOE",
            selling_price=Decimal("100"),
        )
        self.client.force_login(self.owner)

        response = self.client.post(
            reverse("sales:sale-create"),
            {
                "branch": str(self.branch.id),
                "sale_date": str(timezone.localdate()),
                "lines-TOTAL_FORMS": "1",
                "lines-INITIAL_FORMS": "0",
                "lines-MIN_NUM_FORMS": "1",
                "lines-MAX_NUM_FORMS": "1000",
                "lines-0-variant": str(other_variant.id),
                "lines-0-quantity": "1",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Select a valid choice")
        self.assertNotContains(response, "Hidden Shoe")
        self.assertFalse(Sale.objects.exists())

    def test_sale_form_reports_nonpositive_quantity_without_constraint_name(self) -> None:
        self.client.force_login(self.owner)

        for quantity in ("0", "-1"):
            response = self.client.post(
                reverse("sales:sale-create"),
                {
                    "branch": str(self.branch.id),
                    "sale_date": str(timezone.localdate()),
                    "lines-TOTAL_FORMS": "1",
                    "lines-INITIAL_FORMS": "0",
                    "lines-MIN_NUM_FORMS": "1",
                    "lines-MAX_NUM_FORMS": "1000",
                    "lines-0-variant": str(self.variant.id),
                    "lines-0-quantity": quantity,
                },
            )

            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "Sale quantity must be greater than zero.")
            self.assertNotContains(response, "sales_line_quantity_positive")
        self.assertFalse(Sale.objects.exists())

    def test_manual_qr_and_branch_checkout_preference(self) -> None:
        sale = self._draft()
        url = reverse("sales:sale-post", args=[sale.id])
        settings_url = reverse("sales:telebirr-settings")
        pref = {"action": "preference", "branch": str(self.branch.pk), "method": "static_qr"}
        self.client.force_login(self.cashier)
        self.assertEqual(self.client.post(settings_url, pref).status_code, 403)
        self.client.force_login(self.owner)
        self.assertEqual(
            self.client.post(settings_url, {**pref, "branch": str(uuid.uuid4())}).status_code, 404
        )
        self.assertEqual(self.client.post(settings_url, pref).status_code, 302)
        self.assertContains(self.client.get(settings_url), 'value="static_qr" selected')
        self.client.force_login(self.cashier)
        page = self.client.get(url)
        self.assertContains(page, 'value="static_qr" required checked')
        self.assertContains(page, "Use the printed merchant QR")
        self.assertContains(page, 'name="payment_checked"')
        payload = {
            "payment_method": "static_qr",
            "expected_total": "1800",
            "telebirr_reference": "BANK-00026",
            "idempotency_key": str(uuid.uuid4()),
        }
        self.assertContains(self.client.post(url, payload), "Check receipt of payment")
        self.assertContains(
            self.client.post(url, {**payload, "payment_checked": "on", "telebirr_reference": " "}),
            "Enter the transaction reference",
        )
        sale.refresh_from_db()
        self.assertEqual(sale.status, SaleStatus.DRAFT)
        response = self.client.post(url, {**payload, "payment_checked": "on"}, follow=True)
        self.assertContains(response, "Payment confirmed manually by the cashier.")
        self.assertContains(response, "BANK-00026")
        self.assertContains(response, "Static QR")
        sale.refresh_from_db()
        self.assertEqual(sale.payment.method, "static_qr")
        second = self._draft()
        for method in ("static_qr", "telebirr"):
            response = self.client.post(
                reverse("sales:sale-post", args=[second.id]),
                {
                    **payload,
                    "payment_method": method,
                    "payment_checked": "on",
                    "telebirr_reference": "bank-00026",
                    "idempotency_key": str(uuid.uuid4()),
                },
            )
            self.assertContains(response, "already been used")
        self.assertEqual(InternalReceipt.objects.count(), 1)
        response = self.client.post(
            reverse("sales:sale-post", args=[second.id]),
            {
                "payment_method": "cash",
                "cash_received": "1800",
                "expected_total": "1800",
                "idempotency_key": str(uuid.uuid4()),
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            self.client.get(reverse("sales:sale-post", args=[self._draft().id]))
            .context["form"]
            .initial["payment_method"],
            "static_qr",
        )

    def test_cash_tender_and_stale_checkout(self) -> None:
        sale = self._draft()
        self.client.force_login(self.cashier)
        url = reverse("sales:sale-post", args=[sale.id])
        page = self.client.get(url)
        self.assertContains(page, 'name="cash_received"')
        self.assertContains(page, 'name="expected_total"')
        for amount, expected in [
            ("1799.99", "1800"),
            ("", "1800"),
            ("2000", "1700"),
            ("1800.001", "1800"),
        ]:
            response = self.client.post(
                url,
                {
                    "payment_method": "cash",
                    "cash_received": amount,
                    "expected_total": expected,
                    "idempotency_key": str(uuid.uuid4()),
                },
            )
            self.assertEqual(response.status_code, 200)
            sale.refresh_from_db()
            self.assertEqual(sale.status, SaleStatus.DRAFT)
            self.assertFalse(InternalReceipt.objects.exists())
        response = self.client.post(
            url,
            {
                "payment_method": "cash",
                "cash_received": "2000.50",
                "expected_total": "1800.00",
                "idempotency_key": str(uuid.uuid4()),
            },
            follow=True,
        )
        self.assertContains(response, "ETB 200.50")
        sale.refresh_from_db()
        self.assertEqual(sale.payment.amount, Decimal("1800.00"))
        self.assertEqual(sale.receipt.total_amount, Decimal("1800.00"))

    def test_telebirr_error_is_accessibly_associated_with_field(self) -> None:
        sale = self._draft()
        self.client.force_login(self.cashier)

        response = self.client.post(
            reverse("sales:sale-post", args=[sale.id]),
            {
                "payment_method": "telebirr",
                "telebirr_reference": "",
                "idempotency_key": str(uuid.uuid4()),
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'aria-invalid="true"')
        self.assertContains(response, 'aria-describedby="id_telebirr_reference_errors"')
        self.assertContains(response, 'id="id_telebirr_reference_errors"')

    def test_receipt_lookup_is_tenant_and_branch_scoped(self) -> None:
        sale = post_sale(
            actor=self.cashier_membership,
            sale=self._draft(),
            payment_method="cash",
            telebirr_reference="",
            idempotency_key=uuid.uuid4(),
        )
        self.client.force_login(self.cashier)

        response = self.client.get(
            reverse("sales:receipt-lookup"),
            {"receipt_number": sale.receipt.internal_number.lower()},
        )

        self.assertRedirects(
            response,
            reverse("sales:receipt-detail", args=[sale.receipt.id]),
        )
        missing = self.client.get(
            reverse("sales:receipt-lookup"),
            {"receipt_number": "RCP-OTHER-BUSINESS"},
        )
        self.assertContains(missing, "No matching internal receipt was found.")

    def test_filters_and_pagination_preserve_each_other(self) -> None:
        for _ in range(51):
            self._draft()
        self.client.force_login(self.owner)

        first_page = self.client.get(
            reverse("sales:sale-list"),
            {
                "branch": str(self.branch.id),
                "status": SaleStatus.DRAFT,
                "payment_method": "",
                "date_from": "",
                "date_to": "",
            },
        )
        second_page = self.client.get(
            reverse("sales:sale-list"),
            {
                "branch": str(self.branch.id),
                "status": SaleStatus.DRAFT,
                "page": "2",
            },
        )

        self.assertEqual(len(first_page.context["sales"]), 50)
        self.assertContains(first_page, "page=2")
        self.assertContains(first_page, f"branch={self.branch.id}")
        self.assertContains(first_page, "status=draft")
        self.assertEqual(len(second_page.context["sales"]), 1)

    def test_search_matches_sale_receipt_and_telebirr_reference(self) -> None:
        sale = post_sale(
            actor=self.cashier_membership,
            sale=self._draft(),
            payment_method="telebirr",
            telebirr_reference="SEARCH-TX-900",
            idempotency_key=uuid.uuid4(),
        )
        self.client.force_login(self.owner)

        for search in (
            sale.internal_number[-8:],
            sale.receipt.internal_number[-8:],
            "tx-900",
        ):
            response = self.client.get(reverse("sales:sale-list"), {"search": search})
            self.assertContains(response, sale.internal_number)

    def test_cancelled_draft_is_visible_but_cannot_be_edited_or_posted(self) -> None:
        sale = self._draft()
        self.client.force_login(self.cashier)

        response = self.client.post(
            reverse("sales:sale-cancel", args=[sale.id]),
            {"reason": "Customer left before payment."},
        )

        self.assertRedirects(response, reverse("sales:sale-detail", args=[sale.id]))
        sale.refresh_from_db()
        self.assertEqual(sale.status, SaleStatus.CANCELLED)
        self.assertEqual(
            self.client.get(reverse("sales:sale-edit", args=[sale.id])).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(reverse("sales:sale-post", args=[sale.id])).status_code,
            404,
        )

    def test_one_checkout_for_three_products(self) -> None:
        from apps.inventory.models import InventoryBalance
        from apps.sales.models import SalePayment

        variants = [self.variant]
        for i in (1, 2):
            v = ProductVariant.objects.create(
                business=self.business,
                product=Product.objects.create(business=self.business, name=f"Extra {i}"),
                sku=f"EX-{i}",
                selling_price=Decimal(100 * i),
                stock_unit=StockUnit.PAIR,
            )
            post_opening_balance(
                actor=self.owner_membership,
                branch=self.branch,
                variant=v,
                quantity=Decimal("100"),
                unit_cost=Decimal("50"),
                idempotency_key=uuid.uuid4(),
            )
            variants.append(v)
        self.client.force_login(self.cashier)
        for count, method in enumerate(
            ("cash", "static_qr", "cbe", "awash", "cbebirr", "other_bank", "telebirr"), 1
        ):
            sale = save_sale_draft(
                actor=self.cashier_membership,
                branch=self.branch,
                sale_date=timezone.localdate(),
                quantities=[SaleQuantity(v.id, Decimal(1)) for v in variants],
            )
            url = reverse("sales:sale-post", args=[sale.id])
            page = self.client.get(url)
            self.assertNotContains(page, 'data-mode="scan"')
            for label in (
                "Cash",
                "Manual Payment",
                "Extra 1",
                "Extra 2",
                "2,100.00",
            ):
                self.assertContains(page, label)
            payload = {
                "payment_method": method,
                "expected_total": "2100",
                "idempotency_key": str(uuid.uuid4()),
            }
            if method == "cash":
                payload["cash_received"] = "2200"
            else:
                payload["telebirr_reference"] = f"REF-{count}"
                if method != "cash":
                    self.assertContains(self.client.post(url, payload), "Check receipt of payment")
                payload["payment_checked"] = "on"
            self.assertEqual(self.client.post(url, payload).status_code, 302)
            sale.refresh_from_db()
            self.assertRedirects(
                self.client.post(url, payload),
                reverse("sales:receipt-detail", args=[sale.receipt.id]),
            )
            self.assertEqual(sale.payment.method, method)
            self.assertEqual(sale.payment.amount, Decimal("2100"))
            self.assertEqual(sale.receipt.total_amount, Decimal("2100"))
            self.assertEqual(sale.lines.count(), 3)
            self.assertEqual(InternalReceipt.objects.count(), count)
            self.assertEqual(SalePayment.objects.count(), count)
            self.assertEqual(
                InventoryBalance.objects.filter(
                    branch=self.branch, variant__in=variants, quantity_on_hand=100 - count
                ).count(),
                3,
            )

    def test_split_manual_and_reconcile(self) -> None:
        from apps.cash.models import CashMovement

        sale = self._draft()
        self.client.force_login(self.cashier)
        url = reverse("sales:sale-post", args=[sale.id])
        data = {
            "payment_method": "telebirr",
            "telebirr_reference": "SPLIT-TEST",
            "expected_total": "1800",
            "split_cash": "500",
            "idempotency_key": str(uuid.uuid4()),
        }
        self.assertContains(self.client.post(url, data), "Check receipt of payment")
        data["payment_checked"] = "on"
        self.assertContains(
            self.client.post(url, {**data, "split_cash": "1800"}), "Cash portion must"
        )
        response = self.client.post(url, data, follow=True)
        self.assertContains(response, "1300.00")
        sale.refresh_from_db()
        self.assertEqual(
            CashMovement.objects.get(source_id=sale.payment.pk).amount_delta, Decimal("500")
        )
        self.assertEqual(sale.payment.electronic_amount, Decimal("1300"))
        self.assertEqual(self.client.get(reverse("sales:reconcile")).status_code, 403)
        self.client.force_login(self.owner)
        report = self.client.get(reverse("sales:reconcile"))
        self.assertContains(report, "SPLIT-TEST")
        self.assertEqual(report.context["incoming"], Decimal("1300"))

    def test_shortage_before_payment(self) -> None:
        self.client.force_login(self.cashier)
        sale = save_sale_draft(
            actor=self.cashier_membership,
            branch=self.branch,
            sale_date=timezone.localdate(),
            quantities=[SaleQuantity(self.variant.id, Decimal("101"))],
        )
        response = self.client.get(reverse("sales:sale-post", args=[sale.pk]), follow=True)
        self.assertContains(response, "RUN-BLK-42 — available 100, requested 101")
        self.assertNotContains(response, "pay-form")
