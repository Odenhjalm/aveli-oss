from types import SimpleNamespace
from app.services.education_stripe_client import EducationStripeClient


def install_refund_inventory(
    monkeypatch, *, purchase_intent, customer_id, amount, refunds
):
    charge_id = purchase_intent.replace("pi_", "ch_", 1)
    monkeypatch.setattr(
        EducationStripeClient,
        "payment_intent",
        lambda self, pi: SimpleNamespace(data={"id": pi, "latest_charge": charge_id}),
    )

    def provider_snapshot(self, charge_id):
        rows = [
            {
                "id": r[0],
                "status": r[1],
                "amount": r[2],
                "charge": charge_id,
                "customer": customer_id,
                "payment_intent": purchase_intent,
                "currency": "sek",
                "livemode": False,
            }
            for r in refunds
        ]
        return {
            "environment": "test",
            "charge": {
                "object": "charge",
                "id": charge_id,
                "payment_intent": purchase_intent,
                "customer": customer_id,
                "currency": "sek",
                "livemode": False,
                "paid": True,
                "amount": amount,
                "amount_refunded": sum(
                    r["amount"] for r in rows if r["status"] == "succeeded"
                ),
            },
            "refunds": rows,
        }

    monkeypatch.setattr(EducationStripeClient, "refund_snapshot", provider_snapshot)
