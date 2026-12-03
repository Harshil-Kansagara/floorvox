from __future__ import annotations

from app.models.policy import PlantRules, PolicyResult


class PolicyEngine:
    def __init__(self, rules: PlantRules | None = None) -> None:
        self.rules = rules or PlantRules()

    def check_rejection(
        self, quantity: float, batch: str, available: float, batch_total: float
    ) -> PolicyResult:
        """`available`: pieces of the batch still in Finished Goods; `batch_total`: all pieces."""
        if quantity <= 0 or quantity != int(quantity):
            return PolicyResult(
                allowed=False, message="Rejected quantity must be a whole number above zero."
            )
        if quantity > available:
            return PolicyResult(
                allowed=False,
                message=(
                    f"ERP shows only {available:g} pieces of batch {batch} available, "
                    f"so {quantity:g} cannot be rejected. "
                    "Ask the supervisor for the correct number."
                ),
            )
        result = PolicyResult(allowed=True)
        if batch_total > 0:
            rate = quantity / batch_total
            limit = self.rules.reject_rate_hold_threshold
            if rate > limit:
                result.suggest_hold = True
                result.notes.append(
                    f"Reject rate {rate:.0%} ({quantity:g} of {batch_total:g}) is above the "
                    f"{limit:.0%} limit, so FloorVox proposes holding the batch and the machine."
                )
        return result

    def check_hold(self, machine_known: bool, pieces_to_hold: float) -> PolicyResult:
        if not machine_known:
            return PolicyResult(allowed=False, message="That machine is not set up in the ERP.")
        notes = [] if pieces_to_hold else ["No pieces of the batch are left to quarantine."]
        return PolicyResult(allowed=True, notes=notes)

    def check_purchase(self, quantity: float, value_inr: float, in_stock: float) -> PolicyResult:
        if quantity <= 0:
            return PolicyResult(allowed=False, message="Quantity must be above zero.")
        result = PolicyResult(allowed=True)
        if in_stock > 0:
            result.notes.append(f"{in_stock:g} already in stock; purchase anyway only if needed.")
        if value_inr > self.rules.purchase_approval_limit_inr:
            result.requires_approval = True
            result.notes.append(
                f"Value ₹{value_inr:,.0f} is above the "
                f"₹{self.rules.purchase_approval_limit_inr:,.0f} limit, "
                "so the plant lead must approve it."
            )
        return result