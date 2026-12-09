from datetime import date, timedelta
import json
from unittest.mock import MagicMock, patch
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from ppdb.models import Pendaftar
from .bri_api import (
    create_briva,
    delete_briva,
    generate_external_id,
    generate_hmac_signature,
    generate_qris_dynamic,
    generate_rsa_signature,
    get_briva_report,
    inquiry_briva_status,
    mark_tagihan_paid,
    query_qris_status,
    update_briva,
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
            bri_reference_no="409676201434",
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
        self.assertEqual(res.data.get("responseCode"), "2003400")
        self.tagihan.refresh_from_db()
        self.assertEqual(self.tagihan.status, "UNPAID")

    @patch("payment.views.verify_bri_callback_signature", return_value=(True, "Mock OK"))
    def test_briva_push_notification_official_payload_marks_paid(self, _mock_sig):
        payload = {
            "partnerServiceId": "   77777",
            "customerNo": "000000888111",
            "virtualAccountNo": "   77777000000888111",
            "paymentRequestId": "2027912345671234567",
            "trxDateTime": "2026-12-09T10:15:00+07:00",
            "additionalInfo": {
                "idApp": "24123244",
                "passApp": "354324134",
                "paymentAmount": "350445",
                "terminalId": "1",
                "bankId": "002",
            },
        }
        res = self.client.post(
            "/api/payment/snap/v1.0/transfer-va/notify-payment-intrabank/",
            payload,
            format="json",
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data.get("responseCode"), "2003400")
        self.assertEqual(res.data.get("virtualAccountData", {}).get("paymentStatus"), "Success")
        self.tagihan.refresh_from_db()
        self.pendaftar.refresh_from_db()
        self.assertEqual(self.tagihan.status, "PAID")
        self.assertEqual(self.tagihan.bri_reference_no, "2027912345671234567")
        self.assertEqual(self.pendaftar.status_pembayaran, "LUNAS")

    @patch("payment.views.verify_bri_callback_signature", return_value=(True, "Mock OK"))
    def test_briva_push_notification_rejects_short_pay(self, _mock_sig):
        res = self.client.post(
            "/api/payment/bri/callback/briva/",
            {
                "partnerServiceId": "   77777",
                "customerNo": "000000888111",
                "virtualAccountNo": "   77777000000888111",
                "paymentRequestId": "2027912345679999",
                "trxDateTime": "2026-12-09T10:15:00+07:00",
                "additionalInfo": {"paymentAmount": "100000"},
            },
            format="json",
        )
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.data.get("responseCode"), "4003413")
        self.tagihan.refresh_from_db()
        self.assertEqual(self.tagihan.status, "UNPAID")

    @patch.dict("os.environ", {
        "BRI_WEBHOOK_VERIFY_SIGNATURE": "True",
        "BRI_WEBHOOK_VERIFY_TIMESTAMP": "False",
        "BRI_CLIENT_SECRET": "test_secret_12345",
    })
    def test_webhook_hmac_signature_verification(self):
        path = "/api/payment/bri/callback/briva/"
        body = {
            "partnerServiceId": "   77777",
            "customerNo": "000000888111",
            "virtualAccountNo": "   77777000000888111",
            "paymentRequestId": "SIGTEST001",
            "trxDateTime": "2026-12-09T10:15:00+07:00",
            "additionalInfo": {"paymentAmount": "350445"},
        }
        raw_body = json.dumps(body)
        timestamp = "2026-12-09T10:15:00+07:00"
        bearer = "tok_bri_123"
        valid_sig = generate_hmac_signature("POST", path, bearer, raw_body, timestamp, "test_secret_12345")

        res_bad = self.client.post(
            path,
            data=raw_body,
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {bearer}",
            HTTP_X_TIMESTAMP=timestamp,
            HTTP_X_SIGNATURE="invalid_sig",
        )
        self.assertEqual(res_bad.status_code, 401)
        self.assertEqual(res_bad.data.get("responseCode"), "4013401")

        res_ok = self.client.post(
            path,
            data=raw_body,
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {bearer}",
            HTTP_X_TIMESTAMP=timestamp,
            HTTP_X_SIGNATURE=valid_sig,
        )
        self.assertEqual(res_ok.status_code, 200)
        self.assertEqual(res_ok.data.get("responseCode"), "2003400")

    @patch("payment.bri_api.get_b2b_snap_token", return_value="dummy_token")
    @patch("payment.bri_api.requests.request")
    @patch.dict("os.environ", {
        "BRI_CLIENT_SECRET": "test_secret_12345",
        "BRI_MERCHANT_ID": "00007100010926",
        "BRI_TERMINAL_ID": "213141251124",
        "BRI_BRIVA_INSTITUTION_CODE": "77777",
        "BRI_BRIVA_NO": "77777",
    })
    def test_qris_v11_and_briva_ws_endpoints_and_payloads(self, mock_request, _mock_token):
        mock_res = MagicMock()
        mock_res.status_code = 200
        mock_res.content = b'{}'

        # 1. QRIS Inquiry v1.1 uses /snap/v1.1/qr/qr-mpm-query & additionalInfo.terminalId
        mock_res.json.return_value = {
            "responseCode": "2005100",
            "responseMessage": "Successful",
            "originalReferenceNo": "409676201434",
            "serviceCode": "47",
            "latestTransactionStatus": "00",
            "transactionStatusDesc": "Successfully",
            "amount": {"value": "350445.00", "currency": "IDR"},
        }
        mock_request.return_value = mock_res
        res_qris = query_qris_status(self.tagihan)
        self.assertTrue(res_qris["paid"])
        call_args = mock_request.call_args
        self.assertEqual(call_args[0][0], "POST")
        self.assertTrue(call_args[0][1].endswith("/snap/v1.1/qr/qr-mpm-query"))
        sent_qris_body = json.loads(call_args[1]["data"])
        self.assertEqual(sent_qris_body["originalReferenceNo"], "409676201434")
        self.assertEqual(sent_qris_body["additionalInfo"]["terminalId"], "213141251124")

        # 2. BRIVA Inquiry Status uses /snap/v1.0/transfer-va/status & additionalInfo.paidStatus
        self.tagihan.status = "UNPAID"
        self.tagihan.save(update_fields=["status"])
        mock_res.json.return_value = {
            "responseCode": "2002600",
            "responseMessage": "Successful",
            "virtualAccountData": {"partnerServiceId": "   77777"},
            "additionalInfo": {"paidStatus": "Y"},
        }
        res_briva = inquiry_briva_status(self.tagihan)
        self.assertTrue(res_briva["paid"])
        self.assertTrue(mock_request.call_args[0][1].endswith("/snap/v1.0/transfer-va/status"))

        # 3. BRIVA Create, Update (PUT), Report (POST), Delete (DELETE)
        mock_res.json.return_value = {
            "responseCode": "2002700",
            "responseMessage": "Successful",
            "virtualAccountData": {"virtualAccountNo": "   77777000000888111"},
        }
        self.assertTrue(create_briva(self.tagihan)["success"])
        self.assertTrue(mock_request.call_args[0][1].endswith("/snap/v1.0/transfer-va/create-va"))

        mock_res.json.return_value = {"responseCode": "2002800", "responseMessage": "Successful"}
        self.assertTrue(update_briva(self.tagihan)["success"])
        self.assertEqual(mock_request.call_args[0][0], "PUT")
        self.assertTrue(mock_request.call_args[0][1].endswith("/snap/v1.0/transfer-va/update-va"))

        mock_res.json.return_value = {"responseCode": "2003500", "responseMessage": "Successful", "virtualAccountData": []}
        self.assertTrue(get_briva_report("2026-12-09")["success"])
        self.assertTrue(mock_request.call_args[0][1].endswith("/snap/v1.0/transfer-va/report"))

        mock_res.json.return_value = {"responseCode": "2003100", "responseMessage": "Successful"}
        self.assertTrue(delete_briva(self.tagihan)["success"])
        self.assertEqual(mock_request.call_args[0][0], "DELETE")
        self.assertTrue(mock_request.call_args[0][1].endswith("/snap/v1.0/transfer-va/delete-va"))

    @override_settings(DEBUG=True)
    @patch.dict("os.environ", {"BRI_IS_PRODUCTION": "False", "BRI_BRIVA_INSTITUTION_CODE": "77777", "BRI_BRIVA_NO": "77777"})
    def test_admin_sandbox_simulate_callback(self):
        self.client.force_authenticate(user=self.siswa_user)
        res_forbidden = self.client.post(
            "/api/payment/admin/sandbox/simulate-callback/",
            {"no_registrasi": self.pendaftar.no_registrasi, "metode": "BRIVA"},
            format="json",
        )
        self.assertEqual(res_forbidden.status_code, 403)

        self.client.force_authenticate(user=self.admin_user)
        res_ok = self.client.post(
            "/api/payment/admin/sandbox/simulate-callback/",
            {"no_registrasi": self.pendaftar.no_registrasi, "metode": "BRIVA"},
            format="json",
        )
        self.assertEqual(res_ok.status_code, 200)
        self.assertEqual(res_ok.data["callback_response"]["responseCode"], "2003400")
        self.tagihan.refresh_from_db()
        self.assertEqual(self.tagihan.status, "PAID")

    @override_settings(DEBUG=False)
    @patch.dict("os.environ", {
        "BRI_IS_PRODUCTION": "True",
        "BRI_SANDBOX_FALLBACK_GENERATE": "True",
        "BRI_CLIENT_SECRET": "test_secret_12345",
        "BRI_MERCHANT_ID": "00007100010926",
        "BRI_TERMINAL_ID": "213141251124",
    })
    @patch("payment.bri_api.get_b2b_snap_token", return_value=None)
    def test_sandbox_fallback_never_runs_in_production(self, _mock_tok):
        res = generate_qris_dynamic(self.tagihan)
        self.assertFalse(res.get("success"))

    @override_settings(DEBUG=True)
    @patch.dict("os.environ", {
        "BRI_IS_PRODUCTION": "False",
        "BRI_SANDBOX_FALLBACK_GENERATE": "True",
        "BRI_CLIENT_SECRET": "test_secret_12345",
        "BRI_MERCHANT_ID": "00007100010926",
        "BRI_TERMINAL_ID": "213141251124",
    })
    @patch("payment.bri_api.get_b2b_snap_token", return_value=None)
    def test_sandbox_fallback_works_in_debug_sandbox(self, _mock_tok):
        res = generate_qris_dynamic(self.tagihan)
        self.assertTrue(res.get("success"))
        self.assertTrue(res.get("sandboxFallback"))
        self.assertTrue(res.get("qrContent", "").startswith("000201"))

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

    @patch.dict("os.environ", {
        "BRI_WEBHOOK_VERIFY_SIGNATURE": "False",
        "BRI_WEBHOOK_VERIFY_TIMESTAMP": "True",
    })
    def test_webhook_rejects_missing_timestamp_when_enabled(self):
        res = self.client.post(
            "/api/payment/bri/callback/briva/",
            {"virtualAccountNo": self.tagihan.briva_no, "additionalInfo": {"paymentAmount": "350445"}},
            format="json",
        )
        self.assertEqual(res.status_code, 401)
        self.assertEqual(res.data.get("responseCode"), "4013401")
        self.tagihan.refresh_from_db()
        self.assertEqual(self.tagihan.status, "UNPAID")

    @patch.dict("os.environ", {
        "BRI_IS_PRODUCTION": "True",
        "BRI_WEBHOOK_VERIFY_SIGNATURE": "False",
        "BRI_WEBHOOK_VERIFY_TIMESTAMP": "False",
    })
    def test_webhook_rejects_unverified_signature_in_production(self):
        res = self.client.post(
            "/api/payment/bri/callback/briva/",
            {"virtualAccountNo": self.tagihan.briva_no, "additionalInfo": {"paymentAmount": "350445"}},
            format="json",
        )
        self.assertEqual(res.status_code, 401)
        self.assertEqual(res.data.get("responseCode"), "4013401")

    @patch("payment.bri_api.get_b2b_snap_token", return_value="dummy_token")
    @patch("payment.bri_api.requests.request")
    @patch.dict("os.environ", {
        "BRI_CLIENT_SECRET": "test_secret_12345",
        "BRI_BRIVA_INSTITUTION_CODE": "77777",
        "BRI_BRIVA_NO": "77777",
    })
    def test_create_briva_conflict_409_falls_back_to_update_va(self, mock_request, _mock_token):
        conflict_res = MagicMock(status_code=409, content=b'{"responseCode":"4092701"}', text="Conflict")
        conflict_res.json.return_value = {"responseCode": "4092701", "responseMessage": "Conflict"}

        update_res = MagicMock(status_code=200, content=b'{"responseCode":"2002800"}', text="Successful")
        update_res.json.return_value = {"responseCode": "2002800", "responseMessage": "Successful"}

        mock_request.side_effect = [conflict_res, update_res]
        res = create_briva(self.tagihan)
        self.assertTrue(res.get("success"))
        self.assertTrue(res.get("updatedExisting"))
        self.assertEqual(mock_request.call_count, 2)
        self.assertEqual(mock_request.call_args_list[1][0][0], "PUT")
        self.assertTrue(mock_request.call_args_list[1][0][1].endswith("/snap/v1.0/transfer-va/update-va"))

    @patch("payment.views.update_briva", return_value={"success": True, "brivaNo": "77777000000888111"})
    @patch("payment.views.create_briva")
    def test_regenerate_existing_briva_prefers_update_va(self, mock_create, mock_update):
        res = self.client.post(
            f"/api/payment/regenerate/{self.pendaftar.no_registrasi}/",
            {"metode": "BRIVA"},
            format="json",
            HTTP_X_INVOICE_TOKEN=str(self.tagihan.access_token),
        )
        self.assertEqual(res.status_code, 200)
        mock_update.assert_called_once()
        mock_create.assert_not_called()

    def test_admin_bri_config_status_endpoint_rbac_and_no_secret_leak(self):
        res_siswa = self.client.get("/api/payment/admin/status/")
        self.assertEqual(res_siswa.status_code, 401)

        self.client.force_authenticate(user=self.siswa_user)
        self.assertEqual(self.client.get("/api/payment/admin/status/").status_code, 403)

        self.client.force_authenticate(user=self.admin_user)
        res_admin = self.client.get("/api/payment/admin/status/")
        self.assertEqual(res_admin.status_code, 200)
        self.assertNotIn("client_secret", res_admin.data)
        self.assertNotIn("private_key", res_admin.data)
        self.assertIn("webhook_verify_signature", res_admin.data)
