# Panduan Deploy & Migrasi Update Kepatuhan BRIAPI (`Pendaftaran_MIS`)

> **Cakupan Update (Session 47):** Hardening keamanan webhook BRI SNAP (`X-TIMESTAMP` & Production Signature Guard), penanganan `409 Conflict` BRIVA (`update-va`), **Konsol BRI API & Rekonsiliasi H+1** di Frontend Admin (`/admin-portal/bri`), **2FA TOTP Admin** (untuk `TPRA IS2`), **External Privacy Notice UU PDP** (untuk `TPPA No. 3`), perbaikan `paid_at` kwitansi, serta penyempurnaan `settings.py` & unit tests.

---

## 1. Daftar File yang Diubah & Ditambahkan (Beserta Lokasi Folder)

| No | Status | File & Lokasi Folder | Ringkasan Perubahan |
|----|--------|----------------------|---------------------|
| 1 | **Baru** | `Pendaftaran_MIS/Backend/ppdb/totp.py` | Modul 2FA TOTP (RFC 6238) berbasis Python stdlib untuk proteksi MFA Admin tanpa tambahan library/migrasi DB. |
| 2 | Diubah | `Pendaftaran_MIS/Backend/ppdb/serializers.py` | Integrasi verifikasi OTP TOTP pada `CustomTokenObtainPairSerializer` saat `ADMIN_TOTP_ENABLED=True` (khusus `is_staff`/`is_superuser`). |
| 3 | Diubah | `Pendaftaran_MIS/Backend/ppdb/views.py` | Penanganan `OtpRequiredException` (`401` + `requires_otp: True` tanpa mengeluarkan token JWT sebelum OTP valid) di `CustomTokenObtainPairView`. |
| 4 | Diubah | `Pendaftaran_MIS/Backend/ppdb/tests.py` | Penambahan unit test `test_admin_totp_mfa_login_enforcement`. |
| 5 | Diubah | `Pendaftaran_MIS/Backend/payment/bri_api.py` | Wajibkan `X-TIMESTAMP` saat `verify_ts=True`, paksa verifikasi signature aktif saat `BRI_IS_PRODUCTION=True`, dukung HMAC/RSA raw & minified JSON, fallback otomatis `4092701` → `update_briva()`, dan tambah `get_bri_runtime_status()`. |
| 6 | Diubah | `Pendaftaran_MIS/Backend/payment/views.py` | `RegeneratePaymentAPIView` memanggil `update_briva()` dulu untuk BRIVA existing, default `startDate` `AdminBrivaReportAPIView` ke `H-1`, dan tambah `AdminBriConfigStatusAPIView`. |
| 7 | Diubah | `Pendaftaran_MIS/Backend/payment/urls.py` | Penambahan route `GET /api/payment/admin/status/`. |
| 8 | Diubah | `Pendaftaran_MIS/Backend/payment/tests.py` | Penambahan 4 unit test baru (missing timestamp, signature wajib di production, fallback 409→update VA, regenerate existing BRIVA, dan RBAC `/admin/status/`). |
| 9 | Diubah | `Pendaftaran_MIS/Backend/core/settings.py` | Dukungan opsional `REDIS_URL`, konfigurasi `EMAIL_HOST`/`EMAIL_BACKEND` untuk `MAILERS` production, serta `SECURE_HSTS_PRELOAD`. |
| 10 | Diubah | `Pendaftaran_MIS/Backend/.env.example` | Penambahan template variabel `ADMIN_TOTP_ENABLED`, `ADMIN_TOTP_SECRET`, `REDIS_URL`, `EMAIL_*`, dan `SECURE_HSTS_PRELOAD`. |
| 11 | **Baru** | `Pendaftaran_MIS/Frontend/src/pages/admin/AdminBriMonitoring.jsx` | Halaman Admin **BRI API & Rekonsiliasi** (`/admin-portal/bri`): status konfigurasi SNAP, Audit Log `PaymentTransactionLog`, Get Report H+1 BRIVA, Manajemen BRIVA WS, dan Simulator Sandbox. |
| 12 | Diubah | `Pendaftaran_MIS/Frontend/src/App.jsx` | Daftarkan route `/admin-portal/bri` untuk `AdminBriMonitoring`. |
| 13 | Diubah | `Pendaftaran_MIS/Frontend/src/components/admin/AdminSidebar.jsx` | Tambah menu sidebar **BRI API & Rekonsiliasi**. |
| 14 | Diubah | `Pendaftaran_MIS/Frontend/src/pages/landingpage/LoginPeserta.jsx` | Dukung input 6-digit OTP Authenticator saat Admin login dengan 2FA aktif, serta selaraskan kop `YAYASAN MENTARI KARYA`. |
| 15 | Diubah | `Pendaftaran_MIS/Frontend/src/pages/landingpage/FormDaftarAwal.jsx` | Tambah **Pemberitahuan Privasi (UU PDP)** pada footer form (`TPPA No. 3`) dan selaraskan kop ke `YAYASAN MENTARI KARYA`. |
| 16 | Diubah | `Pendaftaran_MIS/Frontend/src/pages/dashboard/TagihanKeuangan.jsx` | Gunakan `tagihan.paid_at` pada tanggal pelunasan/kwitansi, tampilkan referensi BRI, dan selaraskan kop `YAYASAN MENTARI KARYA`. |
| 17 | Diubah | `Pendaftaran_MIS/Frontend/src/pages/landingpage/TagihanPembayaran.jsx` | Selaraskan kop panel kiri ke `YAYASAN MENTARI KARYA`. |
| 18 | Diubah | `Pendaftaran_MIS/session.md` | Mencatat log lengkap **Session 47**. |
| 19 | Diubah | `Pendaftaran_MIS/tutorial_deploy.md` | File panduan deploy & migrasi terbaru ini. |

