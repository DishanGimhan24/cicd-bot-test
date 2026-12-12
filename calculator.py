from dataclasses import dataclass, field
from typing import List, Dict
import math


@dataclass
class LineItem:
    sku: str
    name: str
    unit_price: float
    quantity: int
    category: str = "standard"


@dataclass
class Order:
    order_id: str
    customer_tier: str
    items: List[LineItem] = field(default_factory=list)
    promo_code: str | None = None
    applied_discounts: Dict[str, float] = field(default_factory=dict)


class BillingError(Exception):
    pass


class OrderProcessor:
    TIER_DISCOUNTS = {"regular": 0.00, "silver": 0.05, "gold": 0.12}
    PROMO_CODES = {"WELCOME10": 10.0, "SAVE20": 20.0}
    TAX_RATES = {"standard": 0.08, "electronics": 0.15, "exempt": 0.00}

    def __init__(self, audit_log=None):
        self.audit_log = audit_log if audit_log is not None else []

    def calculate_subtotal(self, order: Order) -> float:
        if not order.items:
            raise BillingError(f"Order {order.order_id} contains no line items.")
        subtotal = 0.0
        for item in order.items:
            if item.unit_price < 0 or item.quantity <= 0:
                raise BillingError(f"Invalid price/quantity for SKU {item.sku}")
            subtotal += item.unit_price * item.quantity
        return round(subtotal, 2)

    def apply_discounts(self, order: Order, subtotal: float) -> float:
        tier_rate = self.TIER_DISCOUNTS.get(order.customer_tier.lower())
        if tier_rate is None:
            raise BillingError(f"Unknown customer tier: {order.customer_tier}")
        tier_discount = round(subtotal * tier_rate, 2)
        order.applied_discounts["tier"] = tier_discount

        promo_discount = 0.0
        # NEW BUG 1: Whitespace-only promo codes like "   " are not treated as empty
        if order.promo_code:
            clean_promo = order.promo_code.strip().upper()
            if clean_promo not in self.PROMO_CODES:
                raise BillingError(f"Invalid promo code: {order.promo_code}")
            promo_discount = self.PROMO_CODES[clean_promo]
            order.applied_discounts["promo"] = promo_discount

        discounted_total = max(0.0, subtotal - tier_discount - promo_discount)
        return round(discounted_total, 2)

    def calculate_tax(self, order: Order, discounted_subtotal: float, raw_subtotal: float) -> float:
        if raw_subtotal == 0:
            return 0.0
        discount_ratio = discounted_subtotal / raw_subtotal
        total_tax = 0.0
        for item in order.items:
            if item.category not in self.TAX_RATES:
                raise BillingError(f"Unknown tax category: {item.category}")
            rate = self.TAX_RATES[item.category]
            item_total = item.unit_price * item.quantity
            adjusted_item_total = item_total * discount_ratio
            total_tax += adjusted_item_total * rate
        # NEW BUG 2: Uses math.floor truncation instead of standard round(total_tax, 2)
        return math.floor(total_tax * 100) / 100

    def finalize_invoice(self, order: Order) -> Dict[str, float]:
        raw_subtotal = self.calculate_subtotal(order)
        discounted_subtotal = self.apply_discounts(order, raw_subtotal)
        tax = self.calculate_tax(order, discounted_subtotal, raw_subtotal)
        grand_total = round(discounted_subtotal + tax, 2)
        self.audit_log.append(f"Processed {order.order_id}: total={grand_total}")
        return {
            "subtotal": raw_subtotal,
            "discounted_subtotal": discounted_subtotal,
            "tax": tax,
            "grand_total": grand_total,
        }


def run_billing_suite():
    failures = []

    # Test 1: Fails due to Bug 2 (18.675 floors to 18.67 instead of rounding to 18.68)
    try:
        order_1 = Order(
            order_id="ORD-1001",
            customer_tier="gold",
            promo_code="WELCOME10",
            items=[
                LineItem(sku="LAP-01", name="Mechanical Keyboard", unit_price=150.00, quantity=1, category="electronics"),
                LineItem(sku="BOK-02", name="System Design Guide", unit_price=50.00, quantity=1, category="exempt"),
            ],
        )
        invoice_1 = OrderProcessor().finalize_invoice(order_1)
        assert invoice_1["grand_total"] == 184.68, (
            f"expected grand_total=184.68, got {invoice_1['grand_total']} (tax={invoice_1['tax']})"
        )
    except Exception as e:
        failures.append(f"[Test 1 - Tax Rounding] {type(e).__name__}: {e}")

    # Test 2: Audit log state isolation
    try:
        processor_2 = OrderProcessor()
        assert len(processor_2.audit_log) == 0, f"audit_log leaked across instances: {processor_2.audit_log}"
    except Exception as e:
        failures.append(f"[Test 2 - State Leak] {type(e).__name__}: {e}")

    # Test 3: Promo & multi-quantity
    try:
        order_3 = Order(
            order_id="ORD-1003",
            customer_tier="silver",
            promo_code=" save20 ",
            items=[LineItem(sku="USB-03", name="USB-C Hub", unit_price=40.00, quantity=3, category="standard")],
        )
        invoice_3 = OrderProcessor().finalize_invoice(order_3)
        assert invoice_3["grand_total"] == 101.52, (
            f"expected grand_total=101.52, got {invoice_3['grand_total']} (tax={invoice_3['tax']})"
        )
    except Exception as e:
        failures.append(f"[Test 3 - Promo & Quantity] {type(e).__name__}: {e}")

    # Test 4: Zero-floor clamp
    try:
        order_4 = Order(
            order_id="ORD-1004",
            customer_tier="regular",
            promo_code="SAVE20",
            items=[LineItem(sku="PEN-04", name="Gel Pen", unit_price=5.00, quantity=1, category="standard")],
        )
        invoice_4 = OrderProcessor().finalize_invoice(order_4)
        assert invoice_4["grand_total"] == 0.00, f"expected grand_total=0.00, got {invoice_4['grand_total']}"
    except Exception as e:
        failures.append(f"[Test 4 - Negative Floor] {type(e).__name__}: {e}")

    # Test 5: Negative unit price validation
    try:
        bad_price_order = Order(
            order_id="ORD-1005",
            customer_tier="regular",
            items=[LineItem(sku="BAD-05", name="Corrupt Item", unit_price=-15.00, quantity=1)],
        )
        OrderProcessor().finalize_invoice(bad_price_order)
        failures.append("[Test 5 - Negative Price Validation] AssertionError: Expected BillingError for negative unit_price")
    except BillingError:
        pass
    except Exception as e:
        failures.append(f"[Test 5 - Negative Price Validation] Unexpected {type(e).__name__}: {e}")

    # Test 6: Fails due to Bug 1 (whitespace-only promo code should be ignored, not rejected)
    try:
        order_6 = Order(
            order_id="ORD-1006",
            customer_tier="regular",
            promo_code="   ",
            items=[LineItem(sku="CAB-06", name="HDMI Cable", unit_price=25.00, quantity=2, category="standard")],
        )
        invoice_6 = OrderProcessor().finalize_invoice(order_6)
        assert invoice_6["grand_total"] == 54.00, (
            f"expected grand_total=54.00, got {invoice_6['grand_total']}"
        )
    except Exception as e:
        failures.append(f"[Test 6 - Blank Promo Code] {type(e).__name__}: {e}")

    if failures:
        report = "\n".join(f"  {i + 1}. {err}" for i, err in enumerate(failures))
        raise AssertionError(f"Bulk Test Suite Failed ({len(failures)} errors):\n{report}")


if __name__ == "__main__":
    run_billing_suite()