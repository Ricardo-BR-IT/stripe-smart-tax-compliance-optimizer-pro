import pytest
from decimal import Decimal
from handler import execute_action, handle_webhook

def test_validate_cpf_cnpj_primary_sample_payload():
    payload = {
        "cpf": "12345678909",  # valid CPF
        "cnpj": "12345678000195",  # valid CNPJ
        "transaction_amount": 1000,
        "currency": "BRL",
        "tax_rate": 0.18,
        "is_audit": True
    }
    tenant_ctx = {}

    result = execute_action("validate_cpf_cnpj", payload, tenant_ctx)
    assert isinstance(result, dict)
    assert result["cpf_valid"] is True
    assert result["cnpj_valid"] is True
    assert result["status"] == "ok"

def test_secondary_actions_edge_cases():
    # Edge case: invalid CPF, valid CNPJ
    payload = {
        "cpf": "11111111111",  # invalid (all same digits)
        "cnpj": "19131243000197",  # valid CNPJ
    }
    tenant_ctx = {}
    result = execute_action("validate_cpf_cnpj", payload, tenant_ctx)
    assert result["cpf_valid"] is False
    assert result["cnpj_valid"] is True
    assert result["status"] == "ok"

    # Edge case: calculate_tax_liability with high precision decimal
    payload = {
        "transaction_amount": "12345.6789",
        "tax_rate": "0.175"
    }
    result = execute_action("calculate_tax_liability", payload, tenant_ctx)
    assert result["tax_liability"] == "2160.49"
    assert result["breakdown"]["transaction_amount"] == "12345.6789"
    assert result["breakdown"]["tax_rate"] == "0.175"
    assert result["status"] == "ok"

    # Edge case: generate_tax_report with is_audit True, large amount
    payload = {
        "transaction_amount": 1000000,
        "tax_rate": 0.2,
        "currency": "USD",
        "is_audit": True
    }
    result = execute_action("generate_tax_report", payload, tenant_ctx)
    assert result["transaction_amount"] == "1000000"
    assert result["tax_liability"] == "200000.00"
    assert result["currency"] == "USD"
    assert result["audit_risk_reduction"] == 0.3
    assert result["status"] == "ok"
    assert "timestamp" in result

def test_handle_webhook_stripe_event_payment_failed():
    # Simulate a Stripe payment failed event with valid CPF/CNPJ
    payload = {
        "cpf": "12345678909",
        "cnpj": "12345678000195"
    }
    tenant_ctx = {}
    event_type = "invoice.payment_failed"
    result = handle_webhook(event_type, payload, tenant_ctx)
    assert result["handled"] is True
    assert result["event_type"] == event_type
    assert result["cpf_valid"] is True
    assert result["cnpj_valid"] is True
    assert result["status"] == "ok"

def test_handle_webhook_charge_dispute_and_usage_and_payout():
    # charge.dispute.created with evidence scoring
    payload = {
        "reason": "fraudulent",
        "metadata": {"docs": 2, "customer_contact": True}
    }
    tenant_ctx = {}
    event_type = "charge.dispute.created"
    result = handle_webhook(event_type, payload, tenant_ctx)
    assert result["handled"] is True
    assert result["event_type"] == event_type
    assert 0 <= result["evidence_score"] <= 100
    # Evidence score for fraudulent, 2 docs, customer_contact
    # base=50-20=30, +20 (contact)=50, +20 (2 docs)=70
    assert result["evidence_score"] == 70

    # usage_record.summarized with multiple usages
    payload = {
        "usages": [
            {"amount": "10.5"},
            {"amount": 20},
            {"amount": "0"},
            {"amount": 9.5}
        ]
    }
    event_type = "usage_record.summarized"
    result = handle_webhook(event_type, payload, tenant_ctx)
    assert result["handled"] is True
    assert result["event_type"] == event_type
    assert result["total_usage"] == "40.0"
    assert result["event_count"] == 4
    assert abs(result["average_usage"] - 10.0) < 1e-8

    # payout.paid with valid values
    payload = {
        "amount": "1000.00",
        "fx_rate": "5.25",
        "fee": "12.34"
    }
    event_type = "payout.paid"
    result = handle_webhook(event_type, payload, tenant_ctx)
    assert result["handled"] is True
    assert result["event_type"] == event_type
    assert result["gross"] == "1000.00"
    assert result["fx_rate"] == "5.25"
    assert result["fee"] == "12.34"
    # net_payout = 1000*5.25 - 12.34 = 5237.66
    assert result["net_payout"] == "5237.66"

def test_boundary_and_invalid_values():
    tenant_ctx = {}

    # Zero transaction amount
    payload = {"transaction_amount": 0, "tax_rate": 0.15}
    result = execute_action("calculate_tax_liability", payload, tenant_ctx)
    assert result["tax_liability"] == "0.00"
    assert result["breakdown"]["transaction_amount"] == "0"
    assert result["breakdown"]["tax_rate"] == "0.15"
    assert result["status"] == "ok"

    # Negative transaction amount (should raise)
    payload = {"transaction_amount": -100, "tax_rate": 0.15}
    with pytest.raises(ValueError):
        execute_action("calculate_tax_liability", payload, tenant_ctx)

    # Tax rate > 1 (should raise)
    payload = {"transaction_amount": 100, "tax_rate": 1.5}
    with pytest.raises(ValueError):
        execute_action("calculate_tax_liability", payload, tenant_ctx)

    # Invalid CPF/CNPJ (non-numeric)
    payload = {"cpf": "abcdefghijk", "cnpj": "abcdefghijklmn"}
    result = execute_action("validate_cpf_cnpj", payload, tenant_ctx)
    assert result["cpf_valid"] is False
    assert result["cnpj_valid"] is False
    assert result["status"] == "invalid"

    # Unknown action
    payload = {}
    result = execute_action("unknown_action", payload, tenant_ctx)
    assert result["status"] == "unknown_action"
    assert "not supported" in result["error"]

    # handle_webhook with unknown event
    result = handle_webhook("nonexistent.event", {}, tenant_ctx)
    assert result["handled"] is False
    assert result["event_type"] == "nonexistent.event"

    # payout.paid with missing fx_rate (should error)
    payload = {"amount": "1000.00"}
    result = handle_webhook("payout.paid", payload, tenant_ctx)
    assert result["handled"] is False
    assert result["event_type"] == "payout.paid"
    assert "error" in result