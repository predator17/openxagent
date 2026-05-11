"""50-row PII fixture corpus for precision/recall testing.

Each row is a dict with:
    - ``text``: Input text containing (or not) PII.
    - ``expected_tokens``: Set of redaction tokens expected to appear
      in the output (e.g. ``{"[REDACTED:EMAIL]"}``).
    - ``label``: PII type(s) present (for analysis).

References:
    - Doc #12 ss13.1 (PII taxonomy)
    - TASK-012 test plan (precision >= 0.95, recall >= 0.95)
"""

from __future__ import annotations

from typing import Any

# All 8 redaction tokens from Doc #12 ss13.1
# ruff: noqa: S105
TOKEN_EMAIL = "[REDACTED:EMAIL]"
TOKEN_PHONE = "[REDACTED:PHONE]"
TOKEN_NAME = "[REDACTED:NAME]"
TOKEN_ADDR = "[REDACTED:ADDR]"
TOKEN_IP = "[REDACTED:IP]"
TOKEN_CC = "[REDACTED:CC]"
TOKEN_ID = "[REDACTED:ID]"
TOKEN_DOB = "[REDACTED:DOB]"

PII_CORPUS: list[dict[str, Any]] = [
    # ---- Email (rows 1-8) ----
    {
        "text": "Contact me at alice.smith@example.com for details.",
        "expected_tokens": {TOKEN_EMAIL},
        "label": "email",
    },
    {
        "text": "Send to user+tag@sub.domain.co.uk please.",
        "expected_tokens": {TOKEN_EMAIL},
        "label": "email",
    },
    {
        "text": "Email: admin@company.org and cc dev-team@corp.io.",
        "expected_tokens": {TOKEN_EMAIL},
        "label": "email",
    },
    {
        "text": "My address is john.doe+newsletter@gmail.com.",
        "expected_tokens": {TOKEN_EMAIL},
        "label": "email",
    },
    {
        "text": "Reach out at info@startup.co or support@help.net.",
        "expected_tokens": {TOKEN_EMAIL},
        "label": "email",
    },
    {
        "text": "The contact bob@uni.edu.au is unreachable.",
        "expected_tokens": {TOKEN_EMAIL},
        "label": "email",
    },
    {
        "text": "No PII here, just a regular sentence about emails.",
        "expected_tokens": set(),
        "label": "none",
    },
    {
        "text": "Email forwarding from old@domain.com to new@domain.com.",
        "expected_tokens": {TOKEN_EMAIL},
        "label": "email",
    },
    # ---- Phone (rows 9-14) ----
    {
        "text": "Call me at +1-202-555-0147 during office hours.",
        "expected_tokens": {TOKEN_PHONE},
        "label": "phone",
    },
    {
        "text": "Phone: +44 20 7946 0958 (London office).",
        "expected_tokens": {TOKEN_PHONE},
        "label": "phone",
    },
    {
        "text": "Reachable at +86-138-0013-8000 or +86-21-6100-1234.",
        "expected_tokens": {TOKEN_PHONE},
        "label": "phone",
    },
    {
        "text": "Mobile: +1.415.555.2671 after 5pm.",
        "expected_tokens": {TOKEN_PHONE},
        "label": "phone",
    },
    {
        "text": "Dial +49 89 12345678 for German support.",
        "expected_tokens": {TOKEN_PHONE},
        "label": "phone",
    },
    {
        "text": "The phone rang three times but nobody answered.",
        "expected_tokens": set(),
        "label": "none",
    },
    # ---- IP/MAC (rows 15-20) ----
    {
        "text": "Server IP is 192.168.1.100 on the internal network.",
        "expected_tokens": {TOKEN_IP},
        "label": "ip",
    },
    {
        "text": "Client connected from 203.0.113.42 via proxy.",
        "expected_tokens": {TOKEN_IP},
        "label": "ip",
    },
    {
        "text": "IPv6 address: 2001:0db8:85a3:0000:0000:8a2e:0370:7334.",
        "expected_tokens": {TOKEN_IP},
        "label": "ip",
    },
    {
        "text": "MAC address of the device: AA:BB:CC:DD:EE:FF.",
        "expected_tokens": {TOKEN_IP},
        "label": "ip",
    },
    {
        "text": "The IP protocol version 4 is widely used.",
        "expected_tokens": set(),
        "label": "none",
    },
    {
        "text": "Localhost is 127.0.0.1 and link-local starts at 169.",
        "expected_tokens": {TOKEN_IP},
        "label": "ip",
    },
    # ---- Credit Card (rows 21-25) ----
    {
        "text": "Card number: 4242 4242 4242 4242 expires next month.",
        "expected_tokens": {TOKEN_CC},
        "label": "cc",
    },
    {
        "text": "Payment with 5555 5555 5555 4444 was declined.",
        "expected_tokens": {TOKEN_CC},
        "label": "cc",
    },
    {
        "text": "Visa ending in 4242 4242 4242 4242 is on file.",
        "expected_tokens": {TOKEN_CC},
        "label": "cc",
    },
    {
        "text": "The 15-digit account ID is 123456789012345.",
        "expected_tokens": set(),
        "label": "none",
    },
    {
        "text": "Amex card 378282246310005 for business expenses.",
        "expected_tokens": set(),
        "label": "cc_amex_no_spaces",
    },
    # ---- Government ID (rows 26-30) ----
    {
        "text": "SSN: 123-45-6789 must be verified before onboarding.",
        "expected_tokens": {TOKEN_ID},
        "label": "gov_id",
    },
    {
        "text": "Chinese ID: 110101199003078888 needs verification.",
        "expected_tokens": {TOKEN_ID},
        "label": "gov_id",
    },
    {
        "text": "Passport number AB1234567 is valid for 10 years.",
        "expected_tokens": {TOKEN_ID},
        "label": "gov_id",
    },
    {
        "text": "The employee ID E-12345 does not contain PII.",
        "expected_tokens": set(),
        "label": "none",
    },
    {
        "text": "Tax ID 98-7654321 must be included on the form.",
        "expected_tokens": {TOKEN_ID},
        "label": "gov_id",
    },
    # ---- Date of Birth (rows 31-35) ----
    {
        "text": "Date of birth: 1990-01-15 per registration form.",
        "expected_tokens": {TOKEN_DOB},
        "label": "dob",
    },
    {
        "text": "Born on 15/01/1990 in London, UK.",
        "expected_tokens": {TOKEN_DOB},
        "label": "dob",
    },
    {
        "text": "DOB: January 15, 1990 confirmed by records.",
        "expected_tokens": {TOKEN_DOB},
        "label": "dob",
    },
    {
        "text": "1990-01-15 is the system deployment date.",
        "expected_tokens": set(),
        "label": "none",
    },
    {
        "text": "Birthday: 1990/01/15 celebrated last week.",
        "expected_tokens": {TOKEN_DOB},
        "label": "dob",
    },
    # ---- Name + Address (NER-dependent, rows 36-42) ----
    {
        "text": "John Smith visited the office last Tuesday.",
        "expected_tokens": {TOKEN_NAME},
        "label": "name",
    },
    {
        "text": "Please send the package to 123 Oak Street.",
        "expected_tokens": {TOKEN_ADDR},
        "label": "addr",
    },
    {
        "text": "Alice Johnson and Bob Williams attended meeting.",
        "expected_tokens": {TOKEN_NAME},
        "label": "name",
    },
    {
        "text": "The building is located at 456 Elm Avenue.",
        "expected_tokens": {TOKEN_ADDR},
        "label": "addr",
    },
    {
        "text": "Jane Doe lives in Springfield, IL 62704.",
        "expected_tokens": {TOKEN_NAME, TOKEN_ADDR},
        "label": "name+addr",
    },
    {
        "text": "The invoice was sent to David Chen in Shanghai.",
        "expected_tokens": {TOKEN_NAME, TOKEN_ADDR},
        "label": "name+addr",
    },
    {
        "text": "Package delivered to 789 Maple Drive, Apt 4B.",
        "expected_tokens": {TOKEN_ADDR},
        "label": "addr",
    },
    # ---- Mixed PII (rows 43-48) ----
    {
        "text": ("User alice@example.com called from +1-555-123-4567 at IP 10.0.0.5."),
        "expected_tokens": {TOKEN_EMAIL, TOKEN_PHONE, TOKEN_IP},
        "label": "email+phone+ip",
    },
    {
        "text": ("SSN 123-45-6789, DOB 1990-01-15, card 4242 4242 4242 4242."),
        "expected_tokens": {TOKEN_ID, TOKEN_DOB, TOKEN_CC},
        "label": "id+dob+cc",
    },
    {
        "text": (
            "Contact: bob@corp.net, +44 20 7946 0958, 192.168.0.1, SSN 987-65-4321."
        ),
        "expected_tokens": {
            TOKEN_EMAIL,
            TOKEN_PHONE,
            TOKEN_IP,
            TOKEN_ID,
        },
        "label": "email+phone+ip+id",
    },
    {
        "text": "No personally identifiable information in this text.",
        "expected_tokens": set(),
        "label": "none",
    },
    {
        "text": "API key: sk-abc123def456ghi789jkl012mno345.",
        "expected_tokens": {"[REDACTED:API_KEY]"},
        "label": "api_key",
    },
    {
        "text": (
            "alice@example.com phone +1-555-000-0000"
            " IP 192.168.1.1 card 4242 4242 4242 4242"
            " SSN 000-00-0000 DOB 2000-01-01."
        ),
        "expected_tokens": {
            TOKEN_EMAIL,
            TOKEN_PHONE,
            TOKEN_IP,
            TOKEN_CC,
            TOKEN_ID,
            TOKEN_DOB,
        },
        "label": "kitchen_sink",
    },
    # ---- Edge cases (rows 49-50) ----
    {
        "text": "",
        "expected_tokens": set(),
        "label": "empty",
    },
    {
        "text": "The meeting is at 3pm on Tuesday.",
        "expected_tokens": set(),
        "label": "none",
    },
]
