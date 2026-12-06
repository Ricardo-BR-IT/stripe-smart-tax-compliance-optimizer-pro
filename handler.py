import re
import json
import hmac
import hashlib
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation
from datetime import datetime, timezone
from statistics import mean
from urllib.parse import urlparse

def validate_cpf(cpf: str) -> bool:
    """
    Validate Brazilian CPF using mod-11 algorithm.
    """
    if not isinstance(cpf, str) or not re.fullmatch(r'\d{11}', cpf):
        return False
    if cpf == cpf[0] * 11:
        return False  # Reject repeated digits
    def calc_digit(digits: str, factor: int) -> int:
        total = sum(int(d) * (factor - i) for i, d in enumerate(digits))
        rem = total % 11
        return 0 if rem < 2 else 11 - rem
    first = calc_digit(cpf[:9], 10)
    second = calc_digit(cpf[:9] + str(first), 11)
    return cpf[-2:] == f"{first}{second}"

def validate_cnpj(cnpj: str) -> bool:
    """
    Validate Brazilian CNPJ using mod-11 algorithm.
    """
    if not isinstance(cnpj, str) or not re.fullmatch(r'\d{14}', cnpj):
        return False
    if cnpj == cnpj[0] * 14:
        return False  # Reject repeated digits
    def calc_digit(digits: str, weights: list[int]) -> int:
        total = sum(int(d) * w for d, w in zip(digits, weights))
        rem = total % 11
        return 0 if rem < 2 else 11 - rem
    weights1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    weights2 = [6] + weights1
    first = calc_digit(cnpj[:12], weights1)
    second = calc_digit(cnpj[:12] + str(first), weights2)
    return cnpj[-2:] == f"{first}{second}"

def parse_decimal(val) -> Decimal:
    """
    Safely parse a value to Decimal, raising ValueError if not possible.
    """
    if isinstance(val, Decimal):
        return val
    if isinstance(val, (int, float)):
        return Decimal(str(val))
    if isinstance(val, str):
        try:
            return Decimal(val)
        except (InvalidOperation, ValueError):
            raise ValueError(f"Invalid decimal value: {val!r}")
    raise ValueError(f"Invalid decimal value: {val!r}")

def calculate_tax_liability(transaction_amount, tax_rate) -> Decimal:
    """
    Calculate tax liability based on transaction amount and tax rate.
    """
    amount = parse_decimal(transaction_amount)
    rate = parse_decimal(tax_rate)
    if amount < 0 or rate < 0 or rate > 1:
        raise ValueError("transaction_amount and tax_rate must be non-negative, tax_rate <= 1")
    return (amount * rate).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

def generate_tax_report(transaction_amount, tax_liability, currency: str, is_audit: bool = False) -> dict:
    """
    Generate a structured tax report with audit risk estimation.
    """
    amount = parse_decimal(transaction_amount)
    tax = parse_decimal(tax_liability)
    audit_risk_reduction = 0.3 if is_audit else 0.0
    return {
        "transaction_amount": str(amount),
        "tax_liability": str(tax),
        "currency": currency,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "audit_risk_reduction": audit_risk_reduction,
        "status": "ok"
    }

def smart_dunning_window(decline_code: str) -> int:
    """
    Suggest retry window (in hours) based on decline_code.
    """
    mapping = {
        "insufficient_funds": 24,
        "do_not_honor": 72,
        "generic_decline": 48,
        "expired_card": 0,
        "lost_card": 0,
        "stolen_card": 0,
        "processing_error": 12,
    }
    return mapping.get(decline_code, 24)

def chargeback_evidence_score(chargeback_reason: str, metadata: dict) -> int:
    """
    Score chargeback evidence quality (0-100).
    """
    base = 50
    docs = metadata.get("docs", 0)
    customer_contact = metadata.get("customer_contact", False)
    if chargeback_reason == "fraudulent":
        base -= 20
    if docs:
        base += min(30, docs * 10)
    if customer_contact:
        base += 20
    return max(0, min(100, base))

