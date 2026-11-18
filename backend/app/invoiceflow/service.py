"""InvoiceFlow: the small fake SaaS used in the demo. Has a planted bug and real tests."""
import secrets
import time

from ..db import get_db

VERIFIED_DOMAINS = {"acme-invoices.com", "newco.io"}
PLANTED_SENDER = "billing@acme-invoces.com"   # typo: "invoces" -> domain not verified
CORRECT_SENDER = "billing@acme-invoices.com"


def _domain(email: str) -> str:
    return email.split("@")[-1].strip().lower() if "@" in email else ""


async def reset() -> None:
    db = get_db()
    for c in ("invoiceflow_accounts", "invoiceflow_customers", "invoiceflow_invoices", "invoiceflow_recurring"):
        await db[c].delete_many({})
    await db.invoiceflow_accounts.insert_many([
        {"_id": "acme", "company": "Acme Corp", "email_sender": PLANTED_SENDER, "sender_name": "Acme Billing",
         "currency": "USD", "payment_terms_days": 30},
        {"_id": "newco", "company": "NewCo", "email_sender": "", "sender_name": "", "currency": "USD",
         "payment_terms_days": 14},
    ])
    await db.invoiceflow_customers.insert_many([
        {"_id": "c1", "account_id": "acme", "name": "Globex Ltd", "email": "ap@globex.example"},
        {"_id": "c2", "account_id": "acme", "name": "Initech", "email": "billing@initech.example"},
    ])
    await db.invoiceflow_invoices.insert_many([
        {"_id": "INV-1001", "account_id": "acme", "customer_id": "c1", "amount": 1200.0, "status": "failed",
         "error": "Sender domain acme-invoces.com is not verified", "test": False, "created_at": time.time() - 86400},
        {"_id": "INV-1002", "account_id": "acme", "customer_id": "c2", "amount": 480.0, "status": "failed",
         "error": "Sender domain acme-invoces.com is not verified", "test": False, "created_at": time.time() - 3600},
    ])


async def get_account(account_id: str) -> dict | None:
    return await get_db().invoiceflow_accounts.find_one({"_id": account_id})


async def update_settings(account_id: str, fields: dict) -> dict:
    allowed = {k: v for k, v in fields.items() if k in ("email_sender", "sender_name", "currency", "payment_terms_days")}
    await get_db().invoiceflow_accounts.update_one({"_id": account_id}, {"$set": allowed})
    return await get_account(account_id)


async def list_customers(account_id: str) -> list[dict]:
    return await get_db().invoiceflow_customers.find({"account_id": account_id}).to_list(200)


async def add_customer(account_id: str, name: str, email: str) -> dict:
    doc = {"_id": "c" + secrets.token_hex(3), "account_id": account_id, "name": name, "email": email}
    await get_db().invoiceflow_customers.insert_one(doc)
    return doc


async def list_invoices(account_id: str) -> list[dict]:
    return await get_db().invoiceflow_invoices.find({"account_id": account_id}).sort("created_at", -1).to_list(200)


async def _deliver(account: dict) -> tuple[str, str | None]:
    sender = account.get("email_sender", "")
    if not sender:
        return "failed", "No sender email set in Settings > Email"
    if _domain(sender) not in VERIFIED_DOMAINS:
        return "failed", f"Sender domain {_domain(sender)} is not verified"
    return "sent", None


async def create_invoice(account_id: str, customer_id: str, amount: float, send: bool, test: bool = False) -> dict:
    account = await get_account(account_id)
    status, error = ("draft", None)
    if send:
        status, error = await _deliver(account)
    n = await get_db().invoiceflow_invoices.count_documents({}) + 1001
    doc = {"_id": f"INV-{n}{'-TEST' if test else ''}", "account_id": account_id, "customer_id": customer_id,
           "amount": float(amount), "status": status, "error": error, "test": test, "created_at": time.time()}
    await get_db().invoiceflow_invoices.insert_one(doc)
    if status == "failed":
        _report_failure(account_id, doc["_id"], error or "")
    return doc


