import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import textwrap
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.serialization import load_pem_private_key, load_pem_public_key
from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from .models import PengaturanSistem, TagihanPendaftaran, PaymentTransactionLog

logger = logging.getLogger('bri_api')
WIB_TZ = ZoneInfo('Asia/Jakarta')


def _read_pem_from_path(raw_path):
    if not raw_path:
        return ''
    p = Path(raw_path.strip())
    if not p.is_absolute():
        candidate_base = Path(settings.BASE_DIR) / p
        if candidate_base.exists() and candidate_base.is_file():
            return candidate_base.read_text(encoding='utf-8').strip()
        # Fallback aman antara Backend/ dan parent root bila lokasi file .pem berbeda di lokal vs VPS
        for alt in (Path(settings.BASE_DIR) / p.name, Path(settings.BASE_DIR).parent / p.name):
            if alt.exists() and alt.is_file():
                return alt.read_text(encoding='utf-8').strip()
        return ''
    if p.exists() and p.is_file():
        return p.read_text(encoding='utf-8').strip()
    return ''


def get_bri_config_dict():
    """
    Mengambil konfigurasi BRI SNAP secara aman.
    Prioritas 1: Environment Variables (.env).
    Prioritas 2: Record PengaturanSistem di database admin.
    """
    db_cfg = PengaturanSistem.objects.first()

    is_prod_env = os.getenv('BRI_IS_PRODUCTION')
    if is_prod_env is not None:
        is_production = is_prod_env.strip().lower() in ('1', 'true', 'yes', 'on')
    else:
        is_production = bool(db_cfg.is_production) if db_cfg else False

    client_id = (os.getenv('BRI_CLIENT_ID') or (db_cfg.bri_client_id if db_cfg else '') or '').strip()
    client_secret = (os.getenv('BRI_CLIENT_SECRET') or (db_cfg.bri_client_secret if db_cfg else '') or '').strip()
    partner_id = (os.getenv('BRI_PARTNER_ID') or (db_cfg.partner_id if db_cfg else '') or client_id).strip()
    channel_id = (os.getenv('BRI_CHANNEL_ID') or (db_cfg.channel_id if db_cfg else '') or '95221').strip()
    merchant_id = (os.getenv('BRI_MERCHANT_ID') or (db_cfg.merchant_id if db_cfg else '') or '').strip()
    terminal_id = (os.getenv('BRI_TERMINAL_ID') or (db_cfg.terminal_id if db_cfg else '') or '').strip()
    briva_institution_code = (
        os.getenv('BRI_BRIVA_INSTITUTION_CODE')
        or (db_cfg.briva_institution_code if db_cfg else '')
        or ''
    ).strip()
    briva_no = (os.getenv('BRI_BRIVA_NO') or (db_cfg.briva_no if db_cfg else '') or '').strip()

    private_key = (
        _read_pem_from_path(os.getenv('BRI_PRIVATE_KEY_PATH', ''))
        or (os.getenv('BRI_PRIVATE_KEY') or '').replace('\\n', '\n').strip()
        or ((db_cfg.private_key or '').strip() if db_cfg else '')
    )
    bank_public_key = (
        _read_pem_from_path(os.getenv('BRI_BANK_PUBLIC_KEY_PATH', ''))
        or (os.getenv('BRI_BANK_PUBLIC_KEY') or '').replace('\\n', '\n').strip()
        or ((db_cfg.bri_public_key or '').strip() if db_cfg else '')
    )

    base_url = "https://partner.api.bri.co.id" if is_production else "https://sandbox.partner.api.bri.co.id"

    return {
        'is_production': is_production,
        'base_url': base_url,
        'client_id': client_id,
        'client_secret': client_secret,
        'partner_id': partner_id,
        'channel_id': channel_id,
        'merchant_id': merchant_id,
        'terminal_id': terminal_id,
        'briva_institution_code': briva_institution_code,
        'briva_no': briva_no,
        'private_key': private_key,
        'bank_public_key': bank_public_key,
    }


def get_snap_timestamp(dt=None):
    """
    Format standar SNAP BI Indonesia (ISO-8601 WIB): YYYY-MM-DDTHH:MM:SS+07:00
    """
    now_wib = dt.astimezone(WIB_TZ) if dt else datetime.now(WIB_TZ)
    return now_wib.strftime('%Y-%m-%dT%H:%M:%S+07:00')


def generate_external_id(max_length=36):
    """
    SNAP BI mensyaratkan X-EXTERNAL-ID unik per hari dan bersifat numerik.
    - QRIS MPM mengizinkan maks 36 digit.
    - BRIVA WS SNAP BI membatasi maks 9 digit (`max_length=9`).
    """
    now_wib = datetime.now(WIB_TZ)
    if max_length <= 9:
        seconds_today = now_wib.hour * 3600 + now_wib.minute * 60 + now_wib.second
        rand_part = f"{secrets.randbelow(10000):04d}"
        return f"{seconds_today:05d}{rand_part}"[:max_length]
    ts_part = now_wib.strftime('%Y%m%d%H%M%S')
    rand_part = f"{secrets.randbelow(10**8):08d}"
    return f"{ts_part}{rand_part}"[:max_length]


def generate_partner_reference_no(tagihan, prefix="MIS"):
    """
    Referensi transaksi unik per percobaan generate QRIS / BRIVA.
    """
    ts_part = datetime.now(WIB_TZ).strftime('%Y%m%d%H%M%S')
    rand_part = f"{secrets.randbelow(10000):04d}"
    return f"{prefix}{tagihan.id}{ts_part}{rand_part}"[:36]


def sanitize_pem(raw_key, header_label="PRIVATE KEY"):
    if not raw_key:
        return None
    key_str = raw_key.strip()
    begin_tag = f"-----BEGIN {header_label}-----"
    end_tag = f"-----END {header_label}-----"
    # Pertahankan RSA PRIVATE KEY header jika memakai format PKCS1
    if f"BEGIN RSA {header_label}" in key_str:
        begin_tag = f"-----BEGIN RSA {header_label}-----"
        end_tag = f"-----END RSA {header_label}-----"
    key_str = key_str.replace(begin_tag, "").replace(end_tag, "")
    key_str = key_str.replace("\n", "").replace("\r", "").replace(" ", "")
    formatted_key = "\n".join(textwrap.wrap(key_str, 64))
    return f"{begin_tag}\n{formatted_key}\n{end_tag}"


def generate_rsa_signature(client_id, timestamp, private_key_pem):
    try:
        string_to_sign = f"{client_id}|{timestamp}"
        clean_pem = sanitize_pem(private_key_pem, "PRIVATE KEY")
        if not clean_pem:
            return None
        private_key = load_pem_private_key(clean_pem.encode('utf-8'), password=None)
        signature = private_key.sign(
            string_to_sign.encode('utf-8'),
            padding.PKCS1v15(),
            hashes.SHA256()
        )
        return base64.b64encode(signature).decode('utf-8')
    except Exception as exc:
        logger.error("Gagal membuat RSA Signature SNAP: %s", exc)
        return None


