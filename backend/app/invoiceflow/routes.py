from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from . import service

router = APIRouter(prefix="/invoiceflow/api", tags=["invoiceflow"])


class SettingsIn(BaseModel):
    email_sender: str | None = None
    sender_name: str | None = None
    currency: str | None = None
    payment_terms_days: int | None = None


class CustomerIn(BaseModel):
    name: str
    email: str


class InvoiceIn(BaseModel):
    customer_id: str
    amount: float
    send: bool = True


class RecurringIn(BaseModel):
    customer_id: str
    amount: float
    every: str = "month"


async def _acct(account_id: str) -> dict:
    a = await service.get_account(account_id)
    if not a:
        raise HTTPException(404, "account not found")
    return a


@router.get("/{account_id}")
async def overview(account_id: str):
    a = await _acct(account_id)
    return {
        "account": a,
        "customers": await service.list_customers(account_id),
        "invoices": await service.list_invoices(account_id),
        "recurring": await service.list_recurring(account_id),
    }


@router.put("/{account_id}/settings")
async def put_settings(account_id: str, body: SettingsIn):
    await _acct(account_id)
    return await service.update_settings(account_id, body.model_dump(exclude_none=True))


@router.post("/{account_id}/customers")
async def post_customer(account_id: str, body: CustomerIn):
    await _acct(account_id)
    return await service.add_customer(account_id, body.name, body.email)


@router.post("/{account_id}/invoices")
async def post_invoice(account_id: str, body: InvoiceIn):
    await _acct(account_id)
    return await service.create_invoice(account_id, body.customer_id, body.amount, body.send)


@router.post("/{account_id}/recurring")
async def post_recurring(account_id: str, body: RecurringIn):
    await _acct(account_id)
    return await service.add_recurring(account_id, body.customer_id, body.amount, body.every)
