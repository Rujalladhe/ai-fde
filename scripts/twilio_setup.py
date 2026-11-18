"""Configure Twilio phone escalation from just TWILIO_ACCOUNT_SID + TWILIO_AUTH_TOKEN in .env.

- checks the account (trial or upgraded)
- finds your Twilio phone number and writes TWILIO_FROM_NUMBER into .env
- checks that voice calls to India (or the ESCALATION_PHONE country) are allowed, and enables them if not
- prints anything that still needs a human (e.g. a +91 caller ID calling a +91 phone is blocked in India)

Usage: backend/.venv/bin/python scripts/twilio_setup.py
"""
import json
import re
import sys
from pathlib import Path

import httpx

ENV = Path(__file__).resolve().parents[1] / ".env"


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
        s = re.sub(rf"^{key}=.*$", f"{key}={value}", s, flags=re.M)
    else:
        s += f"\n{key}={value}\n"
    ENV.write_text(s)


def main() -> int:
    env = read_env()
    sid, token = env.get("TWILIO_ACCOUNT_SID", ""), env.get("TWILIO_AUTH_TOKEN", "")
    if not (sid.startswith("AC") and token):
        print("Missing TWILIO_ACCOUNT_SID (starts with AC) or TWILIO_AUTH_TOKEN in .env")
        return 1
    c = httpx.Client(auth=(sid, token), timeout=20)
    api = f"https://api.twilio.com/2010-04-01/Accounts/{sid}"

    acct = c.get(f"{api}.json")
    if acct.status_code == 401:
        print("Twilio rejected the Account SID / Auth Token (401). Re-copy them from the Console home page.")
        return 1
    acct.raise_for_status()
    a = acct.json()
    print(f"Account: {a.get('friendly_name')} | type: {a.get('type')} | status: {a.get('status')}")

    nums = c.get(f"{api}/IncomingPhoneNumbers.json", params={"PageSize": 20}).json().get("incoming_phone_numbers", [])
    voice = [n for n in nums if (n.get("capabilities") or {}).get("voice")]
    if not voice:
        print("No voice-capable phone number found on this account.")
        return 1
    for n in voice:
        print(f"Number: {n['phone_number']} ({n.get('friendly_name')})")
    chosen = env.get("TWILIO_FROM_NUMBER") or voice[0]["phone_number"]
    if chosen not in [n["phone_number"] for n in voice]:
        chosen = voice[0]["phone_number"]
    set_env("TWILIO_FROM_NUMBER", chosen)
    print(f"TWILIO_FROM_NUMBER set to {chosen}")

    to = env.get("ESCALATION_PHONE", "")
    if not re.fullmatch(r"\+\d{8,15}", to):
        print("ESCALATION_PHONE is missing or not in +<country><number> form (e.g. +919812345678). Add it to .env.")
    iso = "IN" if to.startswith("+91") or not to else None
    if iso:
        r = c.get(f"https://voice.twilio.com/v1/DialingPermissions/Countries/{iso}")
        if r.status_code == 200:
            p = r.json()
            ok = str(p.get("low_risk_numbers_enabled")).lower() == "true"
            print(f"Voice calls to {p.get('name', iso)}: {'allowed' if ok else 'NOT allowed'}")
            if not ok:
                upd = c.post("https://voice.twilio.com/v1/DialingPermissions/BulkCountryUpdates", data={
                    "UpdateRequest": json.dumps([{"iso_code": iso, "low_risk_numbers_enabled": "true",
                                                  "high_risk_special_numbers_enabled": "false",
                                                  "high_risk_tollfraud_numbers_enabled": "false"}])})
                print("Enabled voice calls to India." if upd.status_code < 300 else
                      f"Could not enable India automatically ({upd.status_code}): enable it in Console > Voice > Settings > Geo permissions.")
        else:
            print(f"Could not read voice geo permissions ({r.status_code}); check Console > Voice > Settings > Geo permissions.")
        if chosen.startswith("+91") and to.startswith("+91"):
            print("WARNING: your Twilio number is Indian (+91). Twilio's India rules: calls to India must come from an "
                  "international (non-Indian) number, and +91 -> +91 calls are blocked. Use a non-Indian Twilio number.")
    if a.get("type") == "Trial":
        print("NOTE: trial account. Trials can only call verified numbers, and may not allow custom call scripts.")
    print("Done. Restart the backend, then use 'Test phone call' on the specialist page.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