def generate_hmac_signature(method, endpoint_url, token, body_str, timestamp, client_secret):
    body_hash = hashlib.sha256((body_str or '').encode('utf-8')).hexdigest().lower()
    string_to_sign = f"{method.upper()}:{endpoint_url}:{token}:{body_hash}:{timestamp}"
    signature = hmac.new(
        client_secret.encode('utf-8'),
        string_to_sign.encode('utf-8'),
        hashlib.sha512
    ).digest()
    return base64.b64encode(signature).decode('utf-8')


def _log_bri_tx(tagihan, provider, action, external_id="", partner_ref="", bri_ref="", http_status=None, response_code="", req_payload=None, res_payload=None, is_success=False, error_msg=""):
    try:
        PaymentTransactionLog.objects.create(
            tagihan=tagihan,
            provider=provider,
            action=action,
            external_id=external_id or "",
            partner_reference_no=partner_ref or "",
            bri_reference_no=bri_ref or "",
            http_status=http_status,
            response_code=str(response_code or ""),
            request_payload=req_payload or {},
            response_payload=res_payload or {},
            is_success=is_success,
            error_message=str(error_msg or "")[:1000],
        )
    except Exception as exc:
        logger.warning("Gagal mencatat PaymentTransactionLog: %s", exc)


def get_b2b_snap_token(force_refresh=False):
    cfg = get_bri_config_dict()
    if not cfg['client_id'] or not cfg['private_key']:
        logger.warning("Kredensial BRI_CLIENT_ID atau BRI_PRIVATE_KEY belum dikonfigurasi.")
        return None

    cache_key = f"bri_snap_b2b_token_{'prod' if cfg['is_production'] else 'sb'}_{cfg['client_id']}"
    if not force_refresh:
        cached_token = cache.get(cache_key)
        if cached_token:
            return cached_token

    endpoint_path = "/snap/v1.0/access-token/b2b"
    url = f"{cfg['base_url']}{endpoint_path}"
    timestamp = get_snap_timestamp()
    signature = generate_rsa_signature(cfg['client_id'], timestamp, cfg['private_key'])
    if not signature:
        return None

    headers = {
        'X-SIGNATURE': signature,
        'X-CLIENT-KEY': cfg['client_id'],
        'X-TIMESTAMP': timestamp,
        'Content-Type': 'application/json',
    }
    payload = {"grantType": "client_credentials"}

    try:
        response = requests.post(url, headers=headers, json=payload, timeout=12)
        data = response.json() if response.content else {}
        if response.status_code == 200 and data.get('accessToken'):
            token = data['accessToken']
            try:
                expires_in = int(data.get('expiresIn', 900))
            except (TypeError, ValueError):
                expires_in = 900
            cache.set(cache_key, token, timeout=max(60, min(expires_in - 60, 780)))
            _log_bri_tx(
                None, "BRI_SNAP", "TOKEN_B2B",
                http_status=response.status_code,
                response_code=data.get('responseCode', '2007300'),
                req_payload={"grantType": "client_credentials"},
                res_payload={"tokenType": data.get('tokenType'), "expiresIn": expires_in},
                is_success=True,
            )
            return token

        _log_bri_tx(
            None, "BRI_SNAP", "TOKEN_B2B",
            http_status=response.status_code,
            response_code=data.get('responseCode', ''),
            req_payload={"grantType": "client_credentials"},
            res_payload=data if isinstance(data, dict) else {"raw": response.text[:300]},
            is_success=False,
            error_msg=data.get('responseMessage', response.text[:300]),
        )
        return None
    except Exception as exc:
        logger.error("Exception Get Token B2B BRI: %s", exc)
        _log_bri_tx(None, "BRI_SNAP", "TOKEN_B2B", is_success=False, error_msg=str(exc))
        return None


def _build_snap_service_headers(cfg, token, method, endpoint_path, body_str, external_id):
    timestamp = get_snap_timestamp()
    signature = generate_hmac_signature(
        method, endpoint_path, token, body_str, timestamp, cfg['client_secret']
    )
    return {
        'Authorization': f'Bearer {token}',
        'X-TIMESTAMP': timestamp,
        'X-SIGNATURE': signature,
        'Content-Type': 'application/json',
        'X-PARTNER-ID': cfg['partner_id'],
        'CHANNEL-ID': cfg['channel_id'],
        'X-EXTERNAL-ID': external_id,
    }


def _is_sandbox_fallback_enabled(cfg):
    """
    Fallback simulasi lokal HANYA dapat aktif jika:
    1. BRI_IS_PRODUCTION=False,
    2. Django dalam mode DEBUG=True, dan
    3. BRI_SANDBOX_FALLBACK_GENERATE=True di .env.
    Tidak pernah aktif di Production.
    """
    if cfg.get('is_production') or not getattr(settings, 'DEBUG', False):
        return False
    return os.getenv('BRI_SANDBOX_FALLBACK_GENERATE', 'False').strip().lower() in ('1', 'true', 'yes', 'on')


def _build_sandbox_fallback_qris(partner_ref, amount_int):
    """Membuat payload QRIS dummy berformat EMVCo untuk simulasi UI Sandbox lokal saat firewall/kredensial BRI belum aktif."""
    amt_str = str(max(1, int(amount_int)))
    return (
        f"00020101021226580014ID.CO.BRI.WWW011893600002000071000109260208SANDBOX0303UMI"
        f"52048299530336054{len(amt_str):02d}{amt_str}5802ID5922YAYASAN MENTARI KARYA6006KLATEN"
        f"62240520{partner_ref[:20]}6304SANDBOX"
    )


def _send_snap_request(cfg, token, method, endpoint_path, payload_dict, max_external_id_len=36):
    """
    Helper tunggal untuk mengirim request layanan BRI SNAP (POST/PUT/DELETE) dengan HMAC-SHA512,
    serta retry otomatis 1x bila access token B2B ditolak (HTTP 401).
    """
    http_method = method.upper()
    url = f"{cfg['base_url']}{endpoint_path}"
    payload_str = json.dumps(payload_dict, separators=(',', ':')) if payload_dict is not None else ''
    external_id = generate_external_id(max_length=max_external_id_len)
    headers = _build_snap_service_headers(cfg, token, http_method, endpoint_path, payload_str, external_id)
    response = requests.request(http_method, url, headers=headers, data=payload_str, timeout=15)
    if response.status_code == 401:
        refreshed = get_b2b_snap_token(force_refresh=True)
        if refreshed:
            external_id = generate_external_id(max_length=max_external_id_len)
            headers = _build_snap_service_headers(cfg, refreshed, http_method, endpoint_path, payload_str, external_id)
            response = requests.request(http_method, url, headers=headers, data=payload_str, timeout=15)
    try:
        data = response.json() if response.content else {}
    except ValueError:
        data = {"raw": response.text[:300]}
    return response, data, external_id


