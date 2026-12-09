# Panduan Implementasi Update, Testing, & Deployment (`Pendaftaran_MIS`)

Dokumen ini mencatat seluruh perubahan terbaru (Session 46 — Penyelarasan penuh **BRIAPI SNAP BI**: **BRIVA WS v1.0**, **QRIS MPM Dinamis v1.1**, **Push Notification Intrabank**, dan **Simulator Sandbox**), daftar file yang berubah beserta lokasinya, serta langkah penerapan di **Local** dan **VPS Production** melalui alur `git push` → `git pull`.

---

## 1. Daftar File yang Diubah & Ditambahkan

| No | Status | File & Lokasi Folder | Ringkasan Perubahan |
|----|--------|----------------------|---------------------|
| 1 | Diubah | `Pendaftaran_MIS/Backend/payment/bri_api.py` | Penyelarasan penuh endpoint & payload: `_send_snap_request` (`POST/PUT/DELETE`), QRIS Inquiry `v1.1` (`/snap/v1.1/qr/qr-mpm-query` + `additionalInfo.terminalId`), BRIVA Inquiry Status (`/snap/v1.0/transfer-va/status` + `additionalInfo.paidStatus`), penambahan `update_briva`, `update_briva_status`, `inquiry_briva_detail`, `delete_briva`, `get_briva_report`, fallback simulasi khusus `DEBUG` + Sandbox, dan verifikasi signature HMAC/RSA/idApp/passApp. |
| 2 | Diubah | `Pendaftaran_MIS/Backend/payment/views.py` | Perbaikan `BriBrivaCallbackAPIView` (baca `additionalInfo.paymentAmount`, response code `2003400` / `4013401` / `4003413` / `4043412`), sinkronisasi `update_briva` di `ApplyVoucherAPIView`, serta penambahan endpoint Admin `AdminBrivaManageAPIView`, `AdminBrivaReportAPIView`, dan `AdminSandboxSimulateCallbackAPIView`. |
| 3 | Diubah | `Pendaftaran_MIS/Backend/payment/urls.py` | Penambahan alias URL callback `/api/payment/snap/v1.0/transfer-va/notify-payment-intrabank/` & `/api/payment/snap/v1.0/qr/qr-mpm-notify/`, serta rute admin `admin/briva/manage/`, `admin/briva/report/`, dan `admin/sandbox/simulate-callback/`. |
| 4 | Diubah | `Pendaftaran_MIS/Backend/payment/tests.py` | Penambahan unit test untuk QRIS v1.1, BRIVA WS (`status`, `create`, `update`, `delete`, `report`), Push Notification payload resmi (`2003400`), validasi signature HMAC-SHA512 webhook, simulator callback Sandbox, dan guard mode Production. |
| 5 | Diubah | `Pendaftaran_MIS/Backend/.env.example` | Penambahan variabel dokumentasi `BRI_CALLBACK_ID_APP`, `BRI_CALLBACK_PASS_APP`, `BRI_QRIS_SEND_VALIDITY_PERIOD`, dan `BRI_SANDBOX_FALLBACK_GENERATE`. |
| 6 | Diubah | `Pendaftaran_MIS/Frontend/src/pages/landingpage/TagihanPembayaran.jsx` | Penambahan tombol **Buat Ulang Nomor BRIVA** pada tab BRIVA di halaman tagihan. |
| 7 | Diubah | `Pendaftaran_MIS/Frontend/src/pages/dashboard/TagihanKeuangan.jsx` | Menampilkan label metode pembayaran sesuai `metode_pembayaran` (`QRIS Dinamis` vs `Virtual Account BRIVA`). |
| 8 | Diubah | `Pendaftaran_MIS/session.md` | Mencatat log perubahan teknis lengkap pada **Session 46**. |
| 9 | Ditambahkan | `Pendaftaran_MIS/tutorial_deploy.md` | File panduan ini (daftar file berubah, setup `.env`, pengujian Sandbox, migrasi Local → GitHub → VPS Production). |

