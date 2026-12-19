import uuid
from collections.abc import Mapping
from decimal import Decimal
from typing import cast

from django import forms
from django.db.models import QuerySet
from django.forms import BaseInlineFormSet, inlineformset_factory
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.businesses.models import Branch, Business, BusinessMembership
from apps.catalog.models import ProductVariant
from apps.sales.models import (
    MANUAL_METHODS,
    Sale,
    SaleLine,
    SalePaymentMethod,
    SaleReturn,
    SaleReturnLine,
    SaleReturnStatus,
    SaleStatus,
    calculate_sale_line_total,
)
from apps.sales.services import sale_line_return_progress


def sale_branch_queryset(membership: BusinessMembership) -> QuerySet[Branch]:
    branches = Branch.objects.filter(business=membership.business, is_active=True)
    if membership.can_sell_across_branches:
        return branches
    if membership.assigned_branch_id:
        return branches.filter(pk=membership.assigned_branch_id)
    active_branch_ids = list(branches.values_list("id", flat=True)[:2])
    if len(active_branch_ids) == 1:
        return branches.filter(pk=active_branch_ids[0])
    return branches.none()


class SaleForm(forms.ModelForm):
    class Meta:
        model = Sale
        fields = ("branch", "sale_date")
        widgets = {"sale_date": forms.DateInput(attrs={"type": "date"})}

    def scope_to_membership(self, membership: BusinessMembership) -> None:
        branch_field = cast(forms.ModelChoiceField, self.fields["branch"])
        branch_field.queryset = sale_branch_queryset(membership)
        branch_field.empty_label = _("Choose a branch")
        if not self.is_bound:
            self.initial.setdefault("sale_date", timezone.localdate())
            if not self.initial.get("branch") and branch_field.queryset.count() == 1:
                self.initial["branch"] = branch_field.queryset.first()


class SaleLineForm(forms.ModelForm):
    quantity = forms.DecimalField(
        min_value=Decimal("0.001"),
        max_digits=18,
        decimal_places=3,
        label=_("Quantity"),
        error_messages={"min_value": _("Sale quantity must be greater than zero.")},
    )

    class Meta:
        model = SaleLine
        fields = ("variant", "quantity")

    def _post_clean(self) -> None:
        variant = self.cleaned_data.get("variant")
        quantity = self.cleaned_data.get("quantity")
        if isinstance(variant, ProductVariant) and isinstance(quantity, Decimal):
            self.instance.product_name_snapshot = variant.product.name
            self.instance.sku_snapshot = variant.sku
            self.instance.unit_snapshot = variant.stock_unit
            self.instance.selling_unit_price = variant.selling_price
            self.instance.line_total = calculate_sale_line_total(
                quantity,
                variant.selling_price,
            )
        super()._post_clean()  # type: ignore[misc]

    def scope_to_business(self, business: Business) -> None:
        variant_field = cast(forms.ModelChoiceField, self.fields["variant"])
        variant_field.queryset = ProductVariant.objects.filter(
            business=business,
            is_active=True,
            product__is_active=True,
        ).select_related("product")


class BaseSaleLineFormSet(BaseInlineFormSet):
    business: Business

    def scope_to_business(self, business: Business) -> None:
        self.business = business
        for form in self.forms:
            if not isinstance(form, SaleLineForm):
                raise TypeError("Sale line formset must use SaleLineForm.")
            form.instance.business = business
            form.scope_to_business(business)

    def clean(self) -> None:
        super().clean()
        if any(self.errors):
            return
        seen_variants: set[object] = set()
        for form in self.forms:
            if not form.cleaned_data or form.cleaned_data.get("DELETE"):
                continue
            variant = form.cleaned_data.get("variant")
            if variant is None:
                continue
            if variant.pk in seen_variants:
                raise forms.ValidationError(_("A sale cannot repeat the same product variant."))
            seen_variants.add(variant.pk)


SaleLineFormSet = inlineformset_factory(
    Sale,
    SaleLine,
    form=SaleLineForm,
    formset=BaseSaleLineFormSet,
    fields=("variant", "quantity"),
    extra=2,
    can_delete=True,
    min_num=1,
    validate_min=True,
)