def _post_snap_service(cfg, token, endpoint_path, payload_dict, max_external_id_len=36):
    """Wrapper kompatibilitas POST untuk layanan BRI SNAP."""
    return _send_snap_request(cfg, token, "POST", endpoint_path, payload_dict, max_external_id_len=max_external_id_len)


def _activate_sandbox_qris(tagihan, partner_ref, expires_wib, payload_dict, external_id="", http_status=200, err_msg=""):
    """Menyimpan QRIS simulasi Sandbox lokal ke TagihanPendaftaran & mencatat PaymentTransactionLog."""
    fallback_qr = _build_sandbox_fallback_qris(partner_ref, tagihan.total_tagihan)
    bri_ref = f"SB{partner_ref}"[:36]
    tagihan.metode_pembayaran = 'QRIS'
    tagihan.partner_reference_no = partner_ref
    tagihan.bri_reference_no = bri_ref
    tagihan.qris_string = fallback_qr
    tagihan.qris_expired_at = expires_wib
    tagihan.save(update_fields=[
        'metode_pembayaran', 'partner_reference_no', 'bri_reference_no',
        'qris_string', 'qris_expired_at', 'updated_at'
    ])
    _log_bri_tx(
        tagihan, "BRI_SNAP_QRIS", "QRIS_SANDBOX_FALLBACK",
        external_id=external_id, partner_ref=partner_ref, bri_ref=bri_ref,
        http_status=http_status, response_code="SANDBOX",
        req_payload=payload_dict,
        res_payload={"mode": "sandbox_fallback", "upstream_error": err_msg},
        is_success=True,
    )
    return {
        "success": True,
        "qrContent": fallback_qr,
        "partnerReferenceNo": partner_ref,
        "referenceNo": bri_ref,
        "sandboxFallback": True,
    }


def generate_qris_dynamic(tagihan):
    """
    Membuat QRIS MPM Dinamis resmi melalui BRI SNAP (`/snap/v1.1/qr/qr-mpm-generate`).
    Mengembalikan dict hasil `{success, qrContent, partnerReferenceNo, referenceNo, message}`.
    """
    cfg = get_bri_config_dict()
    if not cfg['merchant_id'] or not cfg['terminal_id'] or not cfg['client_secret']:
        return {"success": False, "message": "Kredensial Merchant/Terminal/Secret BRI belum dikonfigurasi."}

    endpoint_path = "/snap/v1.1/qr/qr-mpm-generate"
    partner_ref = generate_partner_reference_no(tagihan, prefix="QRIS")
    external_id = ""
    expires_wib = datetime.now(WIB_TZ) + timedelta(hours=24)

    payload_dict = {
        "partnerReferenceNo": partner_ref,
        "amount": {
            "value": f"{float(tagihan.total_tagihan):.2f}",
            "currency": "IDR",
        },
        "merchantId": cfg['merchant_id'],
        "terminalId": cfg['terminal_id'],
    }
    if os.getenv('BRI_QRIS_SEND_VALIDITY_PERIOD', 'False').strip().lower() in ('1', 'true', 'yes', 'on'):
        payload_dict["validityPeriod"] = get_snap_timestamp(expires_wib)

    token = get_b2b_snap_token()
    if not token:
        if _is_sandbox_fallback_enabled(cfg):
            return _activate_sandbox_qris(tagihan, partner_ref, expires_wib, payload_dict, err_msg="Token B2B tidak tersedia")
        return {"success": False, "message": "Gagal mendapatkan Access Token B2B BRI."}

    try:
        response, data, external_id = _send_snap_request(cfg, token, "POST", endpoint_path, payload_dict, max_external_id_len=36)
        resp_code = str(data.get('responseCode') or '')

        if response.status_code == 200 and resp_code.startswith('200') and data.get('qrContent'):
            bri_ref = str(data.get('referenceNo') or '')
            tagihan.metode_pembayaran = 'QRIS'
            tagihan.partner_reference_no = partner_ref
            tagihan.bri_reference_no = bri_ref
            tagihan.qris_string = data.get('qrContent')
            tagihan.qris_expired_at = expires_wib
            tagihan.save(update_fields=[
                'metode_pembayaran', 'partner_reference_no', 'bri_reference_no',
                'qris_string', 'qris_expired_at', 'updated_at'
            ])
            _log_bri_tx(
                tagihan, "BRI_SNAP_QRIS", "QRIS_GENERATE",
                external_id=external_id, partner_ref=partner_ref, bri_ref=bri_ref,
                http_status=response.status_code, response_code=resp_code,
                req_payload=payload_dict, res_payload=data, is_success=True,
            )
            return {
                "success": True,
                "qrContent": tagihan.qris_string,
                "partnerReferenceNo": partner_ref,
                "referenceNo": bri_ref,
            }

        err_msg = data.get('responseMessage') or response.text[:300]
        _log_bri_tx(
            tagihan, "BRI_SNAP_QRIS", "QRIS_GENERATE",
            external_id=external_id, partner_ref=partner_ref,
            http_status=response.status_code, response_code=resp_code,
            req_payload={
                **payload_dict,
                "_headers": {"X-PARTNER-ID": cfg['partner_id'], "CHANNEL-ID": cfg['channel_id'], "X-EXTERNAL-ID": external_id},
            },
            res_payload=data if isinstance(data, dict) else {"raw": response.text[:300]},
            is_success=False, error_msg=err_msg,
        )
        if _is_sandbox_fallback_enabled(cfg):
            return _activate_sandbox_qris(
                tagihan, partner_ref, expires_wib, payload_dict,
                external_id=external_id, http_status=response.status_code, err_msg=err_msg,
            )
        return {"success": False, "message": f"BRI SNAP ({resp_code or response.status_code}): {err_msg}"}
    except Exception as exc:
        logger.error("Error Hit API QRIS BRI: %s", exc)
        _log_bri_tx(
            tagihan, "BRI_SNAP_QRIS", "QRIS_GENERATE",
            external_id=external_id, partner_ref=partner_ref,
            req_payload=payload_dict, is_success=False, error_msg=str(exc),
        )
        if _is_sandbox_fallback_enabled(cfg):
            return _activate_sandbox_qris(
                tagihan, partner_ref, expires_wib, payload_dict,
                external_id=external_id, err_msg=str(exc),
            )
        return {"success": False, "message": "Koneksi ke gateway BRI timeout atau terputus."}


def generate_qris_string(total_amount, no_registrasi):
    """Wrapper kompatibilitas untuk memanggil generate_qris_dynamic bila tagihan sudah ada."""
    tagihan = TagihanPendaftaran.objects.filter(pendaftar__no_registrasi=no_registrasi).first()
    if not tagihan:
        return None
    res = generate_qris_dynamic(tagihan)
    return res.get("qrContent") if res.get("success") else None


