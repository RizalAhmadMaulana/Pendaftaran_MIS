import hmac
import json
import logging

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
    create_briva,
    generate_qris_dynamic,
    inquiry_briva_status,
    mark_tagihan_paid,
    query_qris_status,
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
                tagihan.kode_voucher = ''
                tagihan.potongan_voucher = 0
                tagihan.total_tagihan = tagihan.biaya_pokok + tagihan.kode_unik
                tagihan.qris_string = None
                tagihan.briva_no = ''
                tagihan.save(update_fields=['kode_voucher', 'potongan_voucher', 'total_tagihan', 'qris_string', 'briva_no', 'updated_at'])

            if tagihan.metode_pembayaran == 'BRIVA':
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

            potongan = min(voucher.nominal_diskon, tagihan.biaya_pokok)
            tagihan.kode_voucher = voucher.kode
            tagihan.potongan_voucher = potongan
            tagihan.total_tagihan = max(1000, (tagihan.biaya_pokok - potongan) + tagihan.kode_unik)
            tagihan.qris_string = None
            tagihan.briva_no = ''
            tagihan.save(update_fields=['kode_voucher', 'potongan_voucher', 'total_tagihan', 'qris_string', 'briva_no', 'updated_at'])

            voucher.terpakai += 1
            voucher.save(update_fields=['terpakai'])

        # Generate ulang kode pembayaran aktif agar nominal di BRI sinkron dengan potongan voucher
        if tagihan.metode_pembayaran == 'BRIVA':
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


class BriQrisCallbackAPIView(APIView):
    """
    Webhook Notification Pembayaran QRIS MPM dari BRI SNAP (`/api/payment/bri/callback/qris/`).
    Memverifikasi signature, mengecek partnerReferenceNo + nominal, lalu melunaskan tagihan secara idempoten.
    """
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
        partner_ref = str(data.get('originalPartnerReferenceNo') or data.get('partnerReferenceNo') or '').strip()
        bri_ref = str(data.get('originalReferenceNo') or data.get('referenceNo') or '').strip()
        tx_status = str(data.get('latestTransactionStatus') or '').strip()
        amount_obj = data.get('amount') if isinstance(data.get('amount'), dict) else {}
        paid_val = amount_obj.get('value')

        tagihan = TagihanPendaftaran.objects.select_related('pendaftar').filter(
            partner_reference_no=partner_ref
        ).first()
        if not tagihan and partner_ref:
            tagihan = TagihanPendaftaran.objects.select_related('pendaftar').filter(
                pendaftar__no_registrasi__iexact=partner_ref
            ).first()

        if not tagihan:
            _log_bri_tx(
                None, "BRI_SNAP_QRIS", "QRIS_CALLBACK",
                partner_ref=partner_ref, bri_ref=bri_ref,
                http_status=404, response_code="4045201",
                req_payload=data, is_success=False, error_msg="Transaction Not Found",
            )
            return Response({"responseCode": "4045201", "responseMessage": "Transaction Not Found"}, status=status.HTTP_404_NOT_FOUND)

        if tx_status and tx_status not in ('00', 'SUCCESS', 'PAID'):
            _log_bri_tx(
                tagihan, "BRI_SNAP_QRIS", "QRIS_CALLBACK",
                partner_ref=partner_ref, bri_ref=bri_ref,
                http_status=200, response_code="2005200",
                req_payload=data, is_success=False, error_msg=f"Status transaksi non-sukses: {tx_status}",
            )
            return Response({"responseCode": "2005200", "responseMessage": "Successful"}, status=status.HTTP_200_OK)

        _, paid_ok = mark_tagihan_paid(tagihan.id, metode='QRIS', bri_ref=bri_ref, paid_amount=paid_val)
        _log_bri_tx(
            tagihan, "BRI_SNAP_QRIS", "QRIS_CALLBACK",
            partner_ref=partner_ref, bri_ref=bri_ref,
            http_status=200 if paid_ok else 400,
            response_code="2005200" if paid_ok else "4005213",
            req_payload=data, is_success=paid_ok,
            error_msg="" if paid_ok else "Invalid Paid Amount",
        )
        if not paid_ok:
            return Response({"responseCode": "4005213", "responseMessage": "Invalid Amount"}, status=status.HTTP_400_BAD_REQUEST)

        return Response({"responseCode": "2005200", "responseMessage": "Successful"}, status=status.HTTP_200_OK)