def usage_meter_aggregate(usages: list[dict]) -> dict:
    """
    Aggregate usage events for metered billing.
    """
    total = sum(parse_decimal(u.get("amount", 0)) for u in usages)
    count = len(usages)
    avg = float(mean([parse_decimal(u.get("amount", 0)) for u in usages])) if usages else 0.0
    return {"total_usage": str(total), "event_count": count, "average_usage": avg}

def fx_payout_reconcile(amount: Decimal, fx_rate: Decimal, fee: Decimal) -> dict:
    """
    Reconcile payout in multi-currency scenario.
    """
    gross = parse_decimal(amount)
    rate = parse_decimal(fx_rate)
    fee_amt = parse_decimal(fee)
    payout = (gross * rate - fee_amt).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    return {
        "gross": str(gross),
        "fx_rate": str(rate),
        "fee": str(fee_amt),
        "net_payout": str(payout)
    }

def verify_hmac_signature(secret: str, payload: str, signature: str) -> bool:
    """
    Verify HMAC-SHA256 signature.
    """
    mac = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(mac, signature)

def execute_action(action: str, payload: dict, tenant_ctx: dict) -> dict:
    """
    Execute the specified action with the provided payload.
    """
    if action == "validate_cpf_cnpj":
        cpf = payload.get("cpf")
        cnpj = payload.get("cnpj")
        cpf_valid = validate_cpf(cpf) if cpf is not None else None
        cnpj_valid = validate_cnpj(cnpj) if cnpj is not None else None
        return {
            "cpf_valid": cpf_valid,
            "cnpj_valid": cnpj_valid,
            "status": "ok" if cpf_valid or cnpj_valid else "invalid"
        }
    elif action == "calculate_tax_liability":
        try:
            amount = payload.get("transaction_amount")
            rate = payload.get("tax_rate")
            tax_liability = calculate_tax_liability(amount, rate)
        except ValueError as e:
            raise ValueError(f"Invalid payload types for tax calculation: {str(e)}")
        return {
            "tax_liability": str(tax_liability),
            "breakdown": {
                "transaction_amount": str(parse_decimal(amount)),
                "tax_rate": str(parse_decimal(rate))
            },
            "status": "ok"
        }
    elif action == "generate_tax_report":
        try:
            amount = payload.get("transaction_amount")
            rate = payload.get("tax_rate")
            currency = payload.get("currency", "BRL")
            is_audit = bool(payload.get("is_audit", False))
            tax_liability = calculate_tax_liability(amount, rate)
        except ValueError as e:
            raise ValueError(f"Invalid payload types for tax report: {str(e)}")
        return generate_tax_report(amount, tax_liability, currency, is_audit)
    else:
        return {"status": "unknown_action", "error": f"Action '{action}' not supported."}

def handle_webhook(event_type: str, payload: dict, tenant_ctx: dict) -> dict:
    """
    Handle incoming Stripe webhook events and classify for compliance actions.
    """
    if event_type in {"invoice.payment_failed", "PAYMENT_OVERDUE"}:
        result = execute_action("validate_cpf_cnpj", payload, tenant_ctx)
        return {"handled": True, "event_type": event_type, **result}
    elif event_type in {"orders/paid", "order.created", "invoice.paid"}:
        result = execute_action("calculate_tax_liability", payload, tenant_ctx)
        return {"handled": True, "event_type": event_type, **result}
    elif event_type == "charge.dispute.created":
        score = chargeback_evidence_score(payload.get("reason", ""), payload.get("metadata", {}))
        return {"handled": True, "event_type": event_type, "evidence_score": score}
    elif event_type == "usage_record.summarized":
        usages = payload.get("usages", [])
        agg = usage_meter_aggregate(usages)
        return {"handled": True, "event_type": event_type, **agg}
    elif event_type == "payout.paid":
        try:
            fx = fx_payout_reconcile(
                payload.get("amount"),
                payload.get("fx_rate"),
                payload.get("fee", 0)
            )
        except Exception as e:
            return {"handled": False, "event_type": event_type, "error": str(e)}
        return {"handled": True, "event_type": event_type, **fx}
    else:
        return {"handled": False, "event_type": event_type}