def mark_tagihan_paid(tagihan_id, metode="QRIS", bri_ref="", paid_amount=None):
    """
    Menandai tagihan & pendaftar LUNAS secara atomik & idempoten dengan validasi nominal.
    """
    with transaction.atomic():
        tagihan = TagihanPendaftaran.objects.select_for_update().select_related('pendaftar').get(pk=tagihan_id)
        if tagihan.status in ('PAID', 'LUNAS'):
            return tagihan, True  # Idempotent: callback ulang tetap aman

        if paid_amount is not None:
            try:
                if float(paid_amount) < float(tagihan.total_tagihan):
                    logger.warning(
                        "Nominal bayar kurang untuk %s: dibayar=%s tagihan=%s",
                        tagihan.pendaftar.no_registrasi, paid_amount, tagihan.total_tagihan
                    )
                    return tagihan, False
            except (TypeError, ValueError):
                return tagihan, False

        tagihan.status = 'PAID'
        tagihan.metode_pembayaran = metode or tagihan.metode_pembayaran
        if bri_ref:
            tagihan.bri_reference_no = bri_ref
        if not tagihan.paid_at:
            tagihan.paid_at = timezone.now()
        tagihan.save(update_fields=['status', 'metode_pembayaran', 'bri_reference_no', 'paid_at', 'updated_at'])

        pendaftar = tagihan.pendaftar
        pendaftar.status_pembayaran = 'LUNAS'
        pendaftar.save(update_fields=['status_pembayaran'])
        return tagihan, True


def query_qris_status(tagihan):
    """
    Mengecek status pembayaran QRIS langsung ke server BRI SNAP v1.1 (`/snap/v1.1/qr/qr-mpm-query`).
    TIDAK PERNAH mengembalikan True secara simulasi.
    """
    if tagihan.status in ('PAID', 'LUNAS'):
        return {"paid": True, "message": "Tagihan sudah berstatus LUNAS."}

    if not tagihan.partner_reference_no and not tagihan.bri_reference_no:
        return {"paid": False, "message": "Belum ada referensi transaksi QRIS BRI pada tagihan ini."}

    cfg = get_bri_config_dict()
    token = get_b2b_snap_token()
    if not token:
        return {"paid": False, "message": "Gagal terhubung ke server otentikasi BRI SNAP."}

    endpoint_path = "/snap/v1.1/qr/qr-mpm-query"
    external_id = ""
    original_ref = tagihan.bri_reference_no or tagihan.partner_reference_no

    payload_dict = {
        "originalReferenceNo": original_ref,
        "serviceCode": "47",
        "additionalInfo": {
            "terminalId": cfg['terminal_id'],
        },
    }

    try:
        response, data, external_id = _send_snap_request(cfg, token, "POST", endpoint_path, payload_dict, max_external_id_len=36)
        resp_code = str(data.get('responseCode') or '')
        tx_status = str(data.get('latestTransactionStatus') or '').strip()
        status_desc = str(data.get('transactionStatusDesc') or '').lower()

        is_paid = (
            response.status_code == 200
            and resp_code.startswith('200')
            and (tx_status == '00' or 'success' in status_desc or 'paid' in status_desc)
        )

        returned_ref = str(data.get('originalReferenceNo') or data.get('referenceNo') or tagihan.bri_reference_no)
        _log_bri_tx(
            tagihan, "BRI_SNAP_QRIS", "QRIS_QUERY",
            external_id=external_id,
            partner_ref=tagihan.partner_reference_no,
            bri_ref=returned_ref,
            http_status=response.status_code,
            response_code=resp_code,
            req_payload=payload_dict,
            res_payload=data if isinstance(data, dict) else {"raw": response.text[:300]},
            is_success=is_paid,
            error_msg="" if is_paid else (data.get('responseMessage') or status_desc or "Belum dibayar"),
        )

        if is_paid:
            amt_val = (data.get('amount') or {}).get('value') if isinstance(data.get('amount'), dict) else None
            _, ok = mark_tagihan_paid(
                tagihan.id,
                metode='QRIS',
                bri_ref=returned_ref,
                paid_amount=amt_val,
            )
            if ok:
                return {"paid": True, "message": "Pembayaran QRIS terverifikasi LUNAS dari BRI."}
            return {"paid": False, "message": "Nominal pembayaran tidak sesuai dengan total tagihan."}

        return {
            "paid": False,
            "message": data.get('transactionStatusDesc') or data.get('responseMessage') or "Pembayaran QRIS belum masuk ke BRI.",
        }
    except Exception as exc:
        logger.error("Error Query Status QRIS BRI: %s", exc)
        _log_bri_tx(
            tagihan, "BRI_SNAP_QRIS", "QRIS_QUERY",
            external_id=external_id, partner_ref=tagihan.partner_reference_no,
            is_success=False, error_msg=str(exc),
        )
        return {"paid": False, "message": "Gagal mengecek status pembayaran ke gateway BRI."}


def _build_briva_identifiers(cfg, tagihan, force_new_customer=False):
    """Membentuk partnerServiceId (8 char left-pad space), customerNo, dan virtualAccountNo sesuai SNAP BI BRI."""
    inst_clean = (cfg.get('briva_institution_code') or cfg.get('briva_no') or '').strip()
    prefix_clean = (cfg.get('briva_no') or inst_clean).strip()
    partner_service_id = inst_clean.rjust(8, ' ')
    numeric_reg = "".join(filter(str.isdigit, tagihan.pendaftar.no_registrasi))[-12:].rjust(12, '0')
    stored_va = str(tagihan.briva_no or '').strip()

    if not force_new_customer and inst_clean and stored_va.startswith(inst_clean):
        customer_no = stored_va[len(inst_clean):] or numeric_reg
    elif not force_new_customer and prefix_clean and stored_va.startswith(prefix_clean):
        customer_no = stored_va[len(prefix_clean):] or numeric_reg
    else:
        customer_no = numeric_reg

    va_snap = f"{partner_service_id}{customer_no}"
    va_display = f"{prefix_clean}{customer_no}"
    return inst_clean, partner_service_id, customer_no, va_snap, va_display


def _activate_sandbox_briva(tagihan, va_display, trx_id, expires_wib, payload_dict, external_id="", http_status=200, err_msg=""):
    """Menyimpan nomor BRIVA simulasi Sandbox lokal ke TagihanPendaftaran & mencatat PaymentTransactionLog."""
    tagihan.metode_pembayaran = 'BRIVA'
    tagihan.partner_reference_no = trx_id
    tagihan.briva_no = va_display.strip()
    tagihan.briva_expired_at = expires_wib
    tagihan.save(update_fields=[
        'metode_pembayaran', 'partner_reference_no', 'briva_no', 'briva_expired_at', 'updated_at'
    ])
    _log_bri_tx(
        tagihan, "BRI_SNAP_BRIVA", "BRIVA_SANDBOX_FALLBACK",
        external_id=external_id, partner_ref=trx_id,
        http_status=http_status, response_code="SANDBOX",
        req_payload=payload_dict,
        res_payload={"mode": "sandbox_fallback", "virtualAccountNo": tagihan.briva_no, "upstream_error": err_msg},
        is_success=True,
    )
    return {"success": True, "brivaNo": tagihan.briva_no, "trxId": trx_id, "sandboxFallback": True}


