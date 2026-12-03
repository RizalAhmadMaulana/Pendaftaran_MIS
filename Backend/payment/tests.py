from datetime import date, timedelta
from unittest.mock import patch
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from ppdb.models import Pendaftar
from .bri_api import (
    generate_external_id,
    generate_hmac_signature,
    generate_rsa_signature,
    mark_tagihan_paid,
)
from .models import TagihanPendaftaran, VoucherDiskon


class BriPaymentAndSecurityTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.pendaftar = Pendaftar.objects.create(
            no_registrasi="MIS-2026-888111",
            unit="SMP",
            nama_lengkap="Santri Uji Sandbox",
            tanggal_lahir=date(2014, 5, 10),
        )
        self.tagihan = TagihanPendaftaran.objects.create(
            pendaftar=self.pendaftar,
            biaya_pokok=350000,
            kode_unik=445,
            total_tagihan=350445,
            metode_pembayaran="QRIS",
            partner_reference_no="QRIS123456",
            briva_no="77777000000888111",
        )
        self.siswa_user = User.objects.create_user(username="MIS-2026-888111", password="PasswordKuat123")
        self.other_user = User.objects.create_user(username="MIS-2026-999999", password="PasswordKuat123")
        self.admin_user = User.objects.create_user(
            username="admin_ppdb", password="AdminPassword123", is_staff=True
        )

    def test_invoice_anti_idor_protection(self):
        url = f"/api/payment/tagihan/{self.pendaftar.no_registrasi}/"

        # Anon tanpa token harus ditolak 403
        res_anon = self.client.get(url)
        self.assertEqual(res_anon.status_code, 403)

        # User lain yang sudah login tetap ditolak 403
        self.client.force_authenticate(user=self.other_user)
        res_other = self.client.get(url)
        self.assertEqual(res_other.status_code, 403)

        # Pakai X-Invoice-Token valid diizinkan 200
        self.client.force_authenticate(user=None)
        res_token = self.client.get(url, HTTP_X_INVOICE_TOKEN=str(self.tagihan.access_token))
        self.assertEqual(res_token.status_code, 200)
        self.assertEqual(res_token.data["total_tagihan"], 350445)

        # Pemilik pendaftar login JWT diizinkan 200
        self.client.force_authenticate(user=self.siswa_user)
        res_owner = self.client.get(url)
        self.assertEqual(res_owner.status_code, 200)

    def test_snap_signatures_and_external_id_lengths(self):
        ext_qris = generate_external_id(max_length=36)
        self.assertTrue(ext_qris.isdigit())
        self.assertLessEqual(len(ext_qris), 36)

        ext_briva = generate_external_id(max_length=9)
        self.assertTrue(ext_briva.isdigit())
        self.assertEqual(len(ext_briva), 9)

        priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem_priv = priv.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode("utf-8")

        rsa_sig = generate_rsa_signature("client123", "2026-12-03T14:00:00+07:00", pem_priv)
        self.assertIsNotNone(rsa_sig)
        self.assertGreater(len(rsa_sig), 20)

        hmac_sig = generate_hmac_signature(
            "POST",
            "/snap/v1.1/qr/qr-mpm-generate",
            "tok123",
            '{"a":1}',
            "2026-12-03T14:00:00+07:00",
            "secret123",
        )
        self.assertTrue(len(hmac_sig) > 20)

    def test_mark_tagihan_paid_idempotent_and_anti_short_pay(self):
        # Pembayaran kurang dari tagihan harus ditolak
        _, ok_short = mark_tagihan_paid(self.tagihan.id, metode="QRIS", paid_amount=100000)
        self.assertFalse(ok_short)
        self.tagihan.refresh_from_db()
        self.assertEqual(self.tagihan.status, "UNPAID")

        # Pembayaran sesuai nominal berhasil melunaskan
        _, ok_full = mark_tagihan_paid(self.tagihan.id, metode="QRIS", bri_ref="BRI001", paid_amount=350445)
        self.assertTrue(ok_full)
        self.tagihan.refresh_from_db()
        self.pendaftar.refresh_from_db()
        self.assertEqual(self.tagihan.status, "PAID")
        self.assertEqual(self.pendaftar.status_pembayaran, "LUNAS")

        # Callback ulang tetap idempoten True
        _, ok_repeat = mark_tagihan_paid(self.tagihan.id, metode="QRIS", bri_ref="BRI001", paid_amount=350445)
        self.assertTrue(ok_repeat)

    @patch("payment.views.generate_qris_dynamic", return_value={"success": True})
    def test_apply_voucher_updates_total_and_quota(self, _mock_qris):
        voucher = VoucherDiskon.objects.create(
            kode="HEMAT50",
            nominal_diskon=50000,
            kuota=5,
            terpakai=0,
            is_active=True,
            berlaku_sampai=date.today() + timedelta(days=30),
        )
        res = self.client.post(
            f"/api/payment/apply-voucher/{self.pendaftar.no_registrasi}/",
            {"action": "apply", "kode_voucher": "HEMAT50"},
            format="json",
            HTTP_X_INVOICE_TOKEN=str(self.tagihan.access_token),
        )
        self.assertEqual(res.status_code, 200)
        self.tagihan.refresh_from_db()
        voucher.refresh_from_db()
        self.assertEqual(self.tagihan.total_tagihan, 300445)
        self.assertEqual(voucher.terpakai, 1)

    @patch("payment.views.verify_bri_callback_signature", return_value=(True, "Mock OK"))
    def test_briva_callback_ignores_non_success_flag(self, _mock_sig):
        res = self.client.post(
            "/api/payment/bri/callback/briva/",
            {
                "virtualAccountNo": self.tagihan.briva_no,
                "trxId": "VA001",
                "paymentFlagStatus": "01",
                "paidAmount": {"value": "350445.00", "currency": "IDR"},
            },
            format="json",
        )
        self.assertEqual(res.status_code, 200)
        self.tagihan.refresh_from_db()
        self.assertEqual(self.tagihan.status, "UNPAID")

    @override_settings(
        CORS_ALLOWED_ORIGINS=["http://localhost:5173"],
        CORS_ALLOW_ALL_ORIGINS=False,
    )
    def test_cors_preflight_allows_x_invoice_token_header(self):
        res = self.client.options(
            f"/api/payment/tagihan/{self.pendaftar.no_registrasi}/",
            HTTP_ORIGIN="http://localhost:5173",
            HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET",
            HTTP_ACCESS_CONTROL_REQUEST_HEADERS="x-invoice-token",
        )
        self.assertEqual(res.status_code, 200)
        allowed = res.headers.get("Access-Control-Allow-Headers", "").lower()
        self.assertIn("x-invoice-token", allowed)
