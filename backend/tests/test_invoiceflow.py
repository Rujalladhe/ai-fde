from app.invoiceflow import service


async def test_bug_fails_then_fix_passes():
    await service.reset()
    r = await service.test_send_test_invoice("acme")
    assert not r["passed"] and "acme-invoces.com" in r["detail"]
    await service.update_settings("acme", {"email_sender": service.CORRECT_SENDER})
    r = await service.test_send_test_invoice("acme")
    assert r["passed"]
    inv = await service.list_invoices("acme")
    assert any(i["test"] for i in inv), "test invoices must be marked test"
    await service.reset()


async def test_settings_summary_flags_unverified():
    await service.reset()
    s = await service.read_settings_summary("acme")
    assert s["sender_domain_verified"] is False
    assert s["account"]["email_sender"] == service.PLANTED_SENDER