def _report_failure(account_id: str, invoice_id: str, error: str) -> None:
    """Like a real SaaS: a failed delivery shows up in Sentry and in the Loki logs (when those keys are set).
    That's the evidence the investigator finds later. Never blocks or breaks the product."""
    from ..integrations import grafana, sentry
    from ..ws import fire

    async def go():
        try:
            await sentry.report_error(f"Invoice delivery failed: {error}", account_id, {"invoice": invoice_id})
            await grafana.push_log(f"level=error account={account_id} invoice={invoice_id} msg=\"delivery failed\" "
                                   f"reason=\"{error}\"", account_id)
        except Exception:
            pass
    fire(go())


async def add_recurring(account_id: str, customer_id: str, amount: float, every: str) -> dict:
    doc = {"_id": "r" + secrets.token_hex(3), "account_id": account_id, "customer_id": customer_id,
           "amount": float(amount), "every": every, "created_at": time.time()}
    await get_db().invoiceflow_recurring.insert_one(doc)
    return doc


async def list_recurring(account_id: str) -> list[dict]:
    return await get_db().invoiceflow_recurring.find({"account_id": account_id}).to_list(200)


# ---- Tests the AI can run. Each returns {"passed": bool, "detail": str}. Test data is marked test=True.

async def test_send_test_invoice(account_id: str) -> dict:
    account = await get_account(account_id)
    if not account:
        return {"passed": False, "detail": f"Account {account_id} not found"}
    customers = await list_customers(account_id)
    cid = customers[0]["_id"] if customers else "test-customer"
    inv = await create_invoice(account_id, cid, 1.00, send=True, test=True)
    if inv["status"] == "sent":
        return {"passed": True, "detail": f"Test invoice {inv['_id']} was sent from {account['email_sender']}."}
    return {"passed": False, "detail": f"Test invoice {inv['_id']} failed: {inv['error']}."}


async def test_first_invoice_sent(account_id: str) -> dict:
    n = await get_db().invoiceflow_invoices.count_documents({"account_id": account_id, "test": False, "status": "sent"})
    if n:
        return {"passed": True, "detail": f"{n} real invoice(s) sent."}
    return {"passed": False, "detail": "No invoice has been sent yet."}


async def test_recurring_created(account_id: str) -> dict:
    n = await get_db().invoiceflow_recurring.count_documents({"account_id": account_id})
    return {"passed": bool(n), "detail": f"{n} recurring schedule(s) found." if n else "No recurring schedule yet."}


TESTS = {
    "send_test_invoice": test_send_test_invoice,
    "first_invoice_sent": test_first_invoice_sent,
    "recurring_created": test_recurring_created,
}


async def read_settings_summary(account_id: str) -> dict:
    account = await get_account(account_id) or {}
    invoices = await list_invoices(account_id)
    return {
        "account": {k: account.get(k) for k in ("company", "email_sender", "sender_name", "currency", "payment_terms_days")},
        "sender_domain_verified": _domain(account.get("email_sender", "")) in VERIFIED_DOMAINS,
        "verified_domains": sorted(VERIFIED_DOMAINS),
        "customers": len(await list_customers(account_id)),
        "recent_invoices": [{k: i.get(k) for k in ("_id", "amount", "status", "error", "test")} for i in invoices[:5]],
        "recurring": len(await list_recurring(account_id)),
    }


_EMAIL = __import__("re").compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


async def screen_checks(account_id: str, items: list[dict]) -> list[dict]:
    """Compare what's typed on the customer's screen with the real account (the AI's 'second pair of eyes').
    Returns [{key, say}] for each mismatch. Only looks at a sender email shown next to 'Sender email'."""
    acct = await get_account(account_id)
    if not acct:
        return []
    text = " ".join(it["text"] for it in items)
    if "sender" not in text.lower():
        return []
    out = []
    for email in dict.fromkeys(_EMAIL.findall(text)):
        dom = _domain(email)
        if dom and dom not in VERIFIED_DOMAINS and any(_close(dom, v) for v in VERIFIED_DOMAINS):
            right = next(v for v in VERIFIED_DOMAINS if _close(dom, v))
            out.append({"key": f"sender:{email}",
                        "say": f"The sender on your screen is {email}, but your verified domain is {right}. "
                               "That one letter is why invoices fail."})
    return out


def _close(a: str, b: str) -> bool:
    import difflib
    return a != b and difflib.SequenceMatcher(None, a, b).ratio() >= 0.85
