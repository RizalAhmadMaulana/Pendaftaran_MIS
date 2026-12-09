import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote


def generate_totp_secret(length_bytes=20):
    """Menghasilkan secret Base32 acak untuk aplikasi Authenticator (TOTP RFC 6238)."""
    return base64.b32encode(secrets.token_bytes(length_bytes)).decode('ascii').rstrip('=')


def _normalize_base32(secret):
    clean = (secret or '').strip().replace(' ', '').upper()
    if not clean:
        return b''
    padding = (-len(clean)) % 8
    return base64.b32decode(clean + ('=' * padding), casefold=True)


def generate_totp_code(secret, for_time=None, interval=30, digits=6):
    """Menghitung kode TOTP 6-digit standar HMAC-SHA1 sesuai RFC 6238."""
    key = _normalize_base32(secret)
    if not key:
        return ''
    timestamp = int(time.time() if for_time is None else for_time)
    counter = timestamp // interval
    msg = struct.pack('>Q', counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = struct.unpack('>I', digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(code_int % (10 ** digits)).zfill(digits)


def verify_totp_code(secret, code, window=1, interval=30, digits=6, for_time=None):
    """Memverifikasi kode OTP 6-digit dengan toleransi +-window langkah waktu (30 detik)."""
    clean_code = str(code or '').strip().replace(' ', '')
    if not clean_code.isdigit() or len(clean_code) != digits:
        return False
    base_ts = int(time.time() if for_time is None else for_time)
    for step in range(-window, window + 1):
        candidate = generate_totp_code(secret, for_time=base_ts + (step * interval), interval=interval, digits=digits)
        if candidate and hmac.compare_digest(candidate, clean_code):
            return True
    return False


def get_totp_provisioning_uri(secret, account_name="admin_ppdb", issuer="PPDB_MIS_BRIAPI"):
    """Membentuk URI otpauth:// untuk dipindai di Google Authenticator / Authy."""
    clean_secret = (secret or '').strip().replace(' ', '').upper()
    label = quote(f"{issuer}:{account_name}")
    return f"otpauth://totp/{label}?secret={clean_secret}&issuer={quote(issuer)}&digits=6&period=30"
