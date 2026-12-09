import logging
import secrets
from datetime import datetime, timedelta
from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, permissions, serializers, status
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView

from .models import Pendaftar, JadwalSeleksi, UnitPendidikan, GelombangPendaftaran
from .permissions import (
    IsPPDBAdmin,
    IsAdminOrReadOnly,
    LoginRateThrottle,
    DaftarRateThrottle,
    StatusCheckRateThrottle,
)
from .serializers import (
    PendaftarSerializer,
    AdminPendaftarSerializer,
    JadwalSeleksiSerializer,
    UnitPendidikanSerializer,
    GelombangPendaftaranSerializer,
    CustomTokenObtainPairSerializer,
    ChangePasswordSerializer,
    OtpRequiredException,
)

security_logger = logging.getLogger('security')


class CustomTokenObtainPairView(TokenObtainPairView):
    serializer_class = CustomTokenObtainPairSerializer
    permission_classes = [permissions.AllowAny]
    throttle_classes = [LoginRateThrottle]

    def post(self, request, *args, **kwargs):
        try:
            return super().post(request, *args, **kwargs)
        except OtpRequiredException as exc:
            return Response(
                {"requires_otp": True, "detail": str(exc)},
                status=status.HTTP_401_UNAUTHORIZED,
            )


class ChangePasswordAPIView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        serializer = ChangePasswordSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        user = request.user
        user.set_password(serializer.validated_data['new_password'])
        user.save(update_fields=['password'])
        return Response({"message": "Kata sandi berhasil diperbarui."}, status=status.HTTP_200_OK)