> **Catatan:** File sensitif (`Backend/.env`, `Backend/private_key.pem`, `Backend/public_key.pem`, `Backend/db.sqlite3`) **tidak** ikut di-commit ke Git dan harus disesuaikan langsung di masing-masing environment (Local & VPS).

---

## 2. Konfigurasi `.env` Backend (Sandbox Testing vs Production)

Buka `Pendaftaran_MIS/Backend/.env` dan pastikan nilai berikut sesuai:

### A. Konfigurasi Environment Sandbox (Lokal / Staging Testing BRI)
```ini
DJANGO_ENV=development
DEBUG=True
SECRET_KEY=<secret-key-lokal>

BRI_IS_PRODUCTION=False
BRI_CLIENT_ID=2EAYwMs99t3YSmsak45GINC1s7aSDjmJ
BRI_CLIENT_SECRET=DXRUivA3LhGvXeGp
# Di Sandbox BRI SNAP BI, X-PARTNER-ID umumnya sama dengan Client ID / Partner ID di Pengaturan Kunci SNAP
BRI_PARTNER_ID=2EAYwMs99t3YSmsak45GINC1s7aSDjmJ
BRI_CHANNEL_ID=95221

# Isi sesuai atribut Sandbox dari BRI Dev Portal / file Excel atribut BRIVA Sandbox
BRI_MERCHANT_ID=00007100010926
BRI_TERMINAL_ID=213141251124
BRI_BRIVA_INSTITUTION_CODE=77777
BRI_BRIVA_NO=77777

BRI_PRIVATE_KEY_PATH=private_key.pem
BRI_PUBLIC_KEY_PATH=public_key.pem
BRI_BANK_PUBLIC_KEY_PATH=

BRI_WEBHOOK_VERIFY_SIGNATURE=False
BRI_WEBHOOK_VERIFY_TIMESTAMP=True
BRI_QRIS_SEND_VALIDITY_PERIOD=False

# Set True sementara di Lokal jika ingin simulasi QRIS/BRIVA UI saat firewall/atribut BRI Sandbox belum aktif.
# Set False saat menguji respon real dari server https://sandbox.partner.api.bri.co.id
BRI_SANDBOX_FALLBACK_GENERATE=True
```

> **Penting:** Jika `Backend/private_key.pem` berada di dalam folder `Backend/`, isi `BRI_PRIVATE_KEY_PATH=private_key.pem`. Jika berada di root `Pendaftaran_MIS/`, isi `BRI_PRIVATE_KEY_PATH=../private_key.pem`.

### B. Penyesuaian Saat Go-Live Production (`BRI_IS_PRODUCTION=True`)
Saat BRI sudah menerbitkan kredensial Production:
```ini
DJANGO_ENV=production
DEBUG=False
BRI_IS_PRODUCTION=True
BRI_WEBHOOK_VERIFY_SIGNATURE=True
BRI_WEBHOOK_VERIFY_TIMESTAMP=True
BRI_SANDBOX_FALLBACK_GENERATE=False
BRI_BANK_PUBLIC_KEY_PATH=<path-public-key-bri-jika-pakai-rsa>
```

---

## 3. Langkah Testing & Verifikasi di Local (Windows PowerShell)

Jalankan perintah berikut secara berurutan di komputer lokal sebelum push ke GitHub:

### Step 1 — Jalankan Unit Test Backend & System Check
```powershell
cd "c:\xampp\htdocs\mis_dev\Pendaftaran_MIS\Backend"
.\venv\Scripts\Activate.ps1

# Cek konfigurasi & sintaks Django
python manage.py check

# Jalankan seluruh unit test payment & ppdb (termasuk simulasi BRIVA WS, QRIS v1.1, & Push Notification)
python manage.py test payment ppdb -v 2
```
Pastikan seluruh test case berstatus `OK` tanpa error.

### Step 2 — Uji Server Lokal & Simulasi End-to-End 3 Fitur BRI
1. Jalankan backend & frontend di 2 terminal terpisah:
   ```powershell
   # Terminal 1 (Backend)
   cd "c:\xampp\htdocs\mis_dev\Pendaftaran_MIS\Backend"
   .\venv\Scripts\Activate.ps1
   python manage.py runserver 0.0.0.0:8001

   # Terminal 2 (Frontend)
   cd "c:\xampp\htdocs\mis_dev\Pendaftaran_MIS\Frontend"
   npm run build
   npm run dev
   ```