def create_briva(tagihan):
    """
    Membuat Virtual Account BRIVA dinamis via BRI SNAP (`/snap/v1.0/transfer-va/create-va`).
    Membutuhkan BRI_BRIVA_INSTITUTION_CODE & BRI_BRIVA_NO di .env / PengaturanSistem.
    """
    cfg = get_bri_config_dict()
    if not cfg['briva_institution_code'] or not cfg['briva_no'] or not cfg['client_secret']:
        return {
            "success": False,
            "message": "Konfigurasi BRIVA (BRI_BRIVA_INSTITUTION_CODE / BRI_BRIVA_NO) belum diaktifkan dari pihak BRI.",
        }

    endpoint_path = "/snap/v1.0/transfer-va/create-va"
    external_id = ""
    _, partner_service_id, customer_no, va_snap, va_display = _build_briva_identifiers(cfg, tagihan, force_new_customer=True)
    trx_id = generate_partner_reference_no(tagihan, prefix="VA")
    expires_wib = datetime.now(WIB_TZ) + timedelta(hours=48)

    payload_dict = {
        "partnerServiceId": partner_service_id,
        "customerNo": customer_no,
        "virtualAccountNo": va_snap,
        "virtualAccountName": tagihan.pendaftar.nama_lengkap[:40],
        "totalAmount": {
            "value": f"{float(tagihan.total_tagihan):.2f}",
            "currency": "IDR",
        },
        "expiredDate": get_snap_timestamp(expires_wib),
        "trxId": trx_id,
        "additionalInfo": {
            "description": f"PPDB MIS {tagihan.pendaftar.no_registrasi}"[:40]
        },
    }

    token = get_b2b_snap_token()
    if not token:
        if _is_sandbox_fallback_enabled(cfg):
            return _activate_sandbox_briva(tagihan, va_display, trx_id, expires_wib, payload_dict, err_msg="Token B2B tidak tersedia")
        return {"success": False, "message": "Gagal mendapatkan Access Token B2B BRI."}

    try:
        response, data, external_id = _send_snap_request(cfg, token, "POST", endpoint_path, payload_dict, max_external_id_len=9)
        resp_code = str(data.get('responseCode') or '')

        if response.status_code == 200 and resp_code.startswith('200'):
            va_data = data.get('virtualAccountData') or {}
            returned_va = str(va_data.get('virtualAccountNo') or va_display).strip()
            tagihan.metode_pembayaran = 'BRIVA'
            tagihan.partner_reference_no = trx_id
            tagihan.briva_no = returned_va
            tagihan.briva_expired_at = expires_wib
            tagihan.save(update_fields=[
                'metode_pembayaran', 'partner_reference_no', 'briva_no', 'briva_expired_at', 'updated_at'
            ])
            _log_bri_tx(
                tagihan, "BRI_SNAP_BRIVA", "BRIVA_CREATE",
                external_id=external_id, partner_ref=trx_id,
                http_status=response.status_code, response_code=resp_code,
                req_payload=payload_dict, res_payload=data, is_success=True,
            )
            return {"success": True, "brivaNo": returned_va, "trxId": trx_id}

        err_msg = data.get('responseMessage') or response.text[:300]
        _log_bri_tx(
            tagihan, "BRI_SNAP_BRIVA", "BRIVA_CREATE",
            external_id=external_id, partner_ref=trx_id,
            http_status=response.status_code, response_code=resp_code,
            req_payload={
                **payload_dict,
                "_headers": {"X-PARTNER-ID": cfg['partner_id'], "CHANNEL-ID": cfg['channel_id'], "X-EXTERNAL-ID": external_id},
            },
            res_payload=data if isinstance(data, dict) else {"raw": response.text[:300]},
            is_success=False, error_msg=err_msg,
        )
        # Jika VA sudah terdaftar sebelumnya di BRI (4092701 Conflict), perbarui VA yang ada via PUT update-va
        if resp_code == '4092701' or response.status_code == 409:
            tagihan.metode_pembayaran = 'BRIVA'
            tagihan.briva_no = tagihan.briva_no or va_display.strip()
            tagihan.save(update_fields=['metode_pembayaran', 'briva_no', 'updated_at'])
            upd_res = update_briva(tagihan)
            if upd_res.get('success'):
                return {
                    "success": True,
                    "brivaNo": upd_res.get('brivaNo') or tagihan.briva_no,
                    "trxId": upd_res.get('trxId') or trx_id,
                    "updatedExisting": True,
                }
        if _is_sandbox_fallback_enabled(cfg):
            return _activate_sandbox_briva(
                tagihan, va_display, trx_id, expires_wib, payload_dict,
                external_id=external_id, http_status=response.status_code, err_msg=err_msg,
            )
        return {"success": False, "message": f"BRIVA SNAP ({resp_code or response.status_code}): {err_msg}"}
    except Exception as exc:
        logger.error("Error Create BRIVA BRI: %s", exc)
        _log_bri_tx(
            tagihan, "BRI_SNAP_BRIVA", "BRIVA_CREATE",
            external_id=external_id, partner_ref=trx_id,
            req_payload=payload_dict, is_success=False, error_msg=str(exc),
        )
        if _is_sandbox_fallback_enabled(cfg):
            return _activate_sandbox_briva(
                tagihan, va_display, trx_id, expires_wib, payload_dict,
                external_id=external_id, err_msg=str(exc),
            )
        return {"success": False, "message": "Koneksi ke layanan BRIVA BRI timeout atau terputus."}