> **Catatan Keamanan:** File sensitif (`Backend/.env`, `Frontend/.env`, `private_key.pem`, `public_key.pem`, `db.sqlite3`) **tidak** masuk Git dan diatur langsung pada masing-masing server. Tidak ada perubahan schema database pada update ini (tidak butuh `makemigrations`), tetapi tetap jalankan `migrate` sebagai prosedur standar.

---

## 2. Langkah Testing di Local Sebelum Push ke GitHub (Windows)

### Step 1 — Jalankan Unit Test Backend & System Check
```powershell
cd "c:\xampp\htdocs\mis_dev\Pendaftaran_MIS\Backend"
.\venv\Scripts\Activate.ps1

python manage.py check
python manage.py test payment ppdb -v 2
```
Pastikan seluruh **21 unit tests** (`16` lama + `5` baru) lulus **`OK`**.

### Step 2 — Uji Build Frontend Lokal
```powershell
cd "c:\xampp\htdocs\mis_dev\Pendaftaran_MIS\Frontend"
npm run build
```
Pastikan build Vite selesai tanpa error import/sintaks.

### Step 3 — Uji Manual UI Baru di Local (Opsional tapi Disarankan)
1. Jalankan backend (`python manage.py runserver 0.0.0.0:8001`) dan frontend (`npm run dev`).
2. Login sebagai Admin → buka menu sidebar **BRI API & Rekonsiliasi** (`/admin-portal/bri`):
   - Pastikan kartu **Environment Aktif**, **Kunci & Kredensial**, **Keamanan Webhook Inbound**, dan **Proteksi Admin (2FA)** tampil normal.
   - Uji tab **Audit Log Transaksi** dan tab **Simulator Push Notif (Sandbox)** (tampil bila `DEBUG=True` & `BRI_IS_PRODUCTION=False`).
3. Buka `/daftar/sd` → periksa bagian bawah formulir apakah blok **Pemberitahuan Privasi & Pelindungan Data Pribadi (UU PDP)** bisa dibuka/tutup dengan benar.

---

## 3. Script Push ke GitHub (Dari Local PowerShell)

Jalankan script berikut dari root `c:\xampp\htdocs\mis_dev\Pendaftaran_MIS`:

```powershell
cd "c:\xampp\htdocs\mis_dev\Pendaftaran_MIS"

# 1. Cek perubahan lokal
git status

# 2. Pastikan tidak ada file rahasia yang ter-track Git
$sensitive = git ls-files | Select-String -Pattern "(\.env$|\.pem$|\.key$|db\.sqlite3)"
if ($sensitive) {
    Write-Host "BAHAYA! File sensitif terdeteksi ter-track Git:" -ForegroundColor Red
    $sensitive
    exit 1
}

# 3. Stage seluruh file aman yang diubah & ditambahkan pada Session 47
git add Backend/ppdb/totp.py `
        Backend/ppdb/serializers.py `
        Backend/ppdb/views.py `
        Backend/ppdb/tests.py `
        Backend/payment/bri_api.py `
        Backend/payment/views.py `
        Backend/payment/urls.py `
        Backend/payment/tests.py `
        Backend/core/settings.py `
        Backend/.env.example `
        Frontend/src/pages/admin/AdminBriMonitoring.jsx `
        Frontend/src/App.jsx `
        Frontend/src/components/admin/AdminSidebar.jsx `
        Frontend/src/pages/landingpage/LoginPeserta.jsx `
        Frontend/src/pages/landingpage/FormDaftarAwal.jsx `
        Frontend/src/pages/dashboard/TagihanKeuangan.jsx `
        Frontend/src/pages/landingpage/TagihanPembayaran.jsx `
        session.md `
        tutorial_deploy.md

# 4. Verifikasi daftar staged files
git status --short

# 5. Commit & Push ke branch main
git commit -m "feat(compliance): BRI webhook hardening, BRIVA 409 fallback, admin reconciliation UI, 2FA TOTP, & UU PDP notice"
git push origin main
```

---

## 4. Tutorial Menerapkan Update di VPS Production (`pendaftaran.mentariku.org`)

> **Identitas VPS:** User SSH `mentariku-laporan` | Path `/home/mentariku-laporan/htdocs/Pendaftaran_MIS` | PM2 `pendaftaran-backend` (`127.0.0.1:8003`).

### Step 1 — Pull Kode Terbaru dari GitHub
```bash
ssh mentariku-laporan@<IP_VPS_ANDA>
cd /home/mentariku-laporan/htdocs/Pendaftaran_MIS
git pull origin main
```

### Step 2 — Build Ulang Frontend Production
```bash
cd /home/mentariku-laporan/htdocs/Pendaftaran_MIS/Frontend
npm run build
```

### Step 3 — (Opsional) Aktifkan 2FA TOTP Admin di `.env` Backend (Untuk Memenuhi `TPRA IS2`)
Jika Anda ingin mengaktifkan **2FA OTP Google Authenticator** untuk login Admin `/admin-portal`:
1. Generate 1 secret Base32 & link `otpauth://` dari shell Backend VPS:
   ```bash
   cd /home/mentariku-laporan/htdocs/Pendaftaran_MIS/Backend
   ./venv/bin/python manage.py shell -c "from ppdb.totp import generate_totp_secret, get_totp_provisioning_uri; s=generate_totp_secret(); print('SECRET:', s); print('URI:', get_totp_provisioning_uri(s))"
   ```
2. Simpan secret ke aplikasi **Google Authenticator / Authy** di HP Admin (gunakan URI atau masukkan secret manual).
3. Tambahkan di `/home/mentariku-laporan/htdocs/Pendaftaran_MIS/Backend/.env`:
   ```ini
   ADMIN_TOTP_ENABLED=True
   ADMIN_TOTP_SECRET=<TEMPEL_SECRET_BASE32_TADI>
   ```
   *(Biarkan `ADMIN_TOTP_ENABLED=False` terlebih dahulu jika belum ingin mengaktifkan OTP sekarang; tanpa variabel ini Admin login tetap berjalan seperti biasa.)*

### Step 4 — Verifikasi Backend, Unit Test, & Restart PM2
```bash
cd /home/mentariku-laporan/htdocs/Pendaftaran_MIS/Backend

./venv/bin/python manage.py check --deploy
./venv/bin/python manage.py test payment ppdb
./venv/bin/python manage.py migrate
./venv/bin/python manage.py collectstatic --noinput

# Wajib pakai --update-env agar variabel .env terbaru terbaca Gunicorn
pm2 restart pendaftaran-backend --update-env
pm2 logs pendaftaran-backend --lines 30 --nostream
```

### Step 5 — Checklist Penyesuaian `.env` Saat Tahap Sandbox vs Go-Live Production

1. **Saat Masih Menguji Sandbox BRI di VPS (menunggu atribut resmi BRI):**
   - `BRI_IS_PRODUCTION=False`
   - `BRI_WEBHOOK_VERIFY_TIMESTAMP=True`
   - `BRI_WEBHOOK_VERIFY_SIGNATURE=False` *(aktifkan `True` begitu mendapat Public Key / format HMAC resmi dari BRI saat UAT)*
   - Ganti `BRI_PARTNER_ID`, `BRI_MERCHANT_ID`, `BRI_TERMINAL_ID`, `BRI_BRIVA_INSTITUTION_CODE`, dan `BRI_BRIVA_NO` begitu dibalas oleh tim Integrator BRIAPI.
2. **Saat Resmi Go-Live Production BRI (`BRI_IS_PRODUCTION=True`):**
   - Pastikan **`BRI_WEBHOOK_VERIFY_SIGNATURE=True`** (kode saat ini **otomatis menolak** callback masuk bila `BRI_IS_PRODUCTION=True` namun `BRI_WEBHOOK_VERIFY_SIGNATURE=False`).
   - Pastikan **`BRI_WEBHOOK_VERIFY_TIMESTAMP=True`**.
   - Isi `BRI_BANK_PUBLIC_KEY_PATH=../bri_public_key.pem` (jika BRI mengirim Public Key RSA untuk webhook), dan isi kredensial Production dari BRIAPI.
   - *(Opsional untuk menghilangkan warning `mail.E001` pada `check --deploy`):* Isi `EMAIL_HOST`, `EMAIL_HOST_USER`, dan `EMAIL_HOST_PASSWORD` di `.env`.

### Step 6 — Uji Verifikasi Cepat Pasca-Deploy di VPS
1. Cek webhook menolak request tanpa header timestamp:
   ```bash
   curl -i -X POST https://pendaftaran.mentariku.org/api/payment/bri/callback/briva/ \
     -H "Content-Type: application/json" -d '{}'
   ```
   Pastikan membalas **`HTTP 401`** dengan JSON `{"responseCode":"4013401",...}` (bukan `200` dan bukan `502`).
2. Buka `https://pendaftaran.mentariku.org/login` → login Admin → buka menu **BRI API & Rekonsiliasi** (`/admin-portal/bri`) untuk memastikan panel Audit Log, Rekon H+1, dan Manajemen BRIVA termuat normal.
