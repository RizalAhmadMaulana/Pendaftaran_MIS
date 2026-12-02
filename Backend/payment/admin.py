from django.contrib import admin
from .models import PengaturanSistem, TagihanPendaftaran, VoucherDiskon, PaymentTransactionLog


@admin.register(PengaturanSistem)
class PengaturanSistemAdmin(admin.ModelAdmin):
    list_display = ('id', 'is_production', 'merchant_id', 'terminal_id', 'channel_id')


@admin.register(VoucherDiskon)
class VoucherDiskonAdmin(admin.ModelAdmin):
    list_display = ('kode', 'nominal_diskon', 'kuota', 'terpakai', 'is_active', 'berlaku_sampai')
    list_filter = ('is_active',)
    search_fields = ('kode', 'deskripsi')


@admin.register(TagihanPendaftaran)
class TagihanPendaftaranAdmin(admin.ModelAdmin):
    list_display = (
        'pendaftar',
        'metode_pembayaran',
        'total_tagihan',
        'status',
        'partner_reference_no',
        'bri_reference_no',
        'paid_at',
        'created_at',
    )
    list_filter = ('status', 'metode_pembayaran')
    search_fields = ('pendaftar__no_registrasi', 'pendaftar__nama_lengkap', 'partner_reference_no', 'briva_no')
    readonly_fields = ('access_token', 'created_at', 'updated_at', 'paid_at')


@admin.register(PaymentTransactionLog)
class PaymentTransactionLogAdmin(admin.ModelAdmin):
    list_display = (
        'created_at',
        'provider',
        'action',
        'partner_reference_no',
        'http_status',
        'response_code',
        'is_success',
    )
    list_filter = ('provider', 'action', 'is_success')
    search_fields = ('external_id', 'partner_reference_no', 'bri_reference_no')
    readonly_fields = ('created_at',)
