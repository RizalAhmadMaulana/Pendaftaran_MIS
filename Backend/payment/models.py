import uuid
from django.db import models
from ppdb.models import Pendaftar
from ppdb.validators import safe_bukti_upload_path, validate_uploaded_document


class PengaturanSistem(models.Model):
    """
    Konfigurasi opsional BRI API via Database Admin.
    Prioritas utama tetap membaca dari Environment Variables (.env) demi keamanan standar perbankan.
    """
    bri_client_id = models.CharField(max_length=255, blank=True, default='')
    bri_client_secret = models.CharField(max_length=255, blank=True, default='')
    partner_id = models.CharField(max_length=100, blank=True, default='', help_text="X-PARTNER-ID (umumnya sama dengan Client ID)")
    channel_id = models.CharField(max_length=30, blank=True, default='95221', help_text="CHANNEL-ID SNAP BI")
    merchant_id = models.CharField(max_length=100, blank=True, default='', help_text="ID Merchant QRIS BRI")
    terminal_id = models.CharField(max_length=100, blank=True, default='', help_text="ID Terminal QRIS BRI")
    briva_institution_code = models.CharField(max_length=50, blank=True, default='', help_text="Kode Institusi / Partner Service ID BRIVA")
    briva_no = models.CharField(max_length=50, blank=True, default='', help_text="Prefix / Kode BRIVA Sekolah")
    private_key = models.TextField(blank=True, null=True, help_text="Disarankan pakai BRI_PRIVATE_KEY_PATH di .env daripada menyimpan plaintext di DB")
    bri_public_key = models.TextField(blank=True, null=True, help_text="Public Key dari BRI untuk verifikasi callback webhook masuk")
    is_production = models.BooleanField(default=False, help_text="False = Sandbox BRI, True = Production BRI")

    class Meta:
        verbose_name_plural = "Pengaturan Sistem"

    def __str__(self):
        mode = "PRODUCTION" if self.is_production else "SANDBOX"
        return f"Konfigurasi BRI API ({mode})"


class VoucherDiskon(models.Model):
    kode = models.CharField(max_length=50, unique=True, db_index=True)
    deskripsi = models.CharField(max_length=200, blank=True, default='')
    nominal_diskon = models.IntegerField(default=0)
    kuota = models.IntegerField(default=100, help_text="0 = tidak terbatas")
    terpakai = models.IntegerField(default=0)
    is_active = models.BooleanField(default=True)
    berlaku_sampai = models.DateField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Voucher Diskon"
        verbose_name_plural = "Voucher Diskon"
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.kode} (-Rp {self.nominal_diskon:,})"


class TagihanPendaftaran(models.Model):
    pendaftar = models.OneToOneField(Pendaftar, on_delete=models.CASCADE, related_name='tagihan')
    access_token = models.UUIDField(default=uuid.uuid4, editable=False, help_text="Token unik akses halaman invoice publik pasca-registrasi")
    kode_unik = models.IntegerField(default=0)
    biaya_pokok = models.IntegerField()
    kode_voucher = models.CharField(max_length=50, blank=True, default='')
    potongan_voucher = models.IntegerField(default=0)
    total_tagihan = models.IntegerField()
    status = models.CharField(max_length=20, default='UNPAID', db_index=True)
    metode_pembayaran = models.CharField(max_length=20, default='QRIS')  # QRIS | BRIVA | MANUAL
    partner_reference_no = models.CharField(max_length=64, blank=True, default='', db_index=True)
    bri_reference_no = models.CharField(max_length=64, blank=True, default='')
    qris_string = models.TextField(blank=True, null=True, help_text="Data QR MPM Dinamis dari BRI SNAP")
    qris_expired_at = models.DateTimeField(blank=True, null=True)
    briva_no = models.CharField(max_length=32, blank=True, default='', help_text="Nomor Virtual Account BRIVA")
    briva_expired_at = models.DateTimeField(blank=True, null=True)
    paid_at = models.DateTimeField(blank=True, null=True)
    bukti_pembayaran = models.FileField(
        upload_to=safe_bukti_upload_path,
        validators=[validate_uploaded_document],
        blank=True,
        null=True,
        help_text="Bukti transfer / struk pembayaran manual"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Tagihan {self.pendaftar.no_registrasi} - Rp {self.total_tagihan} ({self.status})"


class PaymentTransactionLog(models.Model):
    """
    Audit trail lengkap transaksi pembayaran & komunikasi API BRI SNAP untuk rekonsiliasi keuangan.
    Tidak menyimpan client_secret, private_key, atau bearer token.
    """
    tagihan = models.ForeignKey(
        TagihanPendaftaran,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='transaction_logs',
    )
    provider = models.CharField(max_length=30, default='BRI_SNAP_QRIS')
    action = models.CharField(max_length=40)
    external_id = models.CharField(max_length=64, blank=True, default='', db_index=True)
    partner_reference_no = models.CharField(max_length=64, blank=True, default='', db_index=True)
    bri_reference_no = models.CharField(max_length=64, blank=True, default='')
    http_status = models.IntegerField(null=True, blank=True)
    response_code = models.CharField(max_length=20, blank=True, default='')
    request_payload = models.JSONField(default=dict, blank=True)
    response_payload = models.JSONField(default=dict, blank=True)
    is_success = models.BooleanField(default=False)
    error_message = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Log Transaksi Pembayaran"
        verbose_name_plural = "Log Transaksi Pembayaran"
        ordering = ['-created_at']

    def __str__(self):
        return f"[{self.provider}] {self.action} ({self.response_code or self.http_status})"