2. **Simulasi Alur Pembayaran di Browser:**
   * Buka form pendaftaran `/daftar/sd` → daftar calon siswa → otomatis masuk ke `/tagihan/<NO_REG>?token=...`.
   * Uji tab **QRIS Dinamis** dan tab **Virtual Account (BRIVA)** → cek log request/response di Django Admin (`/admin/payment/paymenttransactionlog/`) atau endpoint `GET /api/payment/admin/logs/`.
3. **Simulasi Push Notification BRI di Sandbox Lokal:**
   * Karena `localhost` tidak bisa diakses langsung oleh server BRI, gunakan endpoint simulator admin (menggunakan JWT token Admin):
   ```powershell
   # Contoh simulasi Push Notification BRIVA / QRIS memakai JWT Admin
   $headers = @{
     "Authorization" = "Bearer <JWT_ACCESS_TOKEN_ADMIN>"
     "Content-Type"  = "application/json"
   }
   $body = '{"no_registrasi": "MIS-2026-XXXXXX", "metode": "BRIVA"}'
   Invoke-RestMethod -Uri "http://localhost:8001/api/payment/admin/sandbox/simulate-callback/" -Method POST -Headers $headers -Body $body
   ```
   * Refresh halaman tagihan (atau tunggu polling otomatis 5 detik) → status harus berubah menjadi **`LUNAS`** (`PAID`).

---

## 4. Script Push ke GitHub (Dari Local Windows)

Jalankan script berikut dari root `c:\xampp\htdocs\mis_dev\Pendaftaran_MIS` untuk memastikan file rahasia tidak ikut ter-push:

```powershell
cd "c:\xampp\htdocs\mis_dev\Pendaftaran_MIS"

# 1. Cek status perubahan
git status

# 2. Pastikan tidak ada file sensitif (.env, .pem, .key, db.sqlite3) yang ter-track Git
$sensitive = git ls-files | Select-String -Pattern "(\.env$|\.pem$|\.key$|db\.sqlite3)"
if ($sensitive) {
    Write-Host "BAHAYA! File sensitif terdeteksi ter-track Git:" -ForegroundColor Red
    $sensitive
    Write-Host "Hentikan push! Jalankan: git rm --cached <nama_file>" -ForegroundColor Yellow
    exit 1
}

# 3. Stage seluruh perubahan aman
git add Backend/payment/bri_api.py `
        Backend/payment/views.py `
        Backend/payment/urls.py `
        Backend/payment/tests.py `
        Backend/.env.example `
        Frontend/src/pages/landingpage/TagihanPembayaran.jsx `
        Frontend/src/pages/dashboard/TagihanKeuangan.jsx `
        session.md `
        tutorial_deploy.md

# 4. Preview file yang akan di-commit
git status --short

# 5. Commit & Push ke GitHub
git commit -m "feat(payment): align BRI SNAP BRIVA WS, QRIS v1.1, Push Notification, & Sandbox simulator"
git push origin main
```

---

## 5. Tutorial Menerapkan Update di VPS Production (`pendaftaran.mentariku.org`)

> **Identitas Server VPS (CloudPanel + PM2):**
> - **SSH User Aktif:** `mentariku-laporan` *(Jangan gunakan user/folder `/home/mentariku-pendaftaran/`)*
> - **Root Project:** `/home/mentariku-laporan/htdocs/Pendaftaran_MIS`
> - **Backend Path:** `/home/mentariku-laporan/htdocs/Pendaftaran_MIS/Backend`
> - **Frontend Build Path:** `/home/mentariku-laporan/htdocs/Pendaftaran_MIS/Frontend/dist`
> - **PM2 Process Name:** `pendaftaran-backend` (Gunicorn di `127.0.0.1:8003`)