class SalePostForm(forms.Form):
    split_cash = forms.DecimalField(
        required=False,
        max_digits=18,
        decimal_places=2,
        min_value=Decimal("0"),
        label=_("Cash portion"),
        widget=forms.NumberInput(attrs={"inputmode": "decimal", "placeholder": "0.00"}),
    )
    payment_checked = forms.BooleanField(required=False)
    expected_total = forms.DecimalField(
        required=False, max_digits=18, decimal_places=2, widget=forms.HiddenInput
    )
    cash_received = forms.DecimalField(
        label=_("Cash received"),
        required=False,
        max_digits=18,
        decimal_places=2,
        min_value=Decimal("0"),
        widget=forms.TextInput(
            attrs={
                "inputmode": "decimal",
                "autocomplete": "off",
                "placeholder": "0.00",
                "maxlength": "19",
            }
        ),
    )
    payment_method = forms.ChoiceField(
        choices=MANUAL_METHODS,
        label=_("Payment method"),
    )
    telebirr_reference = forms.CharField(
        required=False,
        max_length=120,
        label=_("Telebirr transaction reference"),
        help_text=_("Required for non-cash payments."),
    )
    idempotency_key = forms.UUIDField(widget=forms.HiddenInput)

    def __init__(
        self, data: Mapping[str, object] | None = None, *, total: Decimal | None = None
    ) -> None:
        super().__init__(data=data)
        self.total = total
        if not self.is_bound:
            self.initial["expected_total"] = total
            self.initial["idempotency_key"] = uuid.uuid4()

    def clean(self) -> dict[str, object]:
        cleaned_data = super().clean() or {}
        method = cleaned_data.get("payment_method")
        received = cleaned_data.get("cash_received")
        if self.total is not None:
            if "expected_total" in self.data and cleaned_data.get("expected_total") != self.total:
                self.add_error(
                    None, _("The total changed. Return to the draft and review the sale.")
                )
            if method == SalePaymentMethod.CASH:
                if received is not None and received < self.total:
                    self.add_error("cash_received", _("Collect the full amount before confirming."))
                elif (
                    "expected_total" in self.data
                    and received is None
                    and not self.has_error("cash_received")
                ):
                    self.add_error(
                        "cash_received", _("Enter the cash received or choose Exact amount.")
                    )
        reference = str(cleaned_data.get("telebirr_reference") or "").strip()
        split = cleaned_data.get("split_cash")
        if split and (method == "cash" or self.total is None or split >= self.total):
            self.add_error("split_cash", _("Cash portion must be less than the total."))
        if method in dict(MANUAL_METHODS) and method != "cash":
            if not reference and method != "telebirr":
                self.add_error("telebirr_reference", _("Enter the transaction reference."))
            if not cleaned_data.get("payment_checked"):
                self.add_error(
                    "payment_checked", _("Check receipt of payment in the merchant account.")
                )
        if method == SalePaymentMethod.TELEBIRR and not reference:
            self.add_error(
                "telebirr_reference",
                _("Enter the Telebirr transaction reference."),
            )
        if method == SalePaymentMethod.CASH and reference:
            self.add_error(
                "telebirr_reference",
                _("Cash payments cannot include a Telebirr reference."),
            )
        cleaned_data["telebirr_reference"] = reference
        return cleaned_data


class BranchTelebirrProfileForm(forms.Form):
    branch = forms.ModelChoiceField(
        queryset=Branch.objects.none(),
        label=_("Branch"),
    )
    merchant_display_name = forms.CharField(
        max_length=160,
        label=_("Merchant display name"),
    )
    merchant_identifier = forms.CharField(
        max_length=120,
        label=_("Merchant identifier"),
        help_text=_("Use the bounded identifier printed with the merchant QR."),
    )
    qr_image = forms.ImageField(
        label=_("Static merchant QR image"),
        help_text=_("JPEG, PNG, or WebP. It is stored losslessly as a sanitized PNG."),
    )

    def scope_to_business(self, business: Business) -> None:
        branch_field = cast(forms.ModelChoiceField, self.fields["branch"])
        branch_field.queryset = Branch.objects.filter(business=business, is_active=True)


