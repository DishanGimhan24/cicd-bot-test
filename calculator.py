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

    def __init__(self, audit_log: List[str] = None):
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
        if order.promo_code:
            # NEW BUG 1: Case-sensitive lookup fails on lowercase/mixed-case promo codes like "save20"
            if order.promo_code not in self.PROMO_CODES:
                raise BillingError(f"Invalid promo code: {order.promo_code}")
            promo_discount = self.PROMO_CODES[order.promo_code]
            order.applied_discounts["promo"] = promo_discount

        discounted_total = max(0.0, subtotal - tier_discount - promo_discount)
        return round(discounted_total, 2)

    def calculate_tax(self, order: Order, discounted_subtotal: float, raw_subtotal: float) -> float:
        """
        Calculates proportional category tax after discounts are applied.
        """
        if raw_subtotal == 0:
            return 0.0

        discount_ratio = discounted_subtotal / raw_subtotal if raw_subtotal > 0 else 0.0

        total_tax = 0.0
        for item in order.items:
            if item.category not in self.TAX_RATES:
                raise BillingError(f"Unknown tax category: {item.category}")
            rate = self.TAX_RATES[item.category]
            # NEW BUG 2: Multiplies by unit_price only, ignoring item.quantity on multi-unit items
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
    # Test 1: Gold tier customer with promo code and mixed tax categories
    order_1 = Order(
        order_id="ORD-1001",
        customer_tier="gold",
        promo_code="WELCOME10",
        items=[
            LineItem(sku="LAP-01", name="Mechanical Keyboard", unit_price=150.00, quantity=1, category="electronics"),
            LineItem(sku="BOK-02", name="System Design Guide", unit_price=50.00, quantity=1, category="exempt"),
        ],
    )

    processor_1 = OrderProcessor()
    invoice_1 = processor_1.finalize_invoice(order_1)

    assert invoice_1["grand_total"] == 184.68, (
        f"Invoice calculation mismatch for {order_1.order_id}: "
        f"expected grand_total=184.68, got {invoice_1['grand_total']} (tax={invoice_1['tax']})"
    )

    # Test 2: Ensure independent processor instances do not leak audit logs
    processor_2 = OrderProcessor()
    assert len(processor_2.audit_log) == 0, (
        f"Audit log state leak detected across OrderProcessor instances: {processor_2.audit_log}"
    )

    # Test 3: Unknown tax category validation
    invalid_category_order = Order(
        order_id="ORD-1002",
        customer_tier="regular",
        items=[LineItem(sku="UNK-01", name="Unknown category item", unit_price=10.00, quantity=1, category="unknown")],
    )
    try:
        OrderProcessor().finalize_invoice(invalid_category_order)
    except BillingError as error:
        assert str(error) == "Unknown tax category: unknown"
    else:
        raise AssertionError("Expected BillingError for unknown tax category")

    # Test 4: Multi-quantity items and lowercase promo code handling
    # Raw subtotal = 40.00 * 3 = 120.00
    # Silver discount (5%) = 6.00; Promo ("save20") = 20.00 -> Discounted subtotal = 94.00
    # Tax (standard 8% on 94.00) = 7.52 -> Grand total = 101.52
    order_3 = Order(
        order_id="ORD-1003",
        customer_tier="silver",
        promo_code="save20",
        items=[
            LineItem(sku="USB-03", name="USB-C Hub", unit_price=40.00, quantity=3, category="standard"),
        ],
    )
    invoice_3 = OrderProcessor().finalize_invoice(order_3)
    assert invoice_3["grand_total"] == 101.52, (
        f"Invoice calculation mismatch for {order_3.order_id}: "
        f"expected grand_total=101.52, got {invoice_3['grand_total']} (tax={invoice_3['tax']})"
    )


if __name__ == "__main__":
    run_billing_suite()