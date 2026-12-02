from django.urls import path
from ppdb.views import UnitPendidikanListAPIView
from .views import (
    TagihanDetailAPIView,
    CekPembayaranAPIView,
    RegeneratePaymentAPIView,
    ApplyVoucherAPIView,
    UploadBuktiPembayaranAPIView,
    BriQrisCallbackAPIView,
    BriBrivaCallbackAPIView,
    AdminPaymentLogsAPIView,
)

urlpatterns = [
    path('units/', UnitPendidikanListAPIView.as_view(), name='payment_unit_list'),
    path('tagihan/<str:no_registrasi>/', TagihanDetailAPIView.as_view(), name='tagihan_detail'),
    path('cek-pembayaran/<str:no_registrasi>/', CekPembayaranAPIView.as_view(), name='cek_pembayaran'),
    path('regenerate/<str:no_registrasi>/', RegeneratePaymentAPIView.as_view(), name='regenerate_payment'),
    path('apply-voucher/<str:no_registrasi>/', ApplyVoucherAPIView.as_view(), name='apply_voucher'),
    path('upload-bukti/<str:no_registrasi>/', UploadBuktiPembayaranAPIView.as_view(), name='upload_bukti'),

    # Webhook Callback Resmi BRI SNAP (Daftarkan URL HTTPS ini ke Developer Portal BRI)
    path('bri/callback/qris/', BriQrisCallbackAPIView.as_view(), name='bri_callback_qris'),
    path('bri/callback/briva/', BriBrivaCallbackAPIView.as_view(), name='bri_callback_briva'),

    # Admin Audit Log Transaksi
    path('admin/logs/', AdminPaymentLogsAPIView.as_view(), name='payment_admin_logs'),
]