class SaleCancelForm(forms.Form):
    reason = forms.CharField(
        label=_("Cancellation reason"),
        widget=forms.Textarea(attrs={"rows": 3}),
    )


class SaleFilterForm(forms.Form):
    search = forms.CharField(
        required=False,
        max_length=120,
        label=_("Sale, receipt, or transaction reference"),
    )
    branch = forms.ModelChoiceField(
        queryset=Branch.objects.none(),
        required=False,
        label=_("Branch"),
    )
    status = forms.ChoiceField(
        choices=(("", _("All statuses")), *SaleStatus.choices),
        required=False,
        label=_("Status"),
    )
    payment_method = forms.ChoiceField(
        choices=(("", _("All payment methods")), *MANUAL_METHODS),
        required=False,
        label=_("Payment method"),
    )
    date_from = forms.DateField(
        required=False,
        label=_("Sale date from"),
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    date_to = forms.DateField(
        required=False,
        label=_("Sale date to"),
        widget=forms.DateInput(attrs={"type": "date"}),
    )

    def scope_to_membership(self, membership: BusinessMembership) -> None:
        branch_field = cast(forms.ModelChoiceField, self.fields["branch"])
        branch_field.queryset = sale_branch_queryset(membership)

    def clean(self) -> dict[str, object]:
        cleaned_data = super().clean() or {}
        date_from = cleaned_data.get("date_from")
        date_to = cleaned_data.get("date_to")
        if date_from and date_to and date_from > date_to:
            raise forms.ValidationError(_("The start date cannot be after the end date."))
        return cleaned_data


class ReceiptLookupForm(forms.Form):
    receipt_number = forms.CharField(
        max_length=40,
        label=_("Internal receipt number"),
    )


class ReturnSaleLineChoiceField(forms.ModelChoiceField):
    returnable_by_line: dict[object, Decimal]

    def label_from_instance(self, obj: SaleLine) -> str:
        returnable = self.returnable_by_line.get(obj.id, Decimal("0.000"))
        return _("%(sku)s — sold %(sold)s, returnable %(returnable)s") % {
            "sku": obj.sku_snapshot,
            "sold": obj.quantity,
            "returnable": returnable,
        }


class SaleReturnForm(forms.ModelForm):
    class Meta:
        model = SaleReturn
        fields = ("return_date", "reason")
        widgets = {
            "return_date": forms.DateInput(attrs={"type": "date"}),
            "reason": forms.Textarea(attrs={"rows": 3}),
        }


class SaleReturnLineForm(forms.ModelForm):
    sale_line = ReturnSaleLineChoiceField(
        queryset=SaleLine.objects.none(),
        label=_("Original sale line"),
    )
    returned_quantity = forms.DecimalField(
        min_value=Decimal("0.001"),
        max_digits=18,
        decimal_places=3,
        label=_("Return quantity"),
        error_messages={"min_value": _("Return quantity must be greater than zero.")},
    )

    class Meta:
        model = SaleReturnLine
        fields = ("sale_line", "returned_quantity")

    def _post_clean(self) -> None:
        sale_line = self.cleaned_data.get("sale_line")
        quantity = self.cleaned_data.get("returned_quantity")
        if isinstance(sale_line, SaleLine):
            self.instance.business = sale_line.business
            self.instance.variant = sale_line.variant
            self.instance.product_name_snapshot = sale_line.product_name_snapshot
            self.instance.sku_snapshot = sale_line.sku_snapshot
            self.instance.unit_snapshot = sale_line.unit_snapshot
            self.instance.original_selling_unit_price = sale_line.selling_unit_price
            self.instance.original_assigned_inventory_unit_cost = (
                sale_line.assigned_inventory_unit_cost
            )
            if isinstance(quantity, Decimal):
                self.instance.refund_line_total = calculate_sale_line_total(
                    quantity,
                    sale_line.selling_unit_price,
                )
        super()._post_clean()  # type: ignore[misc]

    def scope_to_sale(self, sale: Sale) -> None:
        progress = sale_line_return_progress(sale)
        sale_line_field = cast(ReturnSaleLineChoiceField, self.fields["sale_line"])
        sale_line_field.queryset = SaleLine.objects.filter(
            business=sale.business,
            sale=sale,
        ).select_related("variant")
        sale_line_field.returnable_by_line = {
            item.line.id: item.remaining_quantity for item in progress
        }


class BaseSaleReturnLineFormSet(BaseInlineFormSet):
    def scope_to_sale(self, sale: Sale) -> None:
        for form in self.forms:
            if not isinstance(form, SaleReturnLineForm):
                raise TypeError("Sale return line formset must use SaleReturnLineForm.")
            form.scope_to_sale(sale)

    def clean(self) -> None:
        super().clean()
        if any(self.errors):
            return
        seen_lines: set[object] = set()
        for form in self.forms:
            if not form.cleaned_data or form.cleaned_data.get("DELETE"):
                continue
            sale_line = form.cleaned_data.get("sale_line")
            if sale_line is None:
                continue
            if sale_line.pk in seen_lines:
                raise forms.ValidationError(_("A sale return cannot repeat the same sale line."))
            seen_lines.add(sale_line.pk)


SaleReturnLineFormSet = inlineformset_factory(
    SaleReturn,
    SaleReturnLine,
    form=SaleReturnLineForm,
    formset=BaseSaleReturnLineFormSet,
    fields=("sale_line", "returned_quantity"),
    extra=2,
    can_delete=True,
    min_num=1,
    validate_min=True,
)


class SaleReturnPostForm(forms.Form):
    refund_method = forms.ChoiceField(
        choices=MANUAL_METHODS,
        label=_("Refund evidence method"),
    )
    telebirr_reference = forms.CharField(
        required=False,
        max_length=120,
        label=_("Transaction reference"),
        help_text=_("Required for non-cash payments."),
    )
    idempotency_key = forms.UUIDField(widget=forms.HiddenInput)

    def __init__(self, data: Mapping[str, object] | None = None) -> None:
        super().__init__(data=data)
        if not self.is_bound:
            self.initial["idempotency_key"] = uuid.uuid4()

    def clean(self) -> dict[str, object]:
        cleaned_data = super().clean() or {}
        method = cleaned_data.get("refund_method")
        reference = str(cleaned_data.get("telebirr_reference") or "").strip()
        if method in dict(MANUAL_METHODS) and method != "cash" and not reference:
            self.add_error(
                "telebirr_reference",
                _("Enter the transaction reference."),
            )
        if method == SalePaymentMethod.CASH and reference:
            self.add_error(
                "telebirr_reference",
                _("Cash refunds cannot include a Telebirr reference."),
            )
        cleaned_data["telebirr_reference"] = reference
        return cleaned_data


class SaleReturnCancelForm(forms.Form):
    confirm = forms.BooleanField(label=_("Cancel this sale return draft"))


class SaleReturnReversalForm(forms.Form):
    recovered = forms.BooleanField(
        required=False, label=_("I received the entire cash refund back into the open drawer.")
    )
    reason = forms.CharField(
        label=_("Reversal reason"),
        widget=forms.Textarea(attrs={"rows": 3}),
    )
    idempotency_key = forms.UUIDField(widget=forms.HiddenInput)

    def __init__(self, data: Mapping[str, object] | None = None) -> None:
        super().__init__(data=data)
        if not self.is_bound:
            self.initial["idempotency_key"] = uuid.uuid4()


class SaleReturnFilterForm(forms.Form):
    search = forms.CharField(
        required=False,
        max_length=120,
        label=_("Return, sale, receipt, or Telebirr refund reference"),
    )
    status = forms.ChoiceField(
        choices=(("", _("All statuses")), *SaleReturnStatus.choices),
        required=False,
        label=_("Status"),
    )