### Step 1 — SSH ke VPS & Pull Kode Terbaru dari GitHub
```bash
ssh mentariku-laporan@<IP_VPS_ANDA>
cd /home/mentariku-laporan/htdocs/Pendaftaran_MIS
git pull origin main
```

### Step 2 — Perbarui `.env` Backend di VPS
Buka `/home/mentariku-laporan/htdocs/Pendaftaran_MIS/Backend/.env`:
```bash
nano /home/mentariku-laporan/htdocs/Pendaftaran_MIS/Backend/.env
```
Pastikan variabel BRI disesuaikan dengan fase saat ini:
* **Saat uji Sandbox BRI di VPS (Staging / Uji Fungsional dengan Integrator BRI):**
  * `DEBUG=False`, `DJANGO_ENV=production`
  * `ALLOWED_HOSTS=pendaftaran.mentariku.org,127.0.0.1,localhost`
  * `CORS_ORIGIN=https://pendaftaran.mentariku.org`
  * `CSRF_ORIGIN=https://pendaftaran.mentariku.org`
  * `BRI_IS_PRODUCTION=False`
  * `BRI_SANDBOX_FALLBACK_GENERATE=False` *(wajib `False` di VPS agar testing langsung memanggil server BRI Sandbox!)*
  * `BRI_PARTNER_ID=2EAYwMs99t3YSmsak45GINC1s7aSDjmJ` *(atau Partner ID resmi dari BRI)*
  * Pastikan `BRI_PRIVATE_KEY_PATH` valid dan permission file `chmod 600`.
* **Saat Go-Live Production:**
  * Ubah `BRI_IS_PRODUCTION=True`, `BRI_WEBHOOK_VERIFY_SIGNATURE=True`, `BRI_WEBHOOK_VERIFY_TIMESTAMP=True`, dan isi kredensial Production dari BRI.

### Step 3 — Cek Kode, Jalankan Unit Test, Collectstatic, & Restart PM2
```bash
cd /home/mentariku-laporan/htdocs/Pendaftaran_MIS/Backend

./venv/bin/python manage.py check --deploy
./venv/bin/python manage.py test payment ppdb
./venv/bin/python manage.py migrate
./venv/bin/python manage.py collectstatic --noinput

# Wajib pakai --update-env agar perubahan .env terbaca Gunicorn
pm2 restart pendaftaran-backend --update-env
pm2 logs pendaftaran-backend --lines 40 --nostream
```

### Step 4 — Build Ulang Frontend Production
```bash
cd /home/mentariku-laporan/htdocs/Pendaftaran_MIS/Frontend
npm run build
```

### Step 5 — Verifikasi Firewall IP Whitelist BRI & Endpoint Webhook HTTPS
1. **Daftarkan URL Webhook HTTPS ini ke BRI (Formulir IP Whitelist / Integrator BRI):**
   * **QRIS Notification:** `https://pendaftaran.mentariku.org/api/payment/bri/callback/qris/`
   * **BRIVA Push Notification:** `https://pendaftaran.mentariku.org/api/payment/bri/callback/briva/`
     *(Tersedia juga alias SNAP: `https://pendaftaran.mentariku.org/api/payment/snap/v1.0/transfer-va/notify-payment-intrabank/`)*
2. **Pastikan 11 IP Publik BRI diizinkan masuk oleh Firewall VPS / Cloudflare (port 443):**
   `103.63.98.69`, `103.63.98.22`, `103.63.96.6`, `103.68.96.22`, `103.63.96.227`, `103.63.96.2`, `103.63.96.22`, `103.63.96.3`, `103.68.98.69`, `103.68.98.22`, `103.63.97.22`.
3. **Verifikasi Akhir:**
   * Hard refresh browser (`Ctrl + Shift + R`) di `https://pendaftaran.mentariku.org`.
   * Cek endpoint callback dari luar membalas JSON (`401`/`404` terstruktur, bukan `502 Bad Gateway` atau `404 HTML Nginx`):
     ```bash
     curl -i -X POST https://pendaftaran.mentariku.org/api/payment/bri/callback/briva/ \
       -H "Content-Type: application/json" -d '{}'
     ```
