import hmac
import logging
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone
from rest_framework import generics, permissions, status
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.response import Response
from rest_framework.views import APIView

from ppdb.permissions import IsPPDBAdmin, PaymentRateThrottle
from ppdb.validators import validate_uploaded_document
from .bri_api import (
    _build_briva_identifiers,
    create_briva,
    delete_briva,
    generate_partner_reference_no,
    generate_qris_dynamic,
    get_bri_config_dict,
    get_bri_runtime_status,
    get_briva_report,
    get_snap_timestamp,
    inquiry_briva_detail,
    inquiry_briva_status,
    mark_tagihan_paid,
    query_qris_status,
    update_briva,
    update_briva_status,
    verify_bri_callback_signature,
    _log_bri_tx,
)
from .models import TagihanPendaftaran, VoucherDiskon, PaymentTransactionLog
from .serializers import TagihanSerializer, PaymentTransactionLogSerializer

logger = logging.getLogger('bri_api')
security_logger = logging.getLogger('security')


def _is_authorized_for_tagihan(request, tagihan):
    """
    Mengizinkan akses invoice HANYA bila:
    1. User login sebagai pemilik pendaftar (`username == no_registrasi`), ATAU
    2. User login sebagai Admin (`is_staff` / `is_superuser`), ATAU
    3. Membawa `token` akses invoice unik (query `?token=` atau header `X-Invoice-Token`) yang cocok dengan `tagihan.access_token`.
    """
    user = getattr(request, 'user', None)
    if user and user.is_authenticated:
        if user.is_staff or user.is_superuser or user.username == tagihan.pendaftar.no_registrasi:
            return True

    provided_token = (
        request.query_params.get('token')
        or request.headers.get('X-Invoice-Token')
        or (request.data.get('token') if isinstance(request.data, dict) else None)
        or ''
    ).strip()

    if provided_token and tagihan.access_token:
        return hmac.compare_digest(provided_token, str(tagihan.access_token))

    return False


class TagihanDetailAPIView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [PaymentRateThrottle]

    def get(self, request, no_registrasi):
        tagihan = TagihanPendaftaran.objects.select_related('pendaftar').filter(
            pendaftar__no_registrasi__iexact=no_registrasi
        ).first()
        if not tagihan:
            return Response({"error": "Tagihan tidak ditemukan."}, status=status.HTTP_404_NOT_FOUND)

        if not _is_authorized_for_tagihan(request, tagihan):
            return Response(
                {"error": "Akses ditolak. Token invoice tidak valid atau Anda belum login."},
                status=status.HTTP_403_FORBIDDEN,
            )

        return Response(TagihanSerializer(tagihan).data, status=status.HTTP_200_OK)


class CekPembayaranAPIView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [PaymentRateThrottle]

    def post(self, request, no_registrasi):
        tagihan = TagihanPendaftaran.objects.select_related('pendaftar').filter(
            pendaftar__no_registrasi__iexact=no_registrasi
        ).first()
        if not tagihan:
            return Response({"message": "Tagihan tidak ditemukan."}, status=status.HTTP_404_NOT_FOUND)

        if not _is_authorized_for_tagihan(request, tagihan):
            return Response({"message": "Akses ditolak."}, status=status.HTTP_403_FORBIDDEN)

        if tagihan.status in ('PAID', 'LUNAS'):
            return Response({"message": "Pembayaran sudah berstatus LUNAS.", "status": "PAID"}, status=status.HTTP_200_OK)

        mode = str(request.data.get('metode') or tagihan.metode_pembayaran or 'QRIS').upper()
        if mode == 'BRIVA' and tagihan.briva_no:
            res = inquiry_briva_status(tagihan)
        else:
            res = query_qris_status(tagihan)

        if res.get('paid'):
            return Response({"message": res.get('message', 'Pembayaran Terverifikasi LUNAS'), "status": "PAID"}, status=status.HTTP_200_OK)

        return Response(
            {"message": res.get('message', 'Pembayaran belum terdeteksi di sistem BRI.'), "status": tagihan.status},
            status=status.HTTP_202_ACCEPTED,
        )


