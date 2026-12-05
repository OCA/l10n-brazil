# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

API_URL_PRODUCTION = "https://api.asaas.com/v3"
API_URL_SANDBOX = "https://api-sandbox.asaas.com/v3"
# The Asaas API refuses requests without a User-Agent (accounts since 06/2024).
USER_AGENT = "odoo-payment_asaas"
REQUEST_TIMEOUT = 60

# Payment methods of the provider, by `payment.method` code.
DEFAULT_PAYMENT_METHOD_CODES = {
    "card",
    "visa",
    "mastercard",
    "amex",
    "diners",
    "elo",
    "hipercard",
    "discover",
}

# Installment limits of a card payment: 21 for Visa and Mastercard, 12 for the others.
MAX_INSTALLMENTS = 12
MAX_INSTALLMENTS_VISA_MASTERCARD = 21
LARGE_INSTALLMENT_BRANDS = {"visa", "mastercard"}

# Status of an Asaas payment, by the state it puts the transaction in.
STATUS_MAPPING = {
    "pending": ("PENDING", "AWAITING_RISK_ANALYSIS"),
    "authorized": ("AUTHORIZED",),
    "done": ("CONFIRMED", "RECEIVED", "RECEIVED_IN_CASH"),
}

# Events that decide the outcome of a card payment whatever the status says.
EVENT_CAPTURE_REFUSED = "PAYMENT_CREDIT_CARD_CAPTURE_REFUSED"
EVENT_CHALLENGE_FAILED = "PAYMENT_CREDIT_CARD_THREE_D_SECURE_CHALLENGE_FAILED"
EVENT_REPROVED = "PAYMENT_REPROVED_BY_RISK_ANALYSIS"
EVENT_DELETED = "PAYMENT_DELETED"
EVENT_REFUNDED = "PAYMENT_REFUNDED"
EVENT_PARTIALLY_REFUNDED = "PAYMENT_PARTIALLY_REFUNDED"
EVENT_REFUND_IN_PROGRESS = "PAYMENT_REFUND_IN_PROGRESS"
EVENT_CHARGEBACK = (
    "PAYMENT_CHARGEBACK_REQUESTED",
    "PAYMENT_CHARGEBACK_DISPUTE",
    "PAYMENT_AWAITING_CHARGEBACK_REVERSAL",
)
REFUND_EVENTS = (EVENT_REFUNDED, EVENT_PARTIALLY_REFUNDED, EVENT_REFUND_IN_PROGRESS)
