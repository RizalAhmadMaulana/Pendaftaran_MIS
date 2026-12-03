import base64
import hashlib
import hmac
import json
import os
import secrets
from datetime import datetime, timezone
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

client_id = os.getenv("BRI_CLIENT_ID", "").strip()
client_secret = os.getenv("BRI_CLIENT_SECRET", "").strip()
merchant_id = os.getenv("BRI_MERCHANT_ID", "").strip()
terminal_id = os.getenv("BRI_TERMINAL_ID", "").strip()
channel_id = os.getenv("BRI_CHANNEL_ID", "95221").strip()
token = os.getenv("BRI_ACCESS_TOKEN_TEST", "").strip() or input("Masukkan Access Token B2B dari Postman: ").strip()

if not client_id or not client_secret or not merchant_id or not terminal_id:
    raise SystemExit("Pastikan BRI_CLIENT_ID, BRI_CLIENT_SECRET, BRI_MERCHANT_ID, dan BRI_TERMINAL_ID sudah diset di Backend/.env")

method = "POST"
endpoint_path = "/snap/v1.1/qr/qr-mpm-generate"
timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
external_id = str(10**12 + secrets.randbelow(9 * 10**12))

payload_dict = {
    "partnerReferenceNo": external_id,
    "amount": {"value": "250158.00", "currency": "IDR"},
    "merchantId": merchant_id,
    "terminalId": terminal_id,
}

payload_str = json.dumps(payload_dict, separators=(",", ":"))
body_hash = hashlib.sha256(payload_str.encode("utf-8")).hexdigest().lower()
string_to_sign = f"{method}:{endpoint_path}:{token}:{body_hash}:{timestamp}"
signature = hmac.new(client_secret.encode("utf-8"), string_to_sign.encode("utf-8"), hashlib.sha512).digest()
x_signature = base64.b64encode(signature).decode("utf-8")

print("\n=== COPY PASTE KE POSTMAN UNTUK TAHAP 2 ===")
print(f"URL: https://sandbox.partner.api.bri.co.id{endpoint_path}")
print(f"Authorization : Bearer {token}")
print(f"X-TIMESTAMP   : {timestamp}")
print(f"X-SIGNATURE   : {x_signature}")
print(f"X-PARTNER-ID  : {client_id}")
print(f"CHANNEL-ID    : {channel_id}")
print(f"X-EXTERNAL-ID : {external_id}")
print("Content-Type  : application/json")
print(f"BODY          : {payload_str}")
print("============================================\n")
