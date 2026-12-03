import base64
import os
from datetime import datetime, timezone
from pathlib import Path
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

client_id = os.getenv("BRI_CLIENT_ID", "").strip()
private_key_path = Path(os.getenv("BRI_PRIVATE_KEY_PATH", "private_key.pem"))
if not private_key_path.is_absolute():
    private_key_path = BASE_DIR / private_key_path

if not client_id or not private_key_path.exists():
    raise SystemExit("Pastikan BRI_CLIENT_ID dan file private_key.pem sudah diset di Backend/.env")

timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

with open(private_key_path, "rb") as f:
    private_key = load_pem_private_key(f.read(), password=None)

string_to_sign = f"{client_id}|{timestamp}"
signature = private_key.sign(string_to_sign.encode("utf-8"), padding.PKCS1v15(), hashes.SHA256())
x_signature = base64.b64encode(signature).decode("utf-8")

print("\n=== COPY PASTE KE HEADERS POSTMAN ===")
print(f"X-CLIENT-KEY : {client_id}")
print(f"X-TIMESTAMP  : {timestamp}")
print(f"X-SIGNATURE  : {x_signature}")
print("=====================================\n")