def update_briva(tagihan):
    """
    Memperbarui detail tagihan BRIVA yang sudah dibuat via `PUT /snap/v1.0/transfer-va/update-va`
    (misal setelah penerapan/penghapusan voucher diskon).
    """
    cfg = get_bri_config_dict()
    if not cfg['briva_institution_code'] or not cfg['client_secret']:
        return {"success": False, "message": "Konfigurasi BRIVA belum tersedia."}

    token = get_b2b_snap_token()
    if not token:
        return {"success": False, "message": "Gagal mendapatkan Access Token B2B BRI."}

    endpoint_path = "/snap/v1.0/transfer-va/update-va"
    external_id = ""
    _, partner_service_id, customer_no, va_snap, _ = _build_briva_identifiers(cfg, tagihan)
    trx_id = tagihan.partner_reference_no or generate_partner_reference_no(tagihan, prefix="VA")
    expires_wib = datetime.now(WIB_TZ) + timedelta(hours=48)

    payload_dict = {
        "partnerServiceId": partner_service_id,
        "customerNo": customer_no,
        "virtualAccountNo": va_snap,
        "virtualAccountName": tagihan.pendaftar.nama_lengkap[:40],
        "trxId": trx_id,
        "totalAmount": {
            "value": f"{float(tagihan.total_tagihan):.2f}",
            "currency": "IDR",
        },
        "expiredDate": get_snap_timestamp(expires_wib),
        "additionalInfo": {
            "description": f"Update PPDB {tagihan.pendaftar.no_registrasi}"[:40]
        },
    }

    try:
        response, data, external_id = _send_snap_request(cfg, token, "PUT", endpoint_path, payload_dict, max_external_id_len=9)
        resp_code = str(data.get('responseCode') or '')
        ok = response.status_code == 200 and resp_code.startswith('200')
        _log_bri_tx(
            tagihan, "BRI_SNAP_BRIVA", "BRIVA_UPDATE",
            external_id=external_id, partner_ref=trx_id,
            http_status=response.status_code, response_code=resp_code,
            req_payload=payload_dict, res_payload=data, is_success=ok,
            error_msg="" if ok else (data.get('responseMessage') or response.text[:300]),
        )
        if ok:
            tagihan.briva_expired_at = expires_wib
            tagihan.save(update_fields=['briva_expired_at', 'updated_at'])
            return {"success": True, "brivaNo": tagihan.briva_no, "trxId": trx_id, "data": data}
        return {"success": False, "message": f"BRIVA Update ({resp_code or response.status_code}): {data.get('responseMessage', 'Gagal')}"}
    except Exception as exc:
        logger.error("Error Update BRIVA BRI: %s", exc)
        return {"success": False, "message": f"Gagal memperbarui BRIVA: {exc}"}


def update_briva_status(tagihan, paid_status="Y"):
    """
    Mengubah status pembayaran BRIVA via `PUT /snap/v1.0/transfer-va/update-status` (`paidStatus`: 'Y' | 'N').
    """
    status_flag = str(paid_status or 'Y').strip().upper()
    if status_flag not in ('Y', 'N'):
        return {"success": False, "message": "paidStatus harus bernilai 'Y' atau 'N'."}

    cfg = get_bri_config_dict()
    token = get_b2b_snap_token()
    if not token:
        return {"success": False, "message": "Gagal mendapatkan Access Token B2B BRI."}

    endpoint_path = "/snap/v1.0/transfer-va/update-status"
    external_id = ""
    _, partner_service_id, customer_no, va_snap, _ = _build_briva_identifiers(cfg, tagihan)
    trx_id = tagihan.partner_reference_no or generate_partner_reference_no(tagihan, prefix="VA")

    payload_dict = {
        "partnerServiceId": partner_service_id,
        "customerNo": customer_no,
        "virtualAccountNo": va_snap,
        "trxId": trx_id,
        "paidStatus": status_flag,
    }

    try:
        response, data, external_id = _send_snap_request(cfg, token, "PUT", endpoint_path, payload_dict, max_external_id_len=9)
        resp_code = str(data.get('responseCode') or '')
        ok = response.status_code == 200 and resp_code.startswith('200')
        _log_bri_tx(
            tagihan, "BRI_SNAP_BRIVA", "BRIVA_UPDATE_STATUS",
            external_id=external_id, partner_ref=trx_id,
            http_status=response.status_code, response_code=resp_code,
            req_payload=payload_dict, res_payload=data, is_success=ok,
            error_msg="" if ok else (data.get('responseMessage') or response.text[:300]),
        )
        if ok:
            return {"success": True, "paidStatus": status_flag, "data": data}
        return {"success": False, "message": f"BRIVA Update Status ({resp_code or response.status_code}): {data.get('responseMessage', 'Gagal')}"}
    except Exception as exc:
        logger.error("Error Update Status BRIVA BRI: %s", exc)
        return {"success": False, "message": f"Gagal mengubah status BRIVA: {exc}"}


def inquiry_briva_detail(tagihan):
    """
    Mengambil detail Virtual Account BRIVA via `POST /snap/v1.0/transfer-va/inquiry-va`.
    """
    cfg = get_bri_config_dict()
    token = get_b2b_snap_token()
    if not token:
        return {"success": False, "message": "Gagal terhubung ke server otentikasi BRI SNAP."}

    endpoint_path = "/snap/v1.0/transfer-va/inquiry-va"
    external_id = ""
    _, partner_service_id, customer_no, va_snap, _ = _build_briva_identifiers(cfg, tagihan)
    trx_id = tagihan.partner_reference_no or generate_partner_reference_no(tagihan, prefix="VA")

    payload_dict = {
        "partnerServiceId": partner_service_id,
        "customerNo": customer_no,
        "virtualAccountNo": va_snap,
        "trxId": trx_id,
    }

    try:
        response, data, external_id = _send_snap_request(cfg, token, "POST", endpoint_path, payload_dict, max_external_id_len=9)
        resp_code = str(data.get('responseCode') or '')
        ok = response.status_code == 200 and resp_code.startswith('200')
        _log_bri_tx(
            tagihan, "BRI_SNAP_BRIVA", "BRIVA_INQUIRY_VA",
            external_id=external_id, partner_ref=trx_id,
            http_status=response.status_code, response_code=resp_code,
            req_payload=payload_dict, res_payload=data, is_success=ok,
            error_msg="" if ok else (data.get('responseMessage') or response.text[:300]),
        )
        if ok:
            return {"success": True, "data": data}
        return {"success": False, "message": f"BRIVA Inquiry ({resp_code or response.status_code}): {data.get('responseMessage', 'Gagal')}"}
    except Exception as exc:
        logger.error("Error Inquiry VA Detail BRI: %s", exc)
        return {"success": False, "message": f"Gagal mengambil detail BRIVA: {exc}"}


