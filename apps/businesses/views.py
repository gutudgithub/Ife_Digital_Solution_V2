from decimal import Decimal
from typing import cast

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import DecimalField, F, OuterRef, Q, Subquery, Value
from django.db.models.functions import Coalesce
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render

from apps.businesses.models import BusinessMembership
from apps.businesses.types import TenantRequest
from apps.catalog.models import Product, ProductVariant
from apps.inventory.models import InventoryBalance


def stock_alerts(membership: BusinessMembership) -> dict[str, object]:
    business = membership.business
    branches = business.branches.filter(is_active=True)
    if not membership.can_manage_inventory:
        if membership.assigned_branch_id:
            branches = branches.filter(pk=membership.assigned_branch_id)
        elif branches.count() != 1:
            return {}
    alerts: list[dict[str, object]] = []
    for branch in branches:
        balances = InventoryBalance.objects.filter(
            business=business, branch=branch, variant=OuterRef("pk")
        )
        items = (
            ProductVariant.objects.filter(
                business=business,
                product__business=business,
                is_active=True,
                product__is_active=True,
            )
            .annotate(
                on_hand=Coalesce(
                    Subquery(balances.values("quantity_on_hand")[:1]),
                    Value(Decimal("0")),
                    output_field=DecimalField(max_digits=18, decimal_places=3),
                )
            )
            .filter(Q(on_hand__lte=0) | Q(on_hand__lte=F("low_stock_threshold")))
            .order_by("on_hand", "sku")
            .values("id", "product__name", "sku", "size", "color", "on_hand", "low_stock_threshold")
        )
        alerts.extend({"branch": branch.name, **item} for item in items)
    return {"stock_alerts": alerts}


@login_required
def dashboard(request: HttpRequest) -> HttpResponse:
    tenant_request = cast(TenantRequest, request)
    if tenant_request.active_business is None or tenant_request.active_membership is None:
        raise PermissionDenied("No active business membership is available.")

    business = tenant_request.active_business
    context = {
        **stock_alerts(tenant_request.active_membership),
        "product_count": Product.objects.filter(business=business, is_active=True).count(),
        "variant_count": ProductVariant.objects.filter(
            business=business,
            is_active=True,
            product__is_active=True,
        ).count(),
    }
    return render(request, "businesses/dashboard.html", context)
