from datetime import date, timedelta
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework.test import APIClient

from .models import GelombangPendaftaran, Pendaftar, UnitPendidikan
from .validators import validate_uploaded_document


class PpdbSecurityAndRegistrationTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.unit = UnitPendidikan.objects.create(kode="SMP", nama="SMP Mentari Islamic School", is_active=True)
        today = date.today()
        self.gelombang = GelombangPendaftaran.objects.create(
            unit=self.unit,
            nama_gelombang="Gelombang 1",
            tanggal_mulai=today - timedelta(days=5),
            tanggal_selesai=today + timedelta(days=30),
            biaya_pendaftaran=350000,
            is_aktif=True,
        )
        self.siswa = User.objects.create_user(username="MIS-2026-111222", password="Password123")
        self.pendaftar = Pendaftar.objects.create(
            no_registrasi="MIS-2026-111222",
            unit="SMP",
            nama_lengkap="Calon Santri",
            tanggal_lahir=date(2014, 1, 15),
        )
        self.admin = User.objects.create_user(
            username="admin_test", password="AdminPassword123", is_staff=True
        )

    def test_admin_endpoints_enforce_rbac(self):
        self.assertEqual(self.client.get("/api/admin/pendaftar/").status_code, 401)
        self.client.force_authenticate(user=self.siswa)
        self.assertEqual(self.client.get("/api/admin/pendaftar/").status_code, 403)
        self.client.force_authenticate(user=self.admin)
        self.assertEqual(self.client.get("/api/admin/pendaftar/").status_code, 200)

    def test_student_cannot_mass_assign_payment_or_selection_status(self):
        self.client.force_authenticate(user=self.siswa)
        res = self.client.patch(
            "/api/dashboard-data/",
            {"status_pembayaran": "LUNAS", "status_seleksi": "LULUS", "nama_lengkap": "Nama Baru"},
            format="json",
        )
        self.assertEqual(res.status_code, 200)
        self.pendaftar.refresh_from_db()
        self.assertEqual(self.pendaftar.nama_lengkap, "Nama Baru")
        self.assertEqual(self.pendaftar.status_pembayaran, "PENDING")
        self.assertEqual(self.pendaftar.status_seleksi, "BELUM PENGUMUMAN")

    def test_magic_bytes_rejects_disguised_script_upload(self):
        fake_jpg = SimpleUploadedFile("malicious.jpg", b"<?php echo 'hacked'; ?>", content_type="image/jpeg")
        with self.assertRaises(ValidationError):
            validate_uploaded_document(fake_jpg)

        valid_pdf = SimpleUploadedFile("akta.pdf", b"%PDF-1.4\n%test", content_type="application/pdf")
        validate_uploaded_document(valid_pdf)
