"""One-command setup so the AGORA agent can phone the specialist.

Needs in .env:  TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN   (Twilio = carrier only: the SIP trunk)
                AGORA_CUSTOMER_ID, AGORA_CUSTOMER_SECRET (Agora Console > username > RESTful API Keys)
                ESCALATION_PHONE (who to call, e.g. +919812345678)
Does:  1) finds your Twilio number  2) creates/reuses an Elastic SIP Trunk with a credential list and attaches the
       number  3) allows voice calls to the destination country  4) imports the number into Agora (Platform API)
       5) writes TWILIO_FROM_NUMBER, SIP_USERNAME, SIP_PASSWORD, AGORA_PHONE_NUMBER_ID into .env
Usage: backend/.venv/bin/python scripts/setup_phone.py [--transport tls|tcp|udp]
"""
import argparse
import asyncio
import json
import re
import secrets
import string
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
ENV = ROOT / ".env"
sys.path.insert(0, str(ROOT / "backend"))


def read_env() -> dict:
    out = {}
    for line in ENV.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def set_env(key: str, value: str) -> None:
    s = ENV.read_text()
    if re.search(rf"^{key}=.*$", s, re.M):
        s = re.sub(rf"^{key}=.*$", lambda _: f"{key}={value}", s, flags=re.M)
    else:
        s = s.rstrip("\n") + f"\n{key}={value}\n"
    ENV.write_text(s)


def strong_password() -> str:
    # Twilio SIP credential rules: 12+ chars with upper, lower and a digit.
    alphabet = string.ascii_letters + string.digits
    while True:
        p = "".join(secrets.choice(alphabet) for _ in range(20))
        if any(c.isupper() for c in p) and any(c.islower() for c in p) and any(c.isdigit() for c in p):
            return p