def inquiry_briva_status(tagihan):
    """
    Mengecek status pembayaran BRIVA via `POST /snap/v1.0/transfer-va/status` (`Inquiry Status VA`).
    Membaca `additionalInfo.paidStatus == 'Y'` sesuai spesifikasi BRI SNAP BRIVA WS.
    """
    if tagihan.status in ('PAID', 'LUNAS'):
        return {"paid": True, "message": "Tagihan sudah berstatus LUNAS."}
    if not tagihan.briva_no:
        return {"paid": False, "message": "Nomor BRIVA belum dibuat untuk tagihan ini."}

    cfg = get_bri_config_dict()
    token = get_b2b_snap_token()
    if not token:
        return {"paid": False, "message": "Gagal terhubung ke server otentikasi BRI SNAP."}

    endpoint_path = "/snap/v1.0/transfer-va/status"
    external_id = ""
    _, partner_service_id, customer_no, va_snap, _ = _build_briva_identifiers(cfg, tagihan)

    payload_dict = {
        "partnerServiceId": partner_service_id,
        "customerNo": customer_no,
        "virtualAccountNo": va_snap,
        "inquiryRequestId": generate_partner_reference_no(tagihan, prefix="INQ"),
    }

    try:
        response, data, external_id = _send_snap_request(cfg, token, "POST", endpoint_path, payload_dict, max_external_id_len=9)
        resp_code = str(data.get('responseCode') or '')
        va_data = data.get('virtualAccountData') or {}
        add_info = data.get('additionalInfo') or {}
        paid_status = str(
            add_info.get('paidStatus')
            or va_data.get('paidStatus')
            or data.get('paymentFlagStatus')
            or ''
        ).strip().upper()
        is_paid = response.status_code == 200 and resp_code.startswith('200') and paid_status in ('Y', 'PAID', '00', 'SUCCESS')

        _log_bri_tx(
            tagihan, "BRI_SNAP_BRIVA", "BRIVA_STATUS",
            external_id=external_id, partner_ref=tagihan.partner_reference_no,
            http_status=response.status_code, response_code=resp_code,
            req_payload=payload_dict, res_payload=data, is_success=is_paid,
            error_msg="" if is_paid else (data.get('responseMessage') or f"paidStatus={paid_status or '-'}"),
        )

        if is_paid:
            amt_val = (va_data.get('paidAmount') or va_data.get('totalAmount') or {}).get('value')
            _, ok = mark_tagihan_paid(tagihan.id, metode='BRIVA', paid_amount=amt_val)
            if ok:
                return {"paid": True, "message": "Pembayaran BRIVA terverifikasi LUNAS dari BRI."}
            return {"paid": False, "message": "Nominal pembayaran BRIVA tidak sesuai tagihan."}

        return {"paid": False, "message": "Pembayaran BRIVA belum tercatat lunas di BRI."}
    except Exception as exc:
        logger.error("Error Inquiry Status BRIVA BRI: %s", exc)
        return {"paid": False, "message": "Gagal mengecek status BRIVA ke BRI."}


def delete_briva(tagihan):
    """
    Menghapus nomor Virtual Account BRIVA via `DELETE /snap/v1.0/transfer-va/delete-va`.
    """
    cfg = get_bri_config_dict()
    token = get_b2b_snap_token()
    if not token:
        return {"success": False, "message": "Gagal mendapatkan Access Token B2B BRI."}

    endpoint_path = "/snap/v1.0/transfer-va/delete-va"
    external_id = ""
    _, partner_service_id, customer_no, va_snap, _ = _build_briva_identifiers(cfg, tagihan)
    payload_dict = {
        "partnerServiceId": partner_service_id,
        "customerNo": customer_no,
        "virtualAccountNo": va_snap,
    }
    if tagihan.partner_reference_no:
        payload_dict["trxId"] = tagihan.partner_reference_no

    try:
        response, data, external_id = _send_snap_request(cfg, token, "DELETE", endpoint_path, payload_dict, max_external_id_len=9)
        resp_code = str(data.get('responseCode') or '')
        ok = response.status_code == 200 and resp_code.startswith('200')
        _log_bri_tx(
            tagihan, "BRI_SNAP_BRIVA", "BRIVA_DELETE",
            external_id=external_id, partner_ref=tagihan.partner_reference_no,
            http_status=response.status_code, response_code=resp_code,
            req_payload=payload_dict, res_payload=data, is_success=ok,
            error_msg="" if ok else (data.get('responseMessage') or response.text[:300]),
        )
        if ok:
            tagihan.briva_no = ''
            tagihan.briva_expired_at = None
            tagihan.save(update_fields=['briva_no', 'briva_expired_at', 'updated_at'])
            return {"success": True, "data": data}
        return {"success": False, "message": f"BRIVA Delete ({resp_code or response.status_code}): {data.get('responseMessage', 'Gagal')}"}
    except Exception as exc:
        logger.error("Error Delete BRIVA BRI: %s", exc)
        return {"success": False, "message": f"Gagal menghapus BRIVA: {exc}"}


def get_briva_report(start_date, start_time="00:00:00+07:00", end_time="23:59:59+07:00", customer_code=None, unique_code=None):
    """
    Mengambil history transaksi BRIVA untuk rekonsiliasi via `POST /snap/v1.0/transfer-va/report`.
    """
    cfg = get_bri_config_dict()
    if not cfg['briva_institution_code'] or not cfg['client_secret']:
        return {"success": False, "message": "Konfigurasi BRIVA belum aktif."}

    token = get_b2b_snap_token()
    if not token:
        return {"success": False, "message": "Gagal mendapatkan Access Token B2B BRI."}

    endpoint_path = "/snap/v1.0/transfer-va/report"
    external_id = ""
    partner_service_id = cfg['briva_institution_code'].strip().rjust(8, ' ')
    payload_dict = {
        "partnerServiceId": partner_service_id,
        "startDate": str(start_date),
        "startTime": str(start_time or "00:00:00+07:00"),
        "endTime": str(end_time or "23:59:59+07:00"),
    }
    add_info = {}
    if customer_code:
        add_info["customerCode"] = str(customer_code)
    if unique_code:
        add_info["uniqueCode"] = str(unique_code)
    if add_info:
        payload_dict["additionalInfo"] = add_info

    try:
        response, data, external_id = _send_snap_request(cfg, token, "POST", endpoint_path, payload_dict, max_external_id_len=9)
        resp_code = str(data.get('responseCode') or '')
        ok = response.status_code == 200 and resp_code.startswith('200')
        _log_bri_tx(
            None, "BRI_SNAP_BRIVA", "BRIVA_REPORT",
            external_id=external_id,
            http_status=response.status_code, response_code=resp_code,
            req_payload=payload_dict, res_payload=data, is_success=ok,
            error_msg="" if ok else (data.get('responseMessage') or response.text[:300]),
        )
        if ok:
            return {"success": True, "transactions": data.get('virtualAccountData') or [], "data": data}
        return {"success": False, "message": f"BRIVA Report ({resp_code or response.status_code}): {data.get('responseMessage', 'Gagal')}"}
    except Exception as exc:
        logger.error("Error Get BRIVA Report: %s", exc)
        return {"success": False, "message": f"Gagal mengambil laporan BRIVA: {exc}"}


def check_qris_status(tagihan):
    """Helper kompatibilitas mengembalikan boolean hanya jika verifikasi real ke BRI sukses."""
    if tagihan.metode_pembayaran == 'BRIVA' and tagihan.briva_no:
        return bool(inquiry_briva_status(tagihan).get('paid'))
    return bool(query_qris_status(tagihan).get('paid'))


