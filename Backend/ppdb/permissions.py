from rest_framework import permissions
from rest_framework.throttling import AnonRateThrottle


class IsPPDBAdmin(permissions.BasePermission):
    """
    Hanya mengizinkan Administrator / Panitia PPDB terautentikasi (is_staff atau is_superuser).
    Calon siswa yang login (is_staff=False) ditolak aksesnya (403 Forbidden).
    """
    message = "Akses ditolak. Endpoint ini khusus Administrator / Panitia PPDB."

    def has_permission(self, request, view):
        user = getattr(request, 'user', None)
        return bool(
            user
            and user.is_authenticated
            and (user.is_staff or user.is_superuser)
        )


class IsAdminOrReadOnly(permissions.BasePermission):
    """
    Membaca data (GET/HEAD/OPTIONS) diizinkan untuk publik (katalog unit & gelombang),
    tetapi operasi tulis (POST/PUT/PATCH/DELETE) wajib Administrator terautentikasi.
    """
    message = "Hanya Administrator PPDB yang diizinkan mengubah konfigurasi unit atau gelombang."

    def has_permission(self, request, view):
        if request.method in permissions.SAFE_METHODS:
            return True
        user = getattr(request, 'user', None)
        return bool(
            user
            and user.is_authenticated
            and (user.is_staff or user.is_superuser)
        )


class LoginRateThrottle(AnonRateThrottle):
    scope = 'login'


class DaftarRateThrottle(AnonRateThrottle):
    scope = 'daftar'


class StatusCheckRateThrottle(AnonRateThrottle):
    scope = 'status_check'


class PaymentRateThrottle(AnonRateThrottle):
    scope = 'payment'
