# PANDUAN PENERAPAN UPDATE, DEPLOYMENT VPS, & SCRIPT PUSH GITHUB (`Pendaftaran_MIS`)

Dokumen ini berisi panduan lengkap untuk menjalankan hasil **Security Hardening + Integrasi Penuh BRI API SNAP (QRIS & BRIVA)** pada lingkungan **Local**, **VPS Production**, pembersihan file legacy, serta script **Push ke GitHub**.

---

## 1. Pembersihan File Legacy Tidak Terpakai (Opsional / Disarankan)

File berikut merupakan komponen lama yang sudah tidak dipakai di routing `App.jsx` maupun `Home.jsx`:
- `Frontend/src/pages/landingpage/UnitPendidikan.jsx`
- `Frontend/src/pages/landingpage/AlurPendaftaran.jsx`
- `Frontend/src/pages/landingpage/TentangKami.jsx`
- `Frontend/src/pages/admin/AdminJadwalManager.jsx`

Jika ingin menghapusnya secara bersih dari disk (PowerShell di folder `Pendaftaran_MIS`):
```powershell
Remove-Item `
  "Frontend\src\pages\landingpage\UnitPendidikan.jsx",
  "Frontend\src\pages\landingpage\AlurPendaftaran.jsx",
  "Frontend\src\pages\landingpage\TentangKami.jsx",
  "Frontend\src\pages\admin\AdminJadwalManager.jsx" `
  -ErrorAction SilentlyContinue
```

---

## 2. Langkah Menjalankan & Verifikasi di Local (Windows)

### Step 1 — Siapkan File `.env` Lokal
1. Masuk ke folder `Backend/`, salin `.env.example` menjadi `.env`:
   ```powershell
   cd "c:\xampp\htdocs\mis_dev\Pendaftaran_MIS\Backend"
   Copy-Item .env.example .env
   ```
2. Buka `Backend\.env` dan pastikan nilai lokal Anda terisi (minimal `DEBUG=True`, `SECRET_KEY=...`, dan kredensial BRI Sandbox `BRI_CLIENT_ID`, `BRI_CLIENT_SECRET`, `BRI_MERCHANT_ID`, `BRI_TERMINAL_ID`, `BRI_PRIVATE_KEY_PATH=../private_key.pem`).
3. Masuk ke folder `Frontend/`, salin `.env.example` menjadi `.env`:
   ```powershell
   cd "c:\xampp\htdocs\mis_dev\Pendaftaran_MIS\Frontend"
   Copy-Item .env.example .env
   ```

### Step 2 — Migrasi Database & Cek Backend (Django)
Buka Command Prompt (`cmd`) atau PowerShell di folder `Backend/`:
> **Catatan Penting jika folder project baru di-copy/dipindahkan (misal ke `mis_dev`):** `venv` lama masih mengarah ke folder lama (`BACKUP PROJECT RISALAH MUTABAAH MIS`). Hapus dan buat ulang `venv` lalu install `requirements.txt`:
```powershell
cd "c:\xampp\htdocs\mis_dev\Pendaftaran_MIS\Backend"

# (Jika muncul ModuleNotFoundError atau habis pindah folder) Buat ulang venv:
Remove-Item -Recurse -Force venv -ErrorAction SilentlyContinue
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Buat & terapkan migrasi untuk model baru (VoucherDiskon, PaymentTransactionLog, & field baru TagihanPendaftaran/Pendaftar)
python manage.py makemigrations ppdb payment
python manage.py migrate

# Cek kesehatan konfigurasi & kode Django
python manage.py check

# Pastikan ada akun admin (is_staff=True / is_superuser=True) untuk login Admin Portal
# python manage.py createsuperuser

# Jalankan backend di port 8001 (sesuai VITE_API_BASE_URL)
python manage.py runserver 0.0.0.0:8001
```

### Step 3 — Build & Uji Frontend (React + Vite)
Buka PowerShell kedua di folder `Frontend/`:
```powershell
cd "c:\xampp\htdocs\mis_dev\Pendaftaran_MIS\Frontend"

# Tes build production untuk memastikan nol syntax/import error
npm run build

# Jalankan dev server lokal
npm run dev
```

### Step 4 — Uji Coba Keamanan & Alur Fungsional Lokal
1. **Cek Proteksi Admin API:** Akses `http://localhost:8001/api/admin/pendaftar/` di browser/Postman tanpa token → **HARUS ditolak (`401 Unauthorized`)**. Login dengan akun calon siswa biasa → **HARUS ditolak (`403 Forbidden`)**.
2. **Cek Proteksi Invoice Anti-IDOR:** Akses `http://localhost:8001/api/payment/tagihan/MIS-2026-XXXXXX/` tanpa `?token=` / JWT → **HARUS ditolak (`403 Forbidden`)**.
3. **Cek Alur Pendaftaran + Tagihan:** Isi form `/daftar/sd`, klik Daftar, lalu lanjut ke `/tagihan/MIS-2026-XXXXXX?token=...` → pastikan rincian tagihan, tombol QRIS/BRIVA, Cek Status, dan Upload Bukti berjalan normal tanpa mengubah status menjadi LUNAS palsu.
4. **Cek Voucher & Cek Status & Ganti Password:** Buat 1 `VoucherDiskon` lewat Django Admin (`/admin/`), tes gunakan voucher di halaman tagihan, tes Tab **Cek Status** di `/login?tab=status` (wajib No. Reg + Tanggal Lahir), dan tes **Pengaturan → Perbarui Kata Sandi** di dashboard siswa.

---

## 3. Langkah Deployment di VPS Production (CloudPanel + PM2 — Setup Asli Server)

> **Identitas Server & Path Asli Production `pendaftaran.mentariku.org`:**
> - **SSH User Aktif:** `mentariku-laporan` *(Catatan: meski di CloudPanel Settings tertera Site User `mentariku-pendaftaran`, di Vhost CloudPanel direktori aktif diarahkan ke milik `mentariku-laporan` — jangan menjalankan command di `/home/mentariku-pendaftaran/...` karena akan `Permission denied`.)*
> - **Root Project:** `/home/mentariku-laporan/htdocs/Pendaftaran_MIS`
> - **Frontend Build (Vhost `root`):** `/home/mentariku-laporan/htdocs/Pendaftaran_MIS/Frontend/dist`
> - **Backend Path:** `/home/mentariku-laporan/htdocs/Pendaftaran_MIS/Backend`
> - **Service Process Manager:** **PM2** dengan nama proses **`pendaftaran-backend`** (berjalan dengan Gunicorn pada **`http://127.0.0.1:8003`**).

### Step 1 — Pull Kode Terbaru & Cek `.env` Backend
Login SSH ke VPS sebagai **`mentariku-laporan`**, lalu jalankan:
```bash
cd /home/mentariku-laporan/htdocs/Pendaftaran_MIS
git pull origin main
```
Pastikan file `/home/mentariku-laporan/htdocs/Pendaftaran_MIS/Backend/.env` sudah terisi (terutama **`SECRET_KEY`** yang wajib ada saat `DEBUG=False`):
```bash
cd /home/mentariku-laporan/htdocs/Pendaftaran_MIS/Backend
# Jika belum ada .env, salin dari contoh:
# cp .env.example .env

# Generate SECRET_KEY baru bila belum punya:
./venv/bin/python -c "import secrets; print(secrets.token_urlsafe(50))"
```
Contoh isi `/home/mentariku-laporan/htdocs/Pendaftaran_MIS/Backend/.env` sesuai Vhost CloudPanel:
```ini
DJANGO_ENV=production
DEBUG=False
SECRET_KEY=<isi-string-acak-minimal-50-karakter>

ALLOWED_HOSTS=pendaftaran.mentariku.org,127.0.0.1,localhost
CORS_ORIGIN=https://pendaftaran.mentariku.org
CSRF_ORIGIN=https://pendaftaran.mentariku.org

# Database (PostgreSQL disarankan di production, atau sqlite3 jika masih memakai db.sqlite3)
# DB_ENGINE=postgresql
# DB_NAME=ppdb_mis_prod
# DB_USER=ppdb_user
# DB_PASSWORD=<password-kuat>
# DB_HOST=127.0.0.1
# DB_PORT=5432

# BRI SNAP (Set BRI_IS_PRODUCTION=True & BRI_WEBHOOK_VERIFY_SIGNATURE=True saat Go-Live BRI)
BRI_IS_PRODUCTION=False
BRI_CLIENT_ID=<client-id-bri>
BRI_CLIENT_SECRET=<client-secret-bri>
BRI_PARTNER_ID=<partner-id-bri>
BRI_CHANNEL_ID=95221
BRI_MERCHANT_ID=<merchant-id-qris>
BRI_TERMINAL_ID=<terminal-id-qris>
BRI_BRIVA_INSTITUTION_CODE=<kode-institusi-briva-jika-pakai>
BRI_BRIVA_NO=<prefix-briva-jika-pakai>
BRI_PRIVATE_KEY_PATH=../private_key.pem
BRI_BANK_PUBLIC_KEY_PATH=
BRI_WEBHOOK_VERIFY_SIGNATURE=False
BRI_WEBHOOK_VERIFY_TIMESTAMP=True
```
*(Tips keamanan RSA Key di VPS: atur izin file private key dengan `chmod 600` dan jangan pernah simpan di folder yang bisa diakses HTTP.)*

### Step 2 — Install Dependencies, Migrate, Collectstatic, & Restart PM2 Backend
> **Penting:** Di VPS selalu panggil `./venv/bin/python` secara eksplisit agar tidak memanggil Python global sistem, dan **cukup jalankan `migrate`** (tidak perlu `makemigrations` di VPS jika file migrasi sudah ikut di-pull dari GitHub).
```bash
cd /home/mentariku-laporan/htdocs/Pendaftaran_MIS/Backend
source venv/bin/activate

pip install -r requirements.txt
./venv/bin/python manage.py migrate
./venv/bin/python manage.py collectstatic --noinput
./venv/bin/python manage.py check --deploy

# Wajib pakai --update-env agar perubahan .env ikut terbaca Gunicorn
pm2 restart pendaftaran-backend --update-env
pm2 logs pendaftaran-backend --lines 30 --nostream
```
*(Catatan `check --deploy`: peringatan `mail.E001` berasal dari setting email default karena web ini tidak mengirim email via Django; `security.W008` aman karena HTTPS redirect sudah ditangani Nginx Vhost CloudPanel; `security.W021` bersifat opsional untuk HSTS preload list.)*

*(Jika belum memiliki akun staff/superuser untuk login Panel Admin `/admin-portal` dan `/admin/`, buat dengan:)*
```bash
./venv/bin/python manage.py createsuperuser
```

### Step 3 — Build Frontend Production (React + Vite)
Pastikan `/home/mentariku-laporan/htdocs/Pendaftaran_MIS/Frontend/.env` berisi:
```ini
VITE_API_BASE_URL=https://pendaftaran.mentariku.org/api
```
Lalu jalankan build agar folder `/home/mentariku-laporan/htdocs/Pendaftaran_MIS/Frontend/dist` ter-update:
```bash
cd /home/mentariku-laporan/htdocs/Pendaftaran_MIS/Frontend
npm install
npm run build
```

### Step 4 — Catatan Vhost CloudPanel (`pendaftaran.mentariku.org`) & Verifikasi
- Pastikan di tab **Vhost** CloudPanel, URL Django Admin ditangani dengan baik:
  - Akses Django Admin selalu menggunakan garis miring di akhir: `https://pendaftaran.mentariku.org/admin/` (karena rule proxy `location ~ ^/(api|admin)/` membutuhkan `/`, sedangkan `/admin` tanpa `/` akan jatuh ke SPA React dan tampil halaman putih).
  - Untuk otomatis redirect `/admin` → `/admin/`, tambahkan blok ini di atas `location ~ ^/(api|admin)/` pada Vhost CloudPanel:
    ```nginx
    location = /admin {
      return 301 /admin/;
    }
    ```
  - Opsional tambahan untuk hardening `/media/` di Vhost: tambahkan `add_header X-Content-Type-Options nosniff;` di blok `location /media/`.
- **Verifikasi Pasca Update:**
  1. Hard Refresh browser (`Ctrl + Shift + R`) di `https://pendaftaran.mentariku.org`.
  2. Buka `https://pendaftaran.mentariku.org/api/admin/pendaftar/` tanpa login → harus tertolak `401` (`"Data autentikasi tidak diberikan."`).
  3. Login Admin Panitia PPDB melalui `https://pendaftaran.mentariku.org/login` (otomatis masuk ke `/admin-portal`), dan akses Django Admin di `https://pendaftaran.mentariku.org/admin/`.

---

## 4. Script Push ke GitHub (PowerShell Lokal)

Jalankan script berikut dari folder `c:\xampp\htdocs\mis_dev\Pendaftaran_MIS` untuk memverifikasi tidak ada file sensitif (`.env`, `*.pem`, `db.sqlite3`) yang ikut ter-stage sebelum push ke GitHub:

```powershell
cd "c:\xampp\htdocs\mis_dev\Pendaftaran_MIS"

# 1. Pastikan status bersih dari file sensitif (.env, .pem, sqlite3)
git status

# 2. Pastikan file rahasia TIDAK ter-track oleh git
$sensitive = git ls-files | Select-String -Pattern "(\.env$|\.pem$|\.key$|db\.sqlite3)"
if ($sensitive) {
    Write-Host "BAHAYA! File sensitif terdeteksi ter-track Git:" -ForegroundColor Red
    $sensitive
    Write-Host "Hentikan push! Jalankan: git rm --cached <nama_file>" -ForegroundColor Yellow
    exit 1
}

# 3. Stage semua perubahan kode aman
git add .

# 4. Preview perubahan yang akan di-commit
git status --short

# 5. Commit & Push ke branch main
git commit -m "feat(security,payment): full security hardening, BRI SNAP QRIS/BRIVA, webhook, voucher & admin JWT auth"
git push origin main
```