def verify_bri_callback_signature(request):
    """
    Verifikasi keamanan Webhook Inbound dari BRI SNAP:
    1. Validasi window X-TIMESTAMP (maks deviasi 15 menit, anti replay-attack).
    2. Jika BRI_WEBHOOK_VERIFY_SIGNATURE=True:
       - Cek Asymmetric RSA-SHA256 menggunakan BRI Bank Public Key (format SNAP: `X-CLIENT-KEY|X-TIMESTAMP` atau `<METHOD>:<PATH>:<HASH>:<TIMESTAMP>`), ATAU
       - Cek Symmetric HMAC-SHA512 menggunakan Client Secret.
       - Opsional validasi `additionalInfo.idApp` / `passApp` bila diset di `.env`.
    """
    verify_sig = os.getenv('BRI_WEBHOOK_VERIFY_SIGNATURE', 'False').strip().lower() in ('1', 'true', 'yes', 'on')
    verify_ts = os.getenv('BRI_WEBHOOK_VERIFY_TIMESTAMP', 'True').strip().lower() in ('1', 'true', 'yes', 'on')

    cfg = get_bri_config_dict()
    timestamp = request.headers.get('X-TIMESTAMP', '').strip()
    signature = request.headers.get('X-SIGNATURE', '').strip()

    if verify_ts:
        if not timestamp:
            return False, "Header X-TIMESTAMP wajib disertakan."
        try:
            ts_norm = timestamp.replace('Z', '+00:00')
            parsed_dt = datetime.fromisoformat(ts_norm)
            if parsed_dt.tzinfo is None:
                parsed_dt = parsed_dt.replace(tzinfo=WIB_TZ)
            drift_seconds = abs((datetime.now(WIB_TZ) - parsed_dt.astimezone(WIB_TZ)).total_seconds())
            if drift_seconds > 900:
                return False, "X-TIMESTAMP kedaluwarsa (melebihi 15 menit)."
        except Exception:
            return False, "Format X-TIMESTAMP tidak valid."

    expected_id_app = os.getenv('BRI_CALLBACK_ID_APP', '').strip()
    expected_pass_app = os.getenv('BRI_CALLBACK_PASS_APP', '').strip()
    if expected_id_app or expected_pass_app:
        try:
            body_json = json.loads(request.body.decode('utf-8') or '{}')
        except Exception:
            body_json = {}
        add_info = body_json.get('additionalInfo') if isinstance(body_json, dict) else {}
        if not isinstance(add_info, dict):
            add_info = {}
        if expected_id_app and str(add_info.get('idApp') or '').strip() != expected_id_app:
            return False, "idApp callback tidak sesuai."
        if expected_pass_app and str(add_info.get('passApp') or '').strip() != expected_pass_app:
            return False, "passApp callback tidak sesuai."

    if cfg.get('is_production') and not verify_sig:
        return False, "BRI_WEBHOOK_VERIFY_SIGNATURE wajib aktif pada mode Production."

    if not verify_sig:
        return True, "Signature check bypassed (BRI_WEBHOOK_VERIFY_SIGNATURE=False)."

    if not signature or not timestamp:
        return False, "Header X-SIGNATURE atau X-TIMESTAMP tidak ditemukan."

    raw_body = request.body.decode('utf-8') if request.body else '{}'
    body_candidates = [raw_body]
    try:
        parsed_body = json.loads(raw_body)
        minified_body = json.dumps(parsed_body, separators=(',', ':'))
        if minified_body != raw_body:
            body_candidates.append(minified_body)
    except Exception:
        pass

    auth_header = request.headers.get('Authorization', '')
    bearer_token = auth_header.replace('Bearer ', '').strip() if auth_header.startswith('Bearer ') else ''

    # 1. Coba verifikasi Symmetric HMAC-SHA512 (dengan Bearer Token atau token kosong, raw maupun minified JSON)
    if cfg['client_secret']:
        token_candidates = (bearer_token, '') if bearer_token else ('',)
        for token_candidate in token_candidates:
            for body_candidate in body_candidates:
                expected_hmac = generate_hmac_signature(
                    request.method, request.path, token_candidate, body_candidate, timestamp, cfg['client_secret']
                )
                if hmac.compare_digest(expected_hmac, signature):
                    return True, "Verified via HMAC-SHA512."

    # 2. Coba verifikasi Asymmetric RSA-SHA256 menggunakan Public Key BRI
    if cfg['bank_public_key']:
        try:
            clean_pub = sanitize_pem(cfg['bank_public_key'], "PUBLIC KEY")
            pub_key = load_pem_public_key(clean_pub.encode('utf-8'))
            sig_bytes = base64.b64decode(signature)
            for body_candidate in body_candidates:
                body_hash = hashlib.sha256(body_candidate.encode('utf-8')).hexdigest().lower()
                candidates = [
                    f"{request.headers.get('X-CLIENT-KEY', cfg['client_id'])}|{timestamp}",
                    f"{request.method.upper()}:{request.path}:{body_hash}:{timestamp}",
                ]
                for candidate in candidates:
                    try:
                        pub_key.verify(sig_bytes, candidate.encode('utf-8'), padding.PKCS1v15(), hashes.SHA256())
                        return True, "Verified via BRI RSA Public Key."
                    except InvalidSignature:
                        continue
        except Exception as exc:
            logger.warning("Error verifikasi RSA callback BRI: %s", exc)

    return False, "X-SIGNATURE webhook BRI tidak valid."


def get_bri_runtime_status():
    """Mengembalikan ringkasan status konfigurasi BRI SNAP & keamanan tanpa membocorkan secret/private key."""
    cfg = get_bri_config_dict()
    verify_sig = os.getenv('BRI_WEBHOOK_VERIFY_SIGNATURE', 'False').strip().lower() in ('1', 'true', 'yes', 'on')
    verify_ts = os.getenv('BRI_WEBHOOK_VERIFY_TIMESTAMP', 'True').strip().lower() in ('1', 'true', 'yes', 'on')
    admin_totp_enabled = os.getenv('ADMIN_TOTP_ENABLED', 'False').strip().lower() in ('1', 'true', 'yes', 'on')
    return {
        "is_production": cfg['is_production'],
        "base_url": cfg['base_url'],
        "has_client_id": bool(cfg['client_id']),
        "has_client_secret": bool(cfg['client_secret']),
        "has_private_key": bool(cfg['private_key']),
        "has_bank_public_key": bool(cfg['bank_public_key']),
        "partner_id": cfg['partner_id'],
        "channel_id": cfg['channel_id'],
        "merchant_id": cfg['merchant_id'],
        "terminal_id": cfg['terminal_id'],
        "briva_institution_code": cfg['briva_institution_code'],
        "briva_no": cfg['briva_no'],
        "webhook_verify_signature": verify_sig,
        "webhook_verify_timestamp": verify_ts,
        "sandbox_fallback_enabled": _is_sandbox_fallback_enabled(cfg),
        "sandbox_simulator_allowed": (not cfg['is_production']) and bool(getattr(settings, 'DEBUG', False)),
        "admin_totp_enabled": admin_totp_enabled,
    }
