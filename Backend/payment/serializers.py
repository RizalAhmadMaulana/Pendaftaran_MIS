from rest_framework import serializers
from .models import TagihanPendaftaran, PaymentTransactionLog, VoucherDiskon
from .bri_api import get_bri_config_dict


class TagihanSerializer(serializers.ModelSerializer):
    pendaftar_nama = serializers.CharField(source='pendaftar.nama_lengkap', read_only=True)
    pendaftar_no_registrasi = serializers.CharField(source='pendaftar.no_registrasi', read_only=True)
    pendaftar_unit = serializers.CharField(source='pendaftar.unit', read_only=True)
    is_production = serializers.SerializerMethodField()

    class Meta:
        model = TagihanPendaftaran
        fields = [
            'id',
            'pendaftar',
            'pendaftar_nama',
            'pendaftar_no_registrasi',
            'pendaftar_unit',
            'kode_unik',
            'biaya_pokok',
            'kode_voucher',
            'potongan_voucher',
            'total_tagihan',
            'status',
            'metode_pembayaran',
            'partner_reference_no',
            'bri_reference_no',
            'qris_string',
            'qris_expired_at',
            'briva_no',
            'briva_expired_at',
            'paid_at',
            'bukti_pembayaran',
            'is_production',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields

    def get_is_production(self, obj):
        return bool(get_bri_config_dict().get('is_production', False))


class PaymentTransactionLogSerializer(serializers.ModelSerializer):
    no_registrasi = serializers.CharField(source='tagihan.pendaftar.no_registrasi', read_only=True, default='-')

    class Meta:
        model = PaymentTransactionLog
        fields = [
            'id',
            'no_registrasi',
            'provider',
            'action',
            'external_id',
            'partner_reference_no',
            'bri_reference_no',
            'http_status',
            'response_code',
            'is_success',
            'error_message',
            'created_at',
        ]


class VoucherDiskonSerializer(serializers.ModelSerializer):
    class Meta:
        model = VoucherDiskon
        fields = ['id', 'kode', 'deskripsi', 'nominal_diskon', 'kuota', 'terpakai', 'is_active', 'berlaku_sampai']
