"""
The one place money is moved: start, confirm, refund, release.

Payments are simulated until the escrow contract (plan Steps 4 and 5) replaces this class.
None of these methods commit; the caller commits them together with the order change.
"""
import uuid

from flask import current_app

from ethercs.models import SimulatedPayment, db


class SimulatedPayments:

    def available(self):
        return bool(current_app.config.get("ALLOW_MOCK_PAYMENTS"))

    def start(self, buyer_id, seller_id, amount):
        """Opens a payment and returns its reference."""
        reference = f"sim_{uuid.uuid4().hex}"
        db.session.add(SimulatedPayment(
            reference=reference, buyer_id=buyer_id, seller_id=seller_id, amount=amount))
        db.session.flush()
        return reference

    def confirm(self, reference):
        """True once the money is held. The simulated buyer pays only when mock payments are on."""
        if not self.available():
            return False
        return self._move(reference, "started", "held")

    def release(self, reference):
        """Pays the seller."""
        return self._move(reference, "held", "released")

    def refund(self, reference):
        """Returns the money to the buyer."""
        return self._move(reference, "held", "refunded")

    def _move(self, reference, from_state, to_state):
        # Repeating a call changes nothing, and money already sent one way cannot go the other
        changed = (SimulatedPayment
                   .query
                   .filter_by(reference=reference, state=from_state)
                   .update({"state": to_state}))
        if changed == 1:
            return True
        payment = SimulatedPayment.query.filter_by(reference=reference).first()
        return bool(payment) and payment.state == to_state


payments = SimulatedPayments()