class RegeneratePaymentAPIView(APIView):
    """
    Membuat ulang QRIS Dinamis atau membuat nomor Virtual Account BRIVA untuk tagihan yang belum lunas.
    Berguna jika call awal ke gateway BRI gagal, QRIS expired, atau user mengganti metode bayar / memakai voucher.
    """
    permission_classes = [permissions.AllowAny]
    throttle_classes = [PaymentRateThrottle]

    def post(self, request, no_registrasi):
        tagihan = TagihanPendaftaran.objects.select_related('pendaftar').filter(
            pendaftar__no_registrasi__iexact=no_registrasi
        ).first()
        if not tagihan:
            return Response({"error": "Tagihan tidak ditemukan."}, status=status.HTTP_404_NOT_FOUND)

        if not _is_authorized_for_tagihan(request, tagihan):
            return Response({"error": "Akses ditolak."}, status=status.HTTP_403_FORBIDDEN)

        if tagihan.status in ('PAID', 'LUNAS'):
            return Response({"error": "Tagihan sudah berstatus LUNAS."}, status=status.HTTP_400_BAD_REQUEST)

        metode = str(request.data.get('metode') or 'QRIS').strip().upper()
        if metode == 'BRIVA':
            if tagihan.briva_no:
                res = update_briva(tagihan)
                if not res.get('success'):
                    res = create_briva(tagihan)
            else:
                res = create_briva(tagihan)
        else:
            res = generate_qris_dynamic(tagihan)

        if not res.get('success'):
            return Response(
                {
                    "error": res.get('message', 'Gagal membuat kode pembayaran BRI.'),
                    "tagihan": TagihanSerializer(tagihan).data,
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )

        tagihan.refresh_from_db()
        return Response({
            "message": f"Kode pembayaran {metode} berhasil dibuat.",
            "tagihan": TagihanSerializer(tagihan).data,
        }, status=status.HTTP_200_OK)


class ApplyVoucherAPIView(APIView):
    """
    Validasi & penerapan kode voucher secara sah di sisi server (menolak kode palsu),
    lalu memperbarui total tagihan dan membuat ulang QRIS bila sebelumnya sudah aktif.
    """
    permission_classes = [permissions.AllowAny]
    throttle_classes = [PaymentRateThrottle]

    def post(self, request, no_registrasi):
        tagihan = TagihanPendaftaran.objects.select_related('pendaftar').filter(
            pendaftar__no_registrasi__iexact=no_registrasi
        ).first()
        if not tagihan:
            return Response({"error": "Tagihan tidak ditemukan."}, status=status.HTTP_404_NOT_FOUND)

        if not _is_authorized_for_tagihan(request, tagihan):
            return Response({"error": "Akses ditolak."}, status=status.HTTP_403_FORBIDDEN)

        if tagihan.status in ('PAID', 'LUNAS'):
            return Response({"error": "Tagihan sudah lunas, voucher tidak dapat diubah."}, status=status.HTTP_400_BAD_REQUEST)

        action = str(request.data.get('action') or 'apply').strip().lower()
        if action == 'remove':
            with transaction.atomic():
                tagihan = TagihanPendaftaran.objects.select_for_update().get(pk=tagihan.pk)
                if tagihan.status in ('PAID', 'LUNAS'):
                    return Response({"error": "Tagihan sudah lunas, voucher tidak dapat diubah."}, status=status.HTTP_400_BAD_REQUEST)
                if tagihan.kode_voucher:
                    v_old = VoucherDiskon.objects.select_for_update().filter(kode=tagihan.kode_voucher).first()
                    if v_old and v_old.terpakai > 0:
                        v_old.terpakai -= 1
                        v_old.save(update_fields=['terpakai'])
                had_active_briva = tagihan.metode_pembayaran == 'BRIVA' and bool(tagihan.briva_no)
                tagihan.kode_voucher = ''
                tagihan.potongan_voucher = 0
                tagihan.total_tagihan = tagihan.biaya_pokok + tagihan.kode_unik
                tagihan.qris_string = None
                if not had_active_briva:
                    tagihan.briva_no = ''
                tagihan.save(update_fields=['kode_voucher', 'potongan_voucher', 'total_tagihan', 'qris_string', 'briva_no', 'updated_at'])

            if tagihan.metode_pembayaran == 'BRIVA':
                res = update_briva(tagihan) if had_active_briva else {"success": False}
                if not res.get('success'):
                    create_briva(tagihan)
            else:
                generate_qris_dynamic(tagihan)
            tagihan.refresh_from_db()
            return Response({"message": "Voucher dihapus.", "tagihan": TagihanSerializer(tagihan).data})

        kode = str(request.data.get('kode_voucher') or '').strip().upper()
        if not kode:
            return Response({"error": "Masukkan kode voucher."}, status=status.HTTP_400_BAD_REQUEST)

        if tagihan.kode_voucher == kode:
            return Response({"message": "Voucher sudah diterapkan.", "tagihan": TagihanSerializer(tagihan).data})

        today = timezone.localdate()
        with transaction.atomic():
            tagihan = TagihanPendaftaran.objects.select_for_update().get(pk=tagihan.pk)
            if tagihan.status in ('PAID', 'LUNAS'):
                return Response({"error": "Tagihan sudah lunas, voucher tidak dapat diubah."}, status=status.HTTP_400_BAD_REQUEST)

            voucher = VoucherDiskon.objects.select_for_update().filter(kode__iexact=kode, is_active=True).first()
            if not voucher:
                return Response({"error": "Kode voucher tidak ditemukan atau sudah nonaktif."}, status=status.HTTP_404_NOT_FOUND)

            if voucher.berlaku_sampai and voucher.berlaku_sampai < today:
                return Response({"error": "Kode voucher sudah melewati masa berlaku."}, status=status.HTTP_400_BAD_REQUEST)

            if voucher.kuota > 0 and voucher.terpakai >= voucher.kuota:
                return Response({"error": "Kuota penggunaan voucher sudah habis."}, status=status.HTTP_400_BAD_REQUEST)

            if tagihan.kode_voucher:
                v_old = VoucherDiskon.objects.select_for_update().filter(kode=tagihan.kode_voucher).first()
                if v_old and v_old.terpakai > 0:
                    v_old.terpakai -= 1
                    v_old.save(update_fields=['terpakai'])

            had_active_briva = tagihan.metode_pembayaran == 'BRIVA' and bool(tagihan.briva_no)
            potongan = min(voucher.nominal_diskon, tagihan.biaya_pokok)
            tagihan.kode_voucher = voucher.kode
            tagihan.potongan_voucher = potongan
            tagihan.total_tagihan = max(1000, (tagihan.biaya_pokok - potongan) + tagihan.kode_unik)
            tagihan.qris_string = None
            if not had_active_briva:
                tagihan.briva_no = ''
            tagihan.save(update_fields=['kode_voucher', 'potongan_voucher', 'total_tagihan', 'qris_string', 'briva_no', 'updated_at'])

            voucher.terpakai += 1
            voucher.save(update_fields=['terpakai'])

        # Perbarui / generate ulang kode pembayaran aktif agar nominal di BRI sinkron dengan potongan voucher
        if tagihan.metode_pembayaran == 'BRIVA':
            res = update_briva(tagihan) if had_active_briva else {"success": False}
            if not res.get('success'):
                create_briva(tagihan)
        else:
            generate_qris_dynamic(tagihan)
        tagihan.refresh_from_db()
        return Response({
            "message": f"Voucher {voucher.kode} berhasil diterapkan (-Rp {potongan:,}).",
            "tagihan": TagihanSerializer(tagihan).data,
        }, status=status.HTTP_200_OK)


class UploadBuktiPembayaranAPIView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [PaymentRateThrottle]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request, no_registrasi):
        tagihan = TagihanPendaftaran.objects.select_related('pendaftar').filter(
            pendaftar__no_registrasi__iexact=no_registrasi
        ).first()
        if not tagihan:
            return Response({"error": "Tagihan tidak ditemukan."}, status=status.HTTP_404_NOT_FOUND)

        if not _is_authorized_for_tagihan(request, tagihan):
            return Response({"error": "Akses ditolak. Token invoice tidak valid."}, status=status.HTTP_403_FORBIDDEN)

        file_obj = request.FILES.get('bukti_pembayaran')
        if not file_obj:
            return Response({"error": "File bukti pembayaran wajib dipilih."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            validate_uploaded_document(file_obj)
        except DjangoValidationError as exc:
            return Response({"error": exc.messages[0] if exc.messages else "File bukti tidak valid."}, status=status.HTTP_400_BAD_REQUEST)

        tagihan.bukti_pembayaran = file_obj
        tagihan.save(update_fields=['bukti_pembayaran', 'updated_at'])
        return Response({
            "message": "Bukti pembayaran berhasil diunggah.",
            "bukti_pembayaran": tagihan.bukti_pembayaran.url if tagihan.bukti_pembayaran else None,
            "status": tagihan.status,
        }, status=status.HTTP_200_OK)


def _process_qris_callback_payload(data, action_name="QRIS_CALLBACK"):
    """Memproses payload notifikasi QRIS MPM BRI secara atomik dan idempoten."""
    partner_ref = str(data.get('originalPartnerReferenceNo') or data.get('partnerReferenceNo') or '').strip()
    bri_ref = str(data.get('originalReferenceNo') or data.get('referenceNo') or '').strip()
    tx_status = str(data.get('latestTransactionStatus') or '').strip()
    amount_obj = data.get('amount') if isinstance(data.get('amount'), dict) else {}
    paid_val = amount_obj.get('value')

    tagihan = None
    if partner_ref:
        tagihan = TagihanPendaftaran.objects.select_related('pendaftar').filter(
            partner_reference_no=partner_ref
        ).first()
    if not tagihan and bri_ref:
        tagihan = TagihanPendaftaran.objects.select_related('pendaftar').filter(
            bri_reference_no=bri_ref
        ).first()
    if not tagihan and partner_ref:
        tagihan = TagihanPendaftaran.objects.select_related('pendaftar').filter(
            pendaftar__no_registrasi__iexact=partner_ref
        ).first()

    if not tagihan:
        _log_bri_tx(
            None, "BRI_SNAP_QRIS", action_name,
            partner_ref=partner_ref, bri_ref=bri_ref,
            http_status=404, response_code="4045201",
            req_payload=data, is_success=False, error_msg="Transaction Not Found",
        )
        return {"responseCode": "4045201", "responseMessage": "Transaction Not Found"}, status.HTTP_404_NOT_FOUND

    if tx_status and tx_status not in ('00', 'SUCCESS', 'PAID'):
        _log_bri_tx(
            tagihan, "BRI_SNAP_QRIS", action_name,
            partner_ref=partner_ref, bri_ref=bri_ref,
            http_status=200, response_code="2005200",
            req_payload=data, is_success=False, error_msg=f"Status transaksi non-sukses: {tx_status}",
        )
        return {"responseCode": "2005200", "responseMessage": "Successful"}, status.HTTP_200_OK

    _, paid_ok = mark_tagihan_paid(tagihan.id, metode='QRIS', bri_ref=bri_ref, paid_amount=paid_val)
    _log_bri_tx(
        tagihan, "BRI_SNAP_QRIS", action_name,
        partner_ref=partner_ref, bri_ref=bri_ref,
        http_status=200 if paid_ok else 400,
        response_code="2005200" if paid_ok else "4005213",
        req_payload=data, is_success=paid_ok,
        error_msg="" if paid_ok else "Invalid Paid Amount",
    )
    if not paid_ok:
        return {"responseCode": "4005213", "responseMessage": "Invalid Amount"}, status.HTTP_400_BAD_REQUEST

    return {"responseCode": "2005200", "responseMessage": "Successful"}, status.HTTP_200_OK


def _process_briva_callback_payload(data, action_name="BRIVA_CALLBACK"):
    """
    Memproses payload Push Notification BRI (`notify-payment-intrabank`) sesuai dokumentasi SNAP BI:
    - Membaca nominal dari `additionalInfo.paymentAmount` (atau fallback `paidAmount.value`).
    - Mengembalikan format response code `2003400` dengan `virtualAccountData` lengkap.
    """
    partner_service_id = str(data.get('partnerServiceId') or '')
    customer_no = str(data.get('customerNo') or '').strip()
    raw_va_no = str(data.get('virtualAccountNo') or '')
    va_no = raw_va_no.strip()
    trx_date_time = str(data.get('trxDateTime') or '').strip() or get_snap_timestamp()
    payment_request_id = str(data.get('paymentRequestId') or data.get('trxId') or '').strip()
    add_info = data.get('additionalInfo') if isinstance(data.get('additionalInfo'), dict) else {}
    paid_obj = data.get('paidAmount') if isinstance(data.get('paidAmount'), dict) else {}
    paid_val = add_info.get('paymentAmount') if add_info.get('paymentAmount') not in (None, '') else paid_obj.get('value')

    tagihan = None
    if va_no:
        tagihan = TagihanPendaftaran.objects.select_related('pendaftar').filter(briva_no=va_no).first()
    if not tagihan and raw_va_no and raw_va_no != va_no:
        tagihan = TagihanPendaftaran.objects.select_related('pendaftar').filter(briva_no=raw_va_no).first()
    if not tagihan and payment_request_id:
        tagihan = TagihanPendaftaran.objects.select_related('pendaftar').filter(partner_reference_no=payment_request_id).first()

    if not tagihan:
        _log_bri_tx(
            None, "BRI_SNAP_BRIVA", action_name,
            partner_ref=payment_request_id, http_status=404, response_code="4043412",
            req_payload=data, is_success=False, error_msg="Bill Not Found",
        )
        return {"responseCode": "4043412", "responseMessage": "Invalid Bill/Virtual Account"}, status.HTTP_404_NOT_FOUND

    flag_status = str(data.get('paymentFlagStatus') or data.get('trxStatus') or '').strip().upper()
    if flag_status and flag_status not in ('00', 'SUCCESS', 'PAID', 'Y'):
        _log_bri_tx(
            tagihan, "BRI_SNAP_BRIVA", action_name,
            partner_ref=tagihan.partner_reference_no or payment_request_id,
            bri_ref=payment_request_id,
            http_status=200, response_code="2003400",
            req_payload=data, is_success=False,
            error_msg=f"Status pembayaran BRIVA non-sukses: {flag_status}",
        )
        return {
            "responseCode": "2003400",
            "responseMessage": "Successful",
            "virtualAccountData": {
                "partnerServiceId": partner_service_id,
                "customerNo": customer_no,
                "virtualAccountNo": raw_va_no or tagihan.briva_no,
                "paymentRequestId": payment_request_id,
                "trxDateTime": trx_date_time,
                "paymentStatus": "Pending",
            },
        }, status.HTTP_200_OK

    _, paid_ok = mark_tagihan_paid(tagihan.id, metode='BRIVA', bri_ref=payment_request_id, paid_amount=paid_val)
    _log_bri_tx(
        tagihan, "BRI_SNAP_BRIVA", action_name,
        partner_ref=tagihan.partner_reference_no or payment_request_id,
        bri_ref=payment_request_id,
        http_status=200 if paid_ok else 400,
        response_code="2003400" if paid_ok else "4003413",
        req_payload=data, is_success=paid_ok,
        error_msg="" if paid_ok else "Invalid Paid Amount",
    )
    if not paid_ok:
        return {"responseCode": "4003413", "responseMessage": "Invalid Amount"}, status.HTTP_400_BAD_REQUEST

    return {
        "responseCode": "2003400",
        "responseMessage": "Successful",
        "virtualAccountData": {
            "partnerServiceId": partner_service_id,
            "customerNo": customer_no,
            "virtualAccountNo": raw_va_no or tagihan.briva_no,
            "paymentRequestId": payment_request_id,
            "trxDateTime": trx_date_time,
            "paymentStatus": "Success",
        },
    }, status.HTTP_200_OK


class BriQrisCallbackAPIView(APIView):
    """
    Webhook Notification Pembayaran QRIS MPM dari BRI SNAP (`/api/payment/bri/callback/qris/`).
    Memverifikasi signature, mengecek partnerReferenceNo + nominal, lalu melunaskan tagihan secara idempoten.
    `authentication_classes = []` wajib agar header `Authorization: Bearer <token BRI>` tidak ditolak oleh SimpleJWT.
    """
    authentication_classes = []
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        ok_sig, reason = verify_bri_callback_signature(request)
        if not ok_sig:
            security_logger.warning("Callback QRIS BRI ditolak: %s", reason)
            _log_bri_tx(
                None, "BRI_SNAP_QRIS", "QRIS_CALLBACK",
                http_status=401, response_code="4015200",
                req_payload=request.data if isinstance(request.data, dict) else {},
                is_success=False, error_msg=reason,
            )
            return Response({"responseCode": "4015200", "responseMessage": "Unauthorized Signature"}, status=status.HTTP_401_UNAUTHORIZED)

        data = request.data if isinstance(request.data, dict) else {}
        resp_body, resp_status = _process_qris_callback_payload(data, action_name="QRIS_CALLBACK")
        return Response(resp_body, status=resp_status)


class BriBrivaCallbackAPIView(APIView):
    """
    Webhook Push Notification Pembayaran BRIVA (Intrabank) dari BRI SNAP
    (`/api/payment/bri/callback/briva/` & `/api/payment/snap/v1.0/transfer-va/notify-payment-intrabank/`).
    `authentication_classes = []` wajib agar header `Authorization: Bearer <token BRI>` tidak ditolak oleh SimpleJWT.
    """
    authentication_classes = []
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        ok_sig, reason = verify_bri_callback_signature(request)
        if not ok_sig:
            security_logger.warning("Callback BRIVA BRI ditolak: %s", reason)
            _log_bri_tx(
                None, "BRI_SNAP_BRIVA", "BRIVA_CALLBACK",
                http_status=401, response_code="4013401",
                req_payload=request.data if isinstance(request.data, dict) else {},
                is_success=False, error_msg=reason,
            )
            return Response(
                {"responseCode": "4013401", "responseMessage": "Unauthorized. Verify Client Secret Fail."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        data = request.data if isinstance(request.data, dict) else {}
        resp_body, resp_status = _process_briva_callback_payload(data, action_name="BRIVA_CALLBACK")
        return Response(resp_body, status=resp_status)


class AdminPaymentLogsAPIView(generics.ListAPIView):
    serializer_class = PaymentTransactionLogSerializer
    permission_classes = [IsPPDBAdmin]

    def get_queryset(self):
        return PaymentTransactionLog.objects.select_related('tagihan__pendaftar').all().order_by('-created_at')[:200]


class AdminBrivaManageAPIView(APIView):
    """
    Endpoint Admin untuk operasi penuh BRIVA Web Service:
    `inquiry` (`inquiry-va`), `status` (`/transfer-va/status`), `update` (`update-va`),
    `update_status` (`update-status`), dan `delete` (`delete-va`).
    """
    permission_classes = [IsPPDBAdmin]

    def post(self, request):
        no_reg = str(request.data.get('no_registrasi') or '').strip()
        action = str(request.data.get('action') or 'status').strip().lower()
        if not no_reg:
            return Response({"error": "no_registrasi wajib diisi."}, status=status.HTTP_400_BAD_REQUEST)

        tagihan = TagihanPendaftaran.objects.select_related('pendaftar').filter(
            pendaftar__no_registrasi__iexact=no_reg
        ).first()
        if not tagihan:
            return Response({"error": "Tagihan tidak ditemukan."}, status=status.HTTP_404_NOT_FOUND)

        if action == 'inquiry':
            res = inquiry_briva_detail(tagihan)
        elif action == 'status':
            res = inquiry_briva_status(tagihan)
        elif action == 'update':
            res = update_briva(tagihan)
        elif action == 'update_status':
            paid_status = request.data.get('paidStatus', 'Y')
            res = update_briva_status(tagihan, paid_status=paid_status)
        elif action == 'delete':
            res = delete_briva(tagihan)
        else:
            return Response(
                {"error": "Action tidak valid. Gunakan: inquiry, status, update, update_status, atau delete."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        http_code = status.HTTP_200_OK if (res.get('success') or res.get('paid') is not None) else status.HTTP_502_BAD_GATEWAY
        return Response(res, status=http_code)


class AdminBrivaReportAPIView(APIView):
    """
    Endpoint Admin untuk mengambil laporan transaksi BRIVA dari BRI SNAP (`/snap/v1.0/transfer-va/report`)
    guna kebutuhan rekonsiliasi keuangan H+1 (default tanggal H-1 sesuai ketentuan BRI >= 24 jam).
    """
    permission_classes = [IsPPDBAdmin]

    def post(self, request):
        default_h1 = (timezone.localdate() - timedelta(days=1)).isoformat()
        start_date = str(request.data.get('startDate') or default_h1).strip()
        start_time = str(request.data.get('startTime') or '00:00:00+07:00').strip()
        end_time = str(request.data.get('endTime') or '23:59:59+07:00').strip()
        customer_code = request.data.get('customerCode')
        unique_code = request.data.get('uniqueCode')

        res = get_briva_report(
            start_date=start_date,
            start_time=start_time,
            end_time=end_time,
            customer_code=customer_code,
            unique_code=unique_code,
        )
        http_code = status.HTTP_200_OK if res.get('success') else status.HTTP_502_BAD_GATEWAY
        return Response(res, status=http_code)


class AdminBriConfigStatusAPIView(APIView):
    """
    Endpoint Admin untuk memantau status kesiapan konfigurasi BRI SNAP & keamanan tanpa secret.
    """
    permission_classes = [IsPPDBAdmin]

    def get(self, request):
        return Response(get_bri_runtime_status(), status=status.HTTP_200_OK)


class AdminSandboxSimulateCallbackAPIView(APIView):
    """
    Simulator Push Notification khusus Sandbox / Development (`BRI_IS_PRODUCTION=False` & `DEBUG=True`)
    untuk menguji alur pelunasan webhook BRIVA maupun QRIS secara end-to-end.
    Ditolak otomatis (403 Forbidden) bila mode Production aktif.
    """
    permission_classes = [IsPPDBAdmin]

    def post(self, request):
        cfg = get_bri_config_dict()
        if cfg.get('is_production') or not getattr(settings, 'DEBUG', False):
            return Response(
                {"error": "Simulasi callback hanya diizinkan pada environment Sandbox dengan DEBUG=True."},
                status=status.HTTP_403_FORBIDDEN,
            )

        no_reg = str(request.data.get('no_registrasi') or '').strip()
        if not no_reg:
            return Response({"error": "no_registrasi wajib diisi."}, status=status.HTTP_400_BAD_REQUEST)

        tagihan = TagihanPendaftaran.objects.select_related('pendaftar').filter(
            pendaftar__no_registrasi__iexact=no_reg
        ).first()
        if not tagihan:
            return Response({"error": "Tagihan tidak ditemukan."}, status=status.HTTP_404_NOT_FOUND)

        metode = str(request.data.get('metode') or tagihan.metode_pembayaran or 'QRIS').strip().upper()
        paid_amount = request.data.get('amount')
        if paid_amount in (None, ''):
            paid_amount = tagihan.total_tagihan

        if metode == 'BRIVA':
            if not tagihan.briva_no:
                create_res = create_briva(tagihan)
                tagihan.refresh_from_db()
                if not create_res.get('success') and not tagihan.briva_no:
                    return Response(
                        {"error": create_res.get('message', 'Nomor BRIVA belum terbentuk untuk disimulasikan.')},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
            inst_clean, partner_service_id, customer_no, va_snap, _ = _build_briva_identifiers(cfg, tagihan)
            if not inst_clean and tagihan.briva_no:
                va_snap = tagihan.briva_no
            sim_req_id = generate_partner_reference_no(tagihan, prefix="SBPUSH")
            sim_payload = {
                "partnerServiceId": partner_service_id,
                "customerNo": customer_no,
                "virtualAccountNo": va_snap,
                "paymentRequestId": sim_req_id,
                "trxDateTime": get_snap_timestamp(),
                "additionalInfo": {
                    "idApp": "SANDBOX",
                    "passApp": "SANDBOX",
                    "paymentAmount": str(int(float(paid_amount))),
                    "terminalId": "9",
                    "bankId": "002",
                },
            }
            resp_body, resp_status = _process_briva_callback_payload(sim_payload, action_name="BRIVA_CALLBACK_SANDBOX_SIM")
            tagihan.refresh_from_db()
            return Response({
                "simulated_method": "BRIVA",
                "simulated_request_payload": sim_payload,
                "callback_response": resp_body,
                "tagihan": TagihanSerializer(tagihan).data,
            }, status=resp_status)

        if not tagihan.partner_reference_no:
            qris_res = generate_qris_dynamic(tagihan)
            tagihan.refresh_from_db()
            if not qris_res.get('success') and not tagihan.partner_reference_no:
                return Response(
                    {"error": qris_res.get('message', 'Referensi QRIS belum terbentuk untuk disimulasikan.')},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        sim_bri_ref = tagihan.bri_reference_no or generate_partner_reference_no(tagihan, prefix="SBQR")
        sim_payload = {
            "originalPartnerReferenceNo": tagihan.partner_reference_no,
            "originalReferenceNo": sim_bri_ref,
            "latestTransactionStatus": "00",
            "transactionStatusDesc": "Success",
            "amount": {
                "value": f"{float(paid_amount):.2f}",
                "currency": "IDR",
            },
        }
        resp_body, resp_status = _process_qris_callback_payload(sim_payload, action_name="QRIS_CALLBACK_SANDBOX_SIM")
        tagihan.refresh_from_db()
        return Response({
            "simulated_method": "QRIS",
            "simulated_request_payload": sim_payload,
            "callback_response": resp_body,
            "tagihan": TagihanSerializer(tagihan).data,
        }, status=resp_status)
