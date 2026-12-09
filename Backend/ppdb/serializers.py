import os
import re
from django.contrib.auth.password_validation import validate_password
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from .models import Pendaftar, JadwalSeleksi, UnitPendidikan, GelombangPendaftaran
from .totp import verify_totp_code

BULAN_INDONESIA = {
    1: 'Januari', 2: 'Februari', 3: 'Maret', 4: 'April', 5: 'Mei', 6: 'Juni',
    7: 'Juli', 8: 'Agustus', 9: 'September', 10: 'Oktober', 11: 'November', 12: 'Desember'
}


def format_indo_date(d):
    if not d:
        return ""
    return f"{d.day} {BULAN_INDONESIA.get(d.month, '')} {d.year}"


class GelombangPendaftaranSerializer(serializers.ModelSerializer):
    status_waktu = serializers.SerializerMethodField()

    class Meta:
        model = GelombangPendaftaran
        fields = [
            'id', 'unit', 'nama_gelombang', 'tanggal_mulai', 'tanggal_selesai',
            'biaya_pendaftaran', 'is_aktif', 'status_waktu'
        ]

    def get_status_waktu(self, obj):
        today = timezone.localdate()
        if today < obj.tanggal_mulai:
            return 'AKAN_DATANG'
        elif obj.tanggal_mulai <= today <= obj.tanggal_selesai:
            return 'AKTIF' if obj.is_aktif else 'NONAKTIF'
        else:
            return 'BERAKHIR'


class UnitPendidikanSerializer(serializers.ModelSerializer):
    gelombang_list = GelombangPendaftaranSerializer(many=True, read_only=True)
    gelombang_aktif_data = serializers.SerializerMethodField()
    is_open = serializers.SerializerMethodField()
    biaya_aktif = serializers.SerializerMethodField()
    nama_gelombang_aktif = serializers.SerializerMethodField()
    masa_pendaftaran_teks = serializers.SerializerMethodField()
    syarat_pendaftaran = serializers.JSONField(required=False)
    berkas_pendaftaran = serializers.JSONField(required=False)

    class Meta:
        model = UnitPendidikan
        fields = [
            'id', 'kode', 'nama', 'kategori_label', 'lokasi_kampus',
            'deskripsi_singkat', 'profil_lembaga', 'syarat_pendaftaran',
            'berkas_pendaftaran', 'is_active', 'urutan', 'gelombang_list',
            'gelombang_aktif_data', 'is_open', 'biaya_aktif', 'nama_gelombang_aktif',
            'masa_pendaftaran_teks'
        ]

    def get_gelombang_aktif_data(self, obj):
        active_gel = obj.get_active_gelombang()
        if active_gel:
            return GelombangPendaftaranSerializer(active_gel).data
        return None

    def get_is_open(self, obj):
        return obj.get_active_gelombang() is not None

    def get_biaya_aktif(self, obj):
        active_gel = obj.get_active_gelombang()
        return active_gel.biaya_pendaftaran if active_gel else 0

    def get_nama_gelombang_aktif(self, obj):
        active_gel = obj.get_active_gelombang()
        return active_gel.nama_gelombang if active_gel else "Pendaftaran Ditutup"

    def get_masa_pendaftaran_teks(self, obj):
        active_gel = obj.get_active_gelombang()
        if active_gel:
            tgl_mulai = format_indo_date(active_gel.tanggal_mulai)
            tgl_selesai = format_indo_date(active_gel.tanggal_selesai)
            return f"{tgl_mulai} - {tgl_selesai}"
        return "Pendaftaran Sedang Ditutup"


class OtpRequiredException(Exception):
    """Ditangkap saat Admin terverifikasi sandi tetapi belum menyertakan kode OTP 2FA."""


class CustomTokenObtainPairSerializer(TokenObtainPairSerializer):
    otp_code = serializers.CharField(required=False, allow_blank=True, write_only=True)

    def validate(self, attrs):
        otp_code = attrs.pop('otp_code', '')
        data = super().validate(attrs)
        user = self.user
        is_admin = bool(user.is_staff or user.is_superuser)
        totp_enabled = os.getenv('ADMIN_TOTP_ENABLED', 'False').strip().lower() in ('1', 'true', 'yes', 'on')

        if is_admin and totp_enabled:
            if not str(otp_code or '').strip():
                raise OtpRequiredException('Verifikasi 2FA diperlukan. Masukkan kode OTP Authenticator (6 digit).')
            totp_secret = os.getenv('ADMIN_TOTP_SECRET', '').strip()
            if not totp_secret or not verify_totp_code(totp_secret, otp_code):
                raise AuthenticationFailed('Kode OTP Authenticator tidak valid atau sudah kedaluwarsa.')
            data['mfa_verified'] = True
        else:
            data['mfa_verified'] = False

        role = 'admin' if is_admin else 'siswa'
        data['role'] = role
        data['username'] = user.username
        data['name'] = user.first_name if user.first_name else user.username
        return data