def step(msg: str) -> None:
    print(f"- {msg}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--transport", default="tls", choices=["tls", "tcp", "udp"])
    args = ap.parse_args()
    env = read_env()
    need = ["TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "ESCALATION_PHONE"]
    missing = [k for k in need if not env.get(k)]
    if missing:
        print("Missing in .env:", ", ".join(missing))
        return 1
    to = env["ESCALATION_PHONE"]
    if not re.fullmatch(r"\+[1-9]\d{7,14}", to):
        print("ESCALATION_PHONE must look like +919812345678")
        return 1

    sid, token = env["TWILIO_ACCOUNT_SID"], env["TWILIO_AUTH_TOKEN"]
    tw = httpx.Client(auth=(sid, token), timeout=25)
    api = f"https://api.twilio.com/2010-04-01/Accounts/{sid}"
    trunking = "https://trunking.twilio.com/v1"

    # 1) account + number
    a = tw.get(f"{api}.json")
    if a.status_code == 401:
        print("Twilio rejected the Account SID / Auth Token. Re-copy them from the Twilio Console home page.")
        return 1
    a.raise_for_status()
    step(f"Twilio account: {a.json().get('friendly_name')} ({a.json().get('type')})")
    if a.json().get("type") == "Trial":
        step("Trial account: calls can only go to verified numbers (checking yours below)")
        ids = tw.get(f"{api}/OutgoingCallerIds.json").json().get("outgoing_caller_ids", [])
        if not any(x["phone_number"] == to for x in ids):
            print(f"STOP: {to} is not a Verified Caller ID on this trial. Add it in Twilio > Phone Numbers > Verified Caller IDs.")
            return 1
    nums = [n for n in tw.get(f"{api}/IncomingPhoneNumbers.json", params={"PageSize": 50}).json().get("incoming_phone_numbers", [])
            if (n.get("capabilities") or {}).get("voice")]
    if not nums:
        print("No voice-capable number on this Twilio account.")
        return 1
    num = next((n for n in nums if n["phone_number"] == env.get("TWILIO_FROM_NUMBER")), nums[0])
    step(f"Using number {num['phone_number']}")
    if num["phone_number"].startswith("+91") and to.startswith("+91"):
        print("STOP: your Twilio number is Indian (+91). India's rules: calls to India must come from an international "
              "number, and +91 -> +91 calls don't work. Buy a non-Indian Twilio number (e.g. US) for this.")
        return 1
    set_env("TWILIO_FROM_NUMBER", num["phone_number"])

    # 2) SIP trunk with a credential list
    trunks = tw.get(f"{trunking}/Trunks", params={"PageSize": 50}).json().get("trunks", [])
    trunk = next((t for t in trunks if t.get("friendly_name") == "implementai"), None)
    if not trunk:
        domain = f"implementai-{secrets.token_hex(3)}.pstn.twilio.com"
        r = tw.post(f"{trunking}/Trunks", data={"FriendlyName": "implementai", "DomainName": domain,
                                                "Secure": "true" if args.transport == "tls" else "false"})
        r.raise_for_status()
        trunk = r.json()
        step(f"Created SIP trunk {trunk['domain_name']}")
    else:
        tw.post(f"{trunking}/Trunks/{trunk['sid']}", data={"Secure": "true" if args.transport == "tls" else "false"})
        step(f"Reusing SIP trunk {trunk['domain_name']}")
    hostname = trunk["domain_name"]

    username = env.get("SIP_USERNAME") or "implementai"
    password = env.get("SIP_PASSWORD") or strong_password()
    cls = tw.get(f"{api}/SIP/CredentialLists.json").json().get("credential_lists", [])
    cl = next((c for c in cls if c.get("friendly_name") == "implementai"), None)
    if not cl:
        cl = tw.post(f"{api}/SIP/CredentialLists.json", data={"FriendlyName": "implementai"}).json()
        step("Created credential list")
    creds = tw.get(f"{api}/SIP/CredentialLists/{cl['sid']}/Credentials.json").json().get("credentials", [])
    cred = next((c for c in creds if c.get("username") == username), None)
    if cred:
        tw.post(f"{api}/SIP/CredentialLists/{cl['sid']}/Credentials/{cred['sid']}.json", data={"Password": password})
    else:
        r = tw.post(f"{api}/SIP/CredentialLists/{cl['sid']}/Credentials.json", data={"Username": username, "Password": password})
        r.raise_for_status()
    set_env("SIP_USERNAME", username)
    set_env("SIP_PASSWORD", password)
    linked = [c["sid"] for c in tw.get(f"{trunking}/Trunks/{trunk['sid']}/CredentialLists").json().get("credential_lists", [])]
    if cl["sid"] not in linked:
        tw.post(f"{trunking}/Trunks/{trunk['sid']}/CredentialLists", data={"CredentialListSid": cl["sid"]}).raise_for_status()
    step("Trunk authentication: credential list attached")
    on_trunk = [p["sid"] for p in tw.get(f"{trunking}/Trunks/{trunk['sid']}/PhoneNumbers").json().get("phone_numbers", [])]
    if num["sid"] not in on_trunk:
        r = tw.post(f"{trunking}/Trunks/{trunk['sid']}/PhoneNumbers", data={"PhoneNumberSid": num["sid"]})
        print("  (could not attach the number to the trunk: " + r.text[:160] + ")" if r.status_code >= 400 else "", end="")
    step(f"Number {num['phone_number']} attached to the trunk")

    # 3) allow calls to the destination country (India for +91)
    iso = {"+91": "IN", "+1": "US", "+44": "GB"}.get(next((p for p in ("+91", "+44", "+1") if to.startswith(p)), ""), "")
    if iso:
        p = tw.get(f"https://voice.twilio.com/v1/DialingPermissions/Countries/{iso}")
        if p.status_code == 200 and str(p.json().get("low_risk_numbers_enabled")).lower() != "true":
            u = tw.post("https://voice.twilio.com/v1/DialingPermissions/BulkCountryUpdates", data={"UpdateRequest": json.dumps(
                [{"iso_code": iso, "low_risk_numbers_enabled": "true", "high_risk_special_numbers_enabled": "false",
                  "high_risk_tollfraud_numbers_enabled": "false"}])})
            step(f"Allowed voice calls to {iso}" if u.status_code < 300 else f"Could not allow calls to {iso} ({u.status_code}); enable it in Twilio > Voice > Settings > Geo permissions")
        else:
            step(f"Voice calls to {iso}: allowed")

    # 4) import the number into Agora
    if not (env.get("AGORA_CUSTOMER_ID") and env.get("AGORA_CUSTOMER_SECRET")):
        print("\nTwilio side done. Add AGORA_CUSTOMER_ID / AGORA_CUSTOMER_SECRET to .env and run this again to import "
              "the number into Agora.")
        return 0
    from app.agora import telephony  # noqa: E402 (uses .env via app.config)
    async def agora_import() -> str:
        existing = next((n for n in await telephony.list_numbers() if n.get("number") == num["phone_number"]), None)
        if existing:
            return existing["number_id"]
        return (await telephony.import_number(num["phone_number"], hostname, args.transport, username, password))["number_id"]
    try:
        number_id = asyncio.run(agora_import())
    except telephony.TelephonyError as e:
        print("Agora import failed:", e)
        return 1
    set_env("AGORA_PHONE_NUMBER_ID", number_id)
    step(f"Imported into Agora: number_id {number_id}")
    print("\nDone. Restart the backend, then click 'Test phone call' in the specialist view. Your phone should ring "
          "and Agora's agent will talk to you in the Murf voice.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