class CekStatusPublikAPIView(APIView):
    """
    Endpoint publik cek status pendaftaran & kelulusan.
    Wajib mencocokkan Nomor Registrasi DAN Tanggal Lahir untuk mencegah scraping data pribadi.
    Hanya mengembalikan data status non-sensitif (tanpa NIK/HP/Alamat).
    """
    permission_classes = [permissions.AllowAny]
    throttle_classes = [StatusCheckRateThrottle]

    def post(self, request):
        no_reg = str(request.data.get('no_registrasi') or '').strip().upper()
        tgl_lahir = str(request.data.get('tanggal_lahir') or '').strip()

        if not no_reg or not tgl_lahir:
            return Response(
                {"error": "Nomor Registrasi dan Tanggal Lahir wajib diisi untuk verifikasi identitas."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            parsed_dob = datetime.strptime(tgl_lahir, '%Y-%m-%d').date()
        except ValueError:
            return Response(
                {"error": "Format Tanggal Lahir tidak valid (gunakan YYYY-MM-DD)."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        pendaftar = Pendaftar.objects.filter(
            no_registrasi__iexact=no_reg,
            tanggal_lahir=parsed_dob,
        ).select_related('jadwal').first()

        if not pendaftar:
            return Response(
                {"error": "Data pendaftar tidak ditemukan atau tanggal lahir tidak sesuai."},
                status=status.HTTP_404_NOT_FOUND,
            )

        unit_obj = UnitPendidikan.objects.filter(kode__iexact=pendaftar.unit).first()
        nama_unit = unit_obj.nama if unit_obj else f"{pendaftar.unit.upper()} Mentari Islamic School"

        jadwal_info = None
        if pendaftar.jadwal:
            jadwal_info = (
                f"{pendaftar.jadwal.tanggal} "
                f"({pendaftar.jadwal.waktu_mulai.strftime('%H:%M')} - {pendaftar.jadwal.waktu_selesai.strftime('%H:%M')}) "
                f"di {pendaftar.jadwal.lokasi}"
            )

        return Response({
            "no_registrasi": pendaftar.no_registrasi,
            "nama_lengkap": pendaftar.nama_lengkap,
            "unit": nama_unit,
            "tanggal_daftar": pendaftar.created_at.strftime('%d %B %Y') if pendaftar.created_at else "-",
            "status_pembayaran": pendaftar.status_pembayaran,
            "status_dokumen": pendaftar.status_dokumen,
            "status_seleksi": pendaftar.status_seleksi,
            "jadwal_seleksi": jadwal_info,
        }, status=status.HTTP_200_OK)


class UnitPendidikanListAPIView(generics.ListCreateAPIView):
    queryset = UnitPendidikan.objects.all().order_by('urutan', 'id')
    serializer_class = UnitPendidikanSerializer
    permission_classes = [IsAdminOrReadOnly]

    def perform_create(self, serializer):
        instance = serializer.save()
        if not instance.gelombang_list.exists():
            today = timezone.localdate()
            GelombangPendaftaran.objects.create(
                unit=instance,
                nama_gelombang='Gelombang 1',
                tanggal_mulai=today,
                tanggal_selesai=today + timedelta(days=60),
                biaya_pendaftaran=250000,
                is_aktif=True
            )


class UnitPendidikanDetailAPIView(generics.RetrieveUpdateDestroyAPIView):
    queryset = UnitPendidikan.objects.all()
    serializer_class = UnitPendidikanSerializer
    permission_classes = [IsAdminOrReadOnly]

    def get_object(self):
        kode = self.kwargs.get('kode', '').strip()
        obj = UnitPendidikan.objects.filter(kode__iexact=kode).first()
        if not obj and kode.isdigit():
            obj = UnitPendidikan.objects.filter(id=int(kode)).first()
        if not obj:
            raise Http404(f"Unit pendidikan '{kode}' tidak ditemukan.")
        return obj


class GelombangListCreateAPIView(generics.ListCreateAPIView):
    queryset = GelombangPendaftaran.objects.all().order_by('tanggal_mulai', 'id')
    serializer_class = GelombangPendaftaranSerializer
    permission_classes = [IsAdminOrReadOnly]


class GelombangDetailAPIView(generics.RetrieveUpdateDestroyAPIView):
    queryset = GelombangPendaftaran.objects.all()
    serializer_class = GelombangPendaftaranSerializer
    permission_classes = [IsAdminOrReadOnly]


class AdminStatsAPIView(APIView):
    permission_classes = [IsPPDBAdmin]

    def get(self, request):
        total_pendaftar = Pendaftar.objects.count()
        total_lunas = Pendaftar.objects.filter(status_pembayaran__in=['PAID', 'LUNAS']).count()
        menunggu_pembayaran = Pendaftar.objects.filter(status_pembayaran__in=['UNPAID', 'PENDING']).count()
        verifikasi_berkas = Pendaftar.objects.filter(status_dokumen__icontains='VERIFIKASI').count()

        unit_rekap = []
        for unit in UnitPendidikan.objects.all().order_by('urutan', 'id'):
            cnt = Pendaftar.objects.filter(unit__iexact=unit.kode).count()
            active_g = unit.get_active_gelombang()
            unit_rekap.append({
                "id": unit.id,
                "kode": unit.kode,
                "nama": unit.nama,
                "total_pendaftar": cnt,
                "nama_gelombang_aktif": active_g.nama_gelombang if active_g else "Tidak Ada",
                "biaya_aktif": active_g.biaya_pendaftaran if active_g else 0,
                "is_open": active_g is not None,
            })

        return Response({
            "total_pendaftar": total_pendaftar,
            "total_lunas": total_lunas,
            "menunggu_pembayaran": menunggu_pembayaran,
            "verifikasi_berkas": verifikasi_berkas,
            "unit_rekap": unit_rekap
        })


class AdminPendaftarListAPIView(generics.ListAPIView):
    serializer_class = AdminPendaftarSerializer
    permission_classes = [IsPPDBAdmin]

    def get_queryset(self):
        qs = Pendaftar.objects.select_related('jadwal', 'tagihan').all().order_by('-created_at')
        search = self.request.query_params.get('search', '').strip()
        unit = self.request.query_params.get('unit', '').strip()
        pembayaran = self.request.query_params.get('pembayaran', '').strip()
        seleksi = self.request.query_params.get('seleksi', '').strip()

        if search:
            qs = qs.filter(
                Q(nama_lengkap__icontains=search) |
                Q(no_registrasi__icontains=search) |
                Q(nik__icontains=search)
            )
        if unit and unit != 'Semua':
            qs = qs.filter(unit__iexact=unit)
        if pembayaran and pembayaran != 'Semua':
            qs = qs.filter(status_pembayaran__iexact=pembayaran)
        if seleksi and seleksi != 'Semua':
            qs = qs.filter(status_seleksi__iexact=seleksi)
        return qs


class AdminPendaftarDetailAPIView(generics.RetrieveUpdateDestroyAPIView):
    queryset = Pendaftar.objects.select_related('jadwal', 'tagihan').all()
    serializer_class = AdminPendaftarSerializer
    permission_classes = [IsPPDBAdmin]

    def perform_update(self, serializer):
        instance = serializer.save()
        if hasattr(instance, 'tagihan') and instance.tagihan:
            if instance.status_pembayaran in ['PAID', 'LUNAS']:
                instance.tagihan.status = 'PAID'
                if not instance.tagihan.paid_at:
                    instance.tagihan.paid_at = timezone.now()
            else:
                instance.tagihan.status = 'UNPAID'
                instance.tagihan.paid_at = None
            instance.tagihan.save()

    def perform_destroy(self, instance):
        User.objects.filter(username=instance.no_registrasi).delete()
        instance.delete()


class PendaftarCreateAPIView(generics.CreateAPIView):
    queryset = Pendaftar.objects.all()
    serializer_class = PendaftarSerializer
    permission_classes = [permissions.AllowAny]
    throttle_classes = [DaftarRateThrottle]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def perform_create(self, serializer):
        unit_val = str(self.request.data.get('unit', '') or '').strip()
        if not unit_val:
            raise serializers.ValidationError({"unit": "Pilihan unit pendidikan wajib diisi."})

        unit_obj = (
            UnitPendidikan.objects.filter(kode__iexact=unit_val).first()
            or UnitPendidikan.objects.filter(nama__iexact=unit_val).first()
        )
        if not unit_obj:
            raise serializers.ValidationError({"unit": f"Unit pendidikan '{unit_val}' tidak ditemukan."})

        active_gelombang = unit_obj.get_active_gelombang()
        if not active_gelombang:
            raise serializers.ValidationError({
                "unit": f"Pendaftaran untuk unit '{unit_obj.nama}' saat ini sedang ditutup atau belum ada gelombang aktif."
            })

        biaya = active_gelombang.biaya_pendaftaran

        # Gunakan 6 digit acak kriptografis untuk mencegah enumerasi sederhana
        while True:
            random_6_digit = 100000 + secrets.randbelow(900000)
            generated_no = f"MIS-2026-{random_6_digit}"
            if not Pendaftar.objects.filter(no_registrasi=generated_no).exists():
                break

        with transaction.atomic():
            instance = serializer.save(no_registrasi=generated_no, unit=unit_obj.kode.upper())

            if any([instance.file_kk, instance.file_akta, instance.file_ijazah, instance.file_raport, instance.file_foto]):
                instance.status_dokumen = 'MENUNGGU VERIFIKASI'
                instance.save(update_fields=['status_dokumen'])

            default_password = (instance.nik or '').strip() or secrets.token_urlsafe(8)
            User.objects.create_user(
                username=generated_no,
                password=default_password,
                first_name=instance.nama_lengkap[:150]
            )

            from payment.models import TagihanPendaftaran
            kode_unik = 100 + secrets.randbelow(900)
            total = biaya + kode_unik

            tagihan = TagihanPendaftaran.objects.create(
                pendaftar=instance,
                biaya_pokok=biaya,
                kode_unik=kode_unik,
                total_tagihan=total,
                metode_pembayaran='QRIS',
            )

        # Eksekusi call eksternal BRI SNAP di luar atomic DB agar kegagalan jaringan bank tidak membatalkan pendaftaran
        from payment.bri_api import generate_qris_dynamic
        try:
            generate_qris_dynamic(tagihan)
        except Exception as exc:
            security_logger.warning("Generate QRIS awal tertunda untuk %s: %s", generated_no, exc)


class DashboardDataAPIView(generics.RetrieveUpdateAPIView):
    serializer_class = PendaftarSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_object(self):
        obj = Pendaftar.objects.select_related('jadwal', 'tagihan').filter(
            no_registrasi=self.request.user.username
        ).first()
        if not obj:
            raise Http404("Data pendaftar tidak ditemukan.")
        return obj

    def perform_update(self, serializer):
        instance = serializer.save()
        if instance.nama_lengkap and self.request.user.first_name != instance.nama_lengkap:
            self.request.user.first_name = instance.nama_lengkap[:150]
            self.request.user.save(update_fields=['first_name'])


class DokumenUploadAPIView(generics.UpdateAPIView):
    serializer_class = PendaftarSerializer
    permission_classes = [permissions.IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def get_object(self):
        return get_object_or_404(Pendaftar, no_registrasi=self.request.user.username)

    def perform_update(self, serializer):
        serializer.save(status_dokumen='MENUNGGU VERIFIKASI')


class JadwalSeleksiAPIView(generics.ListAPIView):
    serializer_class = JadwalSeleksiSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        pendaftar = Pendaftar.objects.filter(no_registrasi=user.username).first()
        if pendaftar:
            if pendaftar.jadwal:
                return JadwalSeleksi.objects.filter(id=pendaftar.jadwal.id)
            if pendaftar.unit:
                unit_code = pendaftar.unit.lower().strip()
                qs = JadwalSeleksi.objects.filter(unit__iexact=unit_code).order_by('tanggal', 'waktu_mulai')
                if qs.exists():
                    return qs
        return JadwalSeleksi.objects.none()


class AdminJadwalListCreateAPIView(generics.ListCreateAPIView):
    serializer_class = JadwalSeleksiSerializer
    permission_classes = [IsPPDBAdmin]

    def get_queryset(self):
        qs = JadwalSeleksi.objects.all().order_by('-tanggal', '-id')
        unit = self.request.query_params.get('unit', '').strip()
        search = self.request.query_params.get('search', '').strip()
        tanggal = self.request.query_params.get('tanggal', '').strip()

        if unit and unit.lower() != 'semua':
            qs = qs.filter(unit__iexact=unit)
        if search:
            qs = qs.filter(
                Q(gelombang__icontains=search) |
                Q(lokasi__icontains=search) |
                Q(deskripsi__icontains=search)
            )
        if tanggal:
            qs = qs.filter(tanggal=tanggal)
        return qs

    def perform_create(self, serializer):
        unit_val = str(self.request.data.get('unit', 'sd') or 'sd').strip().lower()
        serializer.save(unit=unit_val)


class AdminJadwalDetailAPIView(generics.RetrieveUpdateDestroyAPIView):
    queryset = JadwalSeleksi.objects.all()
    serializer_class = JadwalSeleksiSerializer
    permission_classes = [IsPPDBAdmin]


class AdminJadwalPesertaAPIView(generics.ListAPIView):
    serializer_class = AdminPendaftarSerializer
    permission_classes = [IsPPDBAdmin]

    def get_queryset(self):
        pk = self.kwargs.get('pk')
        jadwal = get_object_or_404(JadwalSeleksi, pk=pk)
        qs = Pendaftar.objects.select_related('tagihan').filter(jadwal=jadwal).order_by('-created_at')
        if not qs.exists():
            if jadwal.unit:
                qs = Pendaftar.objects.select_related('tagihan').filter(unit__iexact=jadwal.unit).order_by('-created_at')
            else:
                qs = Pendaftar.objects.select_related('tagihan').all().order_by('-created_at')
        return qs


class AdminAssignJadwalAPIView(APIView):
    permission_classes = [IsPPDBAdmin]

    def post(self, request, pk):
        jadwal = get_object_or_404(JadwalSeleksi, pk=pk)
        pendaftar_id = request.data.get('pendaftar_id')
        action = request.data.get('action', 'assign')
        pendaftar = get_object_or_404(Pendaftar, id=pendaftar_id)
        if action == 'assign':
            pendaftar.jadwal = jadwal
        else:
            pendaftar.jadwal = None
        pendaftar.save(update_fields=['jadwal'])
        return Response({"message": "Berhasil memperbarui jadwal peserta", "jadwal_id": jadwal.id})


class AdminKeputusanSeleksiAPIView(APIView):
    permission_classes = [IsPPDBAdmin]

    def post(self, request, pk):
        pendaftar = get_object_or_404(Pendaftar, pk=pk)
        keputusan = str(request.data.get('keputusan', '') or '').strip().upper()
        if keputusan not in ['LULUS', 'TIDAK LULUS', 'BELUM PENGUMUMAN']:
            return Response({"error": "Keputusan tidak valid."}, status=status.HTTP_400_BAD_REQUEST)
        pendaftar.status_seleksi = keputusan
        pendaftar.save(update_fields=['status_seleksi'])
        return Response({
            "message": f"Status seleksi {pendaftar.nama_lengkap} diubah menjadi {keputusan}",
            "id": pendaftar.id,
            "status_seleksi": pendaftar.status_seleksi
        })