class BriBrivaCallbackAPIView(APIView):
    """
    Webhook Notification Pembayaran BRIVA (Virtual Account) dari BRI SNAP (`/api/payment/bri/callback/briva/`).
    """
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        ok_sig, reason = verify_bri_callback_signature(request)
        if not ok_sig:
            security_logger.warning("Callback BRIVA BRI ditolak: %s", reason)
            _log_bri_tx(
                None, "BRI_SNAP_BRIVA", "BRIVA_CALLBACK",
                http_status=401, response_code="4012500",
                req_payload=request.data if isinstance(request.data, dict) else {},
                is_success=False, error_msg=reason,
            )
            return Response({"responseCode": "4012500", "responseMessage": "Unauthorized Signature"}, status=status.HTTP_401_UNAUTHORIZED)

        data = request.data if isinstance(request.data, dict) else {}
        va_no = str(data.get('virtualAccountNo') or '').strip()
        trx_id = str(data.get('trxId') or data.get('paymentRequestId') or '').strip()
        paid_obj = data.get('paidAmount') if isinstance(data.get('paidAmount'), dict) else {}
        paid_val = paid_obj.get('value')

        tagihan = None
        if va_no:
            tagihan = TagihanPendaftaran.objects.select_related('pendaftar').filter(briva_no=va_no).first()
        if not tagihan and trx_id:
            tagihan = TagihanPendaftaran.objects.select_related('pendaftar').filter(partner_reference_no=trx_id).first()

        if not tagihan:
            _log_bri_tx(
                None, "BRI_SNAP_BRIVA", "BRIVA_CALLBACK",
                partner_ref=trx_id, http_status=404, response_code="4042512",
                req_payload=data, is_success=False, error_msg="Bill Not Found",
            )
            return Response({"responseCode": "4042512", "responseMessage": "Bill Not Found"}, status=status.HTTP_404_NOT_FOUND)

        flag_status = str(data.get('paymentFlagStatus') or data.get('trxStatus') or '').strip().upper()
        if flag_status and flag_status not in ('00', 'SUCCESS', 'PAID', 'Y'):
            _log_bri_tx(
                tagihan, "BRI_SNAP_BRIVA", "BRIVA_CALLBACK",
                partner_ref=trx_id or tagihan.partner_reference_no,
                http_status=200, response_code="2002500",
                req_payload=data, is_success=False,
                error_msg=f"Status pembayaran BRIVA non-sukses: {flag_status}",
            )
            return Response({"responseCode": "2002500", "responseMessage": "Successful"}, status=status.HTTP_200_OK)

        _, paid_ok = mark_tagihan_paid(tagihan.id, metode='BRIVA', bri_ref=trx_id, paid_amount=paid_val)
        _log_bri_tx(
            tagihan, "BRI_SNAP_BRIVA", "BRIVA_CALLBACK",
            partner_ref=trx_id or tagihan.partner_reference_no,
            http_status=200 if paid_ok else 400,
            response_code="2002500" if paid_ok else "4002513",
            req_payload=data, is_success=paid_ok,
            error_msg="" if paid_ok else "Invalid Paid Amount",
        )
        if not paid_ok:
            return Response({"responseCode": "4002513", "responseMessage": "Invalid Amount"}, status=status.HTTP_400_BAD_REQUEST)

        return Response({
            "responseCode": "2002500",
            "responseMessage": "Successful",
            "virtualAccountData": {
                "partnerServiceId": data.get('partnerServiceId', ''),
                "customerNo": data.get('customerNo', ''),
                "virtualAccountNo": tagihan.briva_no,
                "virtualAccountName": tagihan.pendaftar.nama_lengkap[:40],
                "paymentRequestId": trx_id,
            },
        }, status=status.HTTP_200_OK)


class AdminPaymentLogsAPIView(generics.ListAPIView):
    serializer_class = PaymentTransactionLogSerializer
    permission_classes = [IsPPDBAdmin]

    def get_queryset(self):
        return PaymentTransactionLog.objects.select_related('tagihan__pendaftar').all().order_by('-created_at')[:200]