class ChangePasswordSerializer(serializers.Serializer):
    old_password = serializers.CharField(required=True, write_only=True)
    new_password = serializers.CharField(required=True, write_only=True)
    confirm_password = serializers.CharField(required=True, write_only=True)

    def validate(self, attrs):
        if attrs['new_password'] != attrs['confirm_password']:
            raise serializers.ValidationError({"confirm_password": "Konfirmasi kata sandi baru tidak cocok."})
        user = self.context['request'].user
        if not user.check_password(attrs['old_password']):
            raise serializers.ValidationError({"old_password": "Kata sandi lama tidak sesuai."})
        validate_password(attrs['new_password'], user=user)
        return attrs


class PendaftarSerializer(serializers.ModelSerializer):
    jadwal_detail = serializers.SerializerMethodField()
    tagihan = serializers.SerializerMethodField()
    invoice_token = serializers.SerializerMethodField()

    class Meta:
        model = Pendaftar
        fields = '__all__'
        # CRITICAL SECURITY: Calon siswa tidak boleh memodifikasi status bayar, dokumen, seleksi, jadwal, maupun unit
        read_only_fields = (
            'no_registrasi',
            'created_at',
            'unit',
            'status_pembayaran',
            'status_dokumen',
            'status_seleksi',
            'jadwal',
        )

    def get_tagihan(self, obj):
        try:
            if hasattr(obj, 'tagihan') and obj.tagihan:
                from payment.serializers import TagihanSerializer
                return TagihanSerializer(obj.tagihan).data
        except Exception:
            pass
        return None

    def get_invoice_token(self, obj):
        try:
            if hasattr(obj, 'tagihan') and obj.tagihan:
                return str(obj.tagihan.access_token)
        except Exception:
            pass
        return None

    def get_jadwal_detail(self, obj):
        if obj.jadwal:
            return {
                "id": obj.jadwal.id,
                "gelombang": obj.jadwal.gelombang,
                "tanggal": obj.jadwal.tanggal,
                "waktu": f"{obj.jadwal.waktu_mulai.strftime('%H:%M')} - {obj.jadwal.waktu_selesai.strftime('%H:%M')}",
                "lokasi": obj.jadwal.lokasi,
                "deskripsi": obj.jadwal.deskripsi,
            }
        return None

    def to_internal_value(self, data):
        mutable_data = {}
        file_fields = {'file_kk', 'file_akta', 'file_foto', 'file_ijazah', 'file_raport'}
        for key in data:
            value = data.get(key)
            snake_key = re.sub(r'(?<!^)(?=[A-Z])', '_', key).lower()
            if snake_key in file_fields and (value == '' or value == 'null' or value == 'undefined' or value is None):
                continue
            if snake_key == 'tanggal_lahir' and (value == '' or value is None):
                value = None
            mutable_data[snake_key] = value
        return super().to_internal_value(mutable_data)


class JadwalSeleksiSerializer(serializers.ModelSerializer):
    total_peserta = serializers.SerializerMethodField()
    nama_unit = serializers.SerializerMethodField()

    class Meta:
        model = JadwalSeleksi
        fields = '__all__'

    def get_total_peserta(self, obj):
        cnt = obj.peserta_list.count()
        if cnt == 0 and obj.unit:
            return Pendaftar.objects.filter(unit__iexact=obj.unit).count()
        return cnt

    def get_nama_unit(self, obj):
        return obj.unit.upper() if obj.unit else "SD"


class AdminPendaftarSerializer(serializers.ModelSerializer):
    tagihan = serializers.SerializerMethodField()
    jadwal_detail = serializers.SerializerMethodField()

    class Meta:
        model = Pendaftar
        fields = '__all__'

    def get_tagihan(self, obj):
        try:
            if hasattr(obj, 'tagihan') and obj.tagihan:
                from payment.serializers import TagihanSerializer
                return TagihanSerializer(obj.tagihan).data
        except Exception:
            pass
        return None

    def get_jadwal_detail(self, obj):
        if obj.jadwal:
            return {
                "id": obj.jadwal.id,
                "gelombang": obj.jadwal.gelombang,
                "tanggal": obj.jadwal.tanggal,
                "waktu": f"{obj.jadwal.waktu_mulai.strftime('%H:%M')} - {obj.jadwal.waktu_selesai.strftime('%H:%M')}",
                "lokasi": obj.jadwal.lokasi,
            }
        return None
