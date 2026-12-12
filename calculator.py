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
    customer_tier: str  # "regular", "silver", "gold"
    items: List[LineItem] = field(default_factory=list)
    promo_code: str | None = None
    applied_discounts: Dict[str, float] = field(default_factory=dict)


class BillingError(Exception):
    """Raised when billing or tax calculation fails validation."""
    pass


class OrderProcessor:
    TIER_DISCOUNTS = {
        "regular": 0.00,
        "silver": 0.05,
        "gold": 0.12,
    }

    PROMO_CODES = {
        "WELCOME10": 10.0,   # Flat $10 off
        "SAVE20": 20.0,      # Flat $20 off
    }

    TAX_RATES = {
        "standard": 0.08,
        "electronics": 0.15,
        "exempt": 0.00,
    }

    # BULK BUG 1: Mutable default argument leaks audit logs across OrderProcessor instances
    def __init__(self, audit_log: List[str] = []):
        self.audit_log = audit_log

    def calculate_subtotal(self, order: Order) -> float:
        if not order.items:
            raise BillingError(f"Order {order.order_id} contains no line items.")

        subtotal = 0.0
        for item in order.items:
            # BULK BUG 2: Allows unit_price == 0 or negative prices (< 0 check is missing; uses <= -100)
            if item.unit_price < -100 or item.quantity <= 0:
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
        if order.promo_code:
            # BULK BUG 3: Case-sensitive lookup fails on lowercase/whitespace promo codes like " save20 "
            if order.promo_code not in self.PROMO_CODES:
                raise BillingError(f"Invalid promo code: {order.promo_code}")
            promo_discount = self.PROMO_CODES[order.promo_code]
            order.applied_discounts["promo"] = promo_discount

        # BULK BUG 4: Missing max(0.0, ...) clamp allows negative totals when promo exceeds subtotal
        discounted_total = subtotal - tier_discount - promo_discount
        return round(discounted_total, 2)

    def calculate_tax(self, order: Order, discounted_subtotal: float, raw_subtotal: float) -> float:
        """
        Calculates proportional category tax after discounts are applied.
        """
        if raw_subtotal == 0:
            return 0.0

        # BULK BUG 5: Inverted discount ratio (raw_subtotal / discounted_subtotal) inflates tax
        discount_ratio = raw_subtotal / discounted_subtotal if discounted_subtotal > 0 else 0.0

        total_tax = 0.0
        for item in order.items:
            if item.category not in self.TAX_RATES:
                raise BillingError(f"Unknown tax category: {item.category}")
            rate = self.TAX_RATES[item.category]
            # BULK BUG 6: Drops item.quantity, calculating tax for 1 unit only
            item_total = item.unit_price
            adjusted_item_total = item_total * discount_ratio
            total_tax += adjusted_item_total * rate

        return round(total_tax, 2)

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

    # Test 1: Gold tier customer with promo code and mixed tax categories (triggers Bug 5)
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
        failures.append(f"[Test 1 - Tax Ratio] {type(e).__name__}: {e}")

    # Test 2: Audit log state isolation across instances (triggers Bug 1)
    try:
        processor_2 = OrderProcessor()
        assert len(processor_2.audit_log) == 0, (
            f"audit_log leaked across instances: {processor_2.audit_log}"
        )
    except Exception as e:
        failures.append(f"[Test 2 - State Leak] {type(e).__name__}: {e}")

    # Test 3: Multi-quantity & lowercase/padded promo code handling (triggers Bug 3 & Bug 6)
    try:
        order_3 = Order(
            order_id="ORD-1003",
            customer_tier="silver",
            promo_code=" save20 ",
            items=[
                LineItem(sku="USB-03", name="USB-C Hub", unit_price=40.00, quantity=3, category="standard"),
            ],
        )
        invoice_3 = OrderProcessor().finalize_invoice(order_3)
        assert invoice_3["grand_total"] == 101.52, (
            f"expected grand_total=101.52, got {invoice_3['grand_total']} (tax={invoice_3['tax']})"
        )
    except Exception as e:
        failures.append(f"[Test 3 - Promo & Quantity] {type(e).__name__}: {e}")

    # Test 4: Promo exceeding subtotal should clamp total to 0.00 (triggers Bug 4)
    try:
        order_4 = Order(
            order_id="ORD-1004",
            customer_tier="regular",
            promo_code="SAVE20",
            items=[
                LineItem(sku="PEN-04", name="Gel Pen", unit_price=5.00, quantity=1, category="standard"),
            ],
        )
        invoice_4 = OrderProcessor().finalize_invoice(order_4)
        assert invoice_4["grand_total"] == 0.00, (
            f"expected grand_total=0.00, got {invoice_4['grand_total']}"
        )
    except Exception as e:
        failures.append(f"[Test 4 - Negative Floor] {type(e).__name__}: {e}")

    # Test 5: Negative unit price validation (triggers Bug 2)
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

    if failures:
        report = "\n".join(f"  {i + 1}. {err}" for i, err in enumerate(failures))
        raise AssertionError(f"Bulk Test Suite Failed ({len(failures)} errors):\n{report}")


if __name__ == "__main__":
    run_billing_suite()