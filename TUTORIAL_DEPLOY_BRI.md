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

## 3. Langkah Deployment di VPS Production (Ubuntu / Linux)

### Step 1 — Siapkan `.env` & RSA Keys di Server Production (WAJIB!)
1. Pastikan file `private_key.pem` (untuk sign ke BRI) dan `bri_bank_public_key.pem` (dari BRI, untuk verifikasi webhook callback) diletakkan di lokasi aman luar webroot (misal `/etc/ssl/ppdb-bri/`), dengan permission ketat:
   ```bash
   sudo chown www-data:www-data /etc/ssl/ppdb-bri/*.pem
   sudo chmod 600 /etc/ssl/ppdb-bri/private_key.pem
   sudo chmod 644 /etc/ssl/ppdb-bri/bri_bank_public_key.pem
   ```
2. Pastikan isi `/path/to/Pendaftaran_MIS/Backend/.env` di VPS sudah diset untuk **Production**:
   ```ini
   DJANGO_ENV=production
   DEBUG=False
   SECRET_KEY=<isi-64-karakter-acak-sangat-kuat>
   ALLOWED_HOSTS=ppdb.mentariku.org,api-ppdb.mentariku.org
   CORS_ORIGIN=https://ppdb.mentariku.org
   CSRF_ORIGIN=https://ppdb.mentariku.org

   # Disarankan PostgreSQL di production
   DB_ENGINE=postgresql
   DB_NAME=ppdb_mis_prod
   DB_USER=ppdb_user
   DB_PASSWORD=<password-kuat>
   DB_HOST=127.0.0.1
   DB_PORT=5432

   # BRI SNAP Production (atau Sandbox saat UAT)
   BRI_IS_PRODUCTION=True
   BRI_CLIENT_ID=<client-id-production>
   BRI_CLIENT_SECRET=<client-secret-production>
   BRI_PARTNER_ID=<partner-id-production>
   BRI_CHANNEL_ID=95221
   BRI_MERCHANT_ID=<merchant-id-resmi>
   BRI_TERMINAL_ID=<terminal-id-resmi>
   BRI_BRIVA_INSTITUTION_CODE=<kode-institusi-briva>
   BRI_BRIVA_NO=<prefix-briva>
   BRI_PRIVATE_KEY_PATH=/etc/ssl/ppdb-bri/private_key.pem
   BRI_BANK_PUBLIC_KEY_PATH=/etc/ssl/ppdb-bri/bri_bank_public_key.pem
   BRI_WEBHOOK_VERIFY_SIGNATURE=True
   BRI_WEBHOOK_VERIFY_TIMESTAMP=True
   ```

### Step 2 — Pull Kode, Migrasi DB, Audit Check, & Restart Gunicorn
```bash
cd /path/to/Pendaftaran_MIS
git pull origin main

cd /path/to/Pendaftaran_MIS/Backend
source venv/bin/activate

pip install -r requirements.txt
python manage.py makemigrations ppdb payment
python manage.py migrate
python manage.py collectstatic --noinput
python manage.py check --deploy

sudo systemctl restart gunicorn
sudo systemctl status gunicorn --no-pager
```

### Step 3 — Build Frontend Production & Reload Nginx
Pastikan `Frontend/.env` berisi domain API HTTPS production (`VITE_API_BASE_URL=https://api-ppdb.mentariku.org/api`):
```bash
cd /path/to/Pendaftaran_MIS/Frontend
npm install
npm run build

sudo nginx -t && sudo systemctl reload nginx
```
> **Penting untuk Nginx Production:** Pastikan blok Nginx yang melayani `/media/` menambahkan header `X-Content-Type-Options: nosniff;` dan tidak mengeksekusi script di folder `media/`.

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
