# Panduan Belajar, Arsitektur, Keamanan & Persiapan Presentasi BRI API (`Pendaftaran_MIS`)

Dokumen ini disusun khusus sebagai pegangan lengkap Anda untuk memahami project **`Pendaftaran_MIS`** (*Portal PPDB PKBM Mentari Kayaarta / Mentari Islamic School*), menjelaskan arsitektur keamanan kepada pihak eksternal, serta menghadapi sesi presentasi / teknis / UAT bersama tim **BRI Open API (SNAP BI)**.

---

## 1. Ringkasan Teknologi & Bahasa Pemrograman yang Digunakan

Jika pihak BRI atau stakeholder bertanya *"Aplikasi ini dibangun pakai teknologi apa?"*, berikut ringkasan resminya:

| Lapisan | Teknologi / Bahasa | Versi / Library Utama (`requirements.txt` & `package.json`) | Peran di Sistem |
| :--- | :--- | :--- | :--- |
| **Backend** | **Python + Django** | `Django >=5.1,<6.2`, `djangorestframework >=3.15.0` | Mengelola logika bisnis PPDB, database, otentikasi, validasi harga/voucher, pembuatan signature SNAP, & penerima Webhook BRI. |
| **Autentikasi API** | **JWT (JSON Web Token)** | `djangorestframework-simplejwt >=5.3.0` | Token login aman untuk Admin Panitia PPDB & Portal Calon Siswa (`Access Token` 2 jam, `Refresh Token` 1 hari dengan rotasi). |
| **Kriptografi BRI** | **Python Cryptography** | `cryptography >=43.0.0`, `hmac`, `hashlib` (bawaan Python) | Membuat & memverifikasi tanda tangan digital **RSA-SHA256** (2048-bit PKCS8) dan **HMAC-SHA512** sesuai standar **SNAP BI**. |
| **HTTP Client ke BRI** | **Python Requests** | `requests >=2.32.0` | Mengirim request HTTPS server-to-server dari VPS ke API BRI (`sandbox.partner.api.bri.co.id` / `partner.api.bri.co.id`). |
| **Keamanan Origin & Env** | **CORS & Dotenv** | `django-cors-headers >=4.4.0`, `python-dotenv >=1.0.0` | Membatasi domain asal request browser dan memisahkan rahasia konfigurasi ke file `.env`. |
| **Frontend** | **JavaScript (React SPA)** | `React 19.2`, `Vite 8.3`, `Tailwind CSS 4.3`, `React Router 7`, `Axios 1.20`, `TanStack React Query 5`, `qrcode.react 4.2` | Antarmuka Pendaftar, Halaman Invoice + Generator SVG QRIS / Virtual Account BRIVA, Portal Siswa, & Portal Admin. |
| **Web Server & Process** | **Nginx (CloudPanel) + Gunicorn + PM2** | Reverse Proxy HTTPS (`pendaftaran.mentariku.org`) | Nginx melayani static build `Frontend/dist` & meneruskan `/api/` serta `/admin/` ke backend Gunicorn (`127.0.0.1:8003`). |
| **Database** | **SQLite3** (aktif saat ini) / **PostgreSQL / MySQL** (siap via `.env`) | Mendukung `DB_ENGINE=postgresql` di `settings.py` | Menyimpan data pendaftar, gelombang, tagihan, voucher, & audit log transaksi BRI (`Backend/db.sqlite3`). |

---

## 1B. Kondisi Real Server Production & Status Integrasi BRI Saat Ini

Bagian ini mencatat kondisi **nyata saat ini (Update 3 Des 2026)** di server production dan lokal Anda agar selalu sinkron saat presentasi/Zoom maupun saat menerima kredensial Go-Live dari pihak BRI:

* **URL Production Aktif:** `https://pendaftaran.mentariku.org` (IP Public VPS: `31.97.111.124`)
* **User SSH & Direktori Aktif VPS:** user `mentariku-laporan`, path `/home/mentariku-laporan/htdocs/Pendaftaran_MIS` (proses PM2: `pendaftaran-backend` di `127.0.0.1:8003`, Nginx melayani `Frontend/dist`)
* **File Konfigurasi Real:** **`Backend/.env`** (terlindung `.gitignore`, tidak pernah di-push ke GitHub; `Backend/.env.example` hanya template)
* **Pasangan Kunci RSA 2048-bit (`generate_rsa.py`):**
  * Sudah dibuat ulang langsung di VPS pada `/home/mentariku-laporan/htdocs/Pendaftaran_MIS/private_key.pem` (`chmod 600`) & `public_key.pem` (`../private_key.pem` di `.env` VPS).
  * `public_key.pem` dari VPS tersebut **sudah di-upload dan aktif (`Snap Key already updated`) di Portal BRIAPI** (`Pengaturan Kunci SNAP` untuk App Sandbox `Pendaftaran Mentari`).
  * *Catatan Lokal vs VPS:* Karena Portal Sandbox BRI menyimpan 1 Public Key per App, saat ini keypair aktif adalah milik **VPS Production**. Jika suatu saat ingin tes `TOKEN_B2B` dari laptop Lokal lagi, salin `private_key.pem` & `public_key.pem` dari VPS ke Lokal.
* **Status Pengujian Backend & Web Production:**
  * `./venv/bin/python manage.py test ppdb payment` di VPS: **9/9 unit tests LULUS (`OK`)**.
  * Keamanan API live terverifikasi: `/api/admin/pendaftar/` tanpa login ditolak (`401`), callback via GET ditolak (`405`), dan `CORS_ALLOW_HEADERS` sudah mengizinkan header `x-invoice-token` sehingga halaman tagihan menampilkan rincian biaya + kode unik dengan benar (tidak `Rp 0`).
* **Status Komunikasi Live ke BRI SNAP Sandbox Saat Ini (`PaymentTransactionLog`):**
  * **Tahap 1 — OAuth2 Access Token B2B (`POST /snap/v1.0/access-token/b2b`):** **SUKSES `HTTP 200 / 2007300`** dari server VPS Production (`https://pendaftaran.mentariku.org`) ke Sandbox BRI (`https://sandbox.partner.api.bri.co.id`).
  * **Tahap 2A — QRIS Generate (`POST /snap/v1.1/qr/qr-mpm-generate`):** Sudah lolos token (`2007300`) dan format `X-PARTNER-ID` numerik (`4004701` teratasi), namun masih mendapat **`HTTP 401 / 4014700: Unauthorized. Client`** karena nilai contoh docs (`merchantId`/`X-PARTNER-ID: 00007100010926`) belum di-mapping/whitelist oleh tim BRIAPI ke `Client ID` App `Pendaftaran Mentari`.
  * **Tahap 2B — BRIVA Create VA (`POST /snap/v1.0/transfer-va/create-va`):** Mendapat **`HTTP 401 / 4012701: Invalid Token (B2B)`** dan menu Dev Studio menampilkan form whitelist khusus `BRIVA` — menandakan layanan BRIVA Sandbox perlu aktivasi/whitelist langsung dari tim BRIAPI saat onboarding/Zoom.
* **Konfigurasi `.env` BRI di VPS Saat Ini:** `BRI_IS_PRODUCTION=False`, `BRI_WEBHOOK_VERIFY_SIGNATURE=False`, `BRI_WEBHOOK_VERIFY_TIMESTAMP=True`, `BRI_CHANNEL_ID=95221`, serta kredensial App Sandbox `Pendaftaran Mentari` tersimpan aman di `Backend/.env` VPS (jangan pernah menulis nilai secret/private key ke file Markdown atau Git!).

### Sumber Mendapatkan Nilai Kredensial Resmi dari Pihak BRI
| Variabel di `Backend/.env` | Sumber & Status Saat Ini |
| :--- | :--- |
| `BRI_PRIVATE_KEY_PATH` & `BRI_PUBLIC_KEY_PATH` | **Sudah aktif** di VPS (`/home/mentariku-laporan/htdocs/Pendaftaran_MIS/`) & terdaftar di Portal BRIAPI (`approved`). *(Buat keypair baru lagi khusus Production saat Go-Live nanti.)* |
| `BRI_CLIENT_ID`, `BRI_CLIENT_SECRET` | **Sandbox:** sudah terisi dari App `Pendaftaran Mentari` (`developers.bri.co.id`). **Production:** diterbitkan tim **API Partnership BRI** setelah PKS & UAT lolos. |
| `BRI_PARTNER_ID` & `BRI_CHANNEL_ID` | **Wajib dikonfirmasi saat Zoom BRI** untuk nilai resmi App Anda (format numerik / kode partner ter-mapping di Sandbox & Production). |
| `BRI_MERCHANT_ID` & `BRI_TERMINAL_ID` | **Sandbox:** minta ID yang di-whitelist ke App Anda dari tim BRI saat Zoom. **Production:** dari **Kantor Cabang / Merchant Acquisition QRIS BRI** atas nama Yayasan/Sekolah. |
| `BRI_BRIVA_INSTITUTION_CODE` & `BRI_BRIVA_NO` | Dari **RM / Kantor Cabang / tim BRIAPI** setelah produk **BRIVA WS SNAP** di-whitelist untuk App Anda. |
| `BRI_BANK_PUBLIC_KEY_PATH` | Minta **Public Key resmi milik server BRI** saat Zoom/UAT, simpan sebagai `../bri_public_key.pem`, lalu aktifkan `BRI_WEBHOOK_VERIFY_SIGNATURE=True`. |

---

## 2. Apa Saja yang Harus Anda Pelajari? (Peta Belajar 5 Pilar)

Anda **tidak perlu menghafal seluruh baris kode program**. Yang paling penting bagi Anda sebagai pemilik sistem / presenter saat berhadapan dengan tim BRI adalah menguasai **5 konsep berikut**:

### Pilar 1: Konsep Arsitektur Client → Server → Bank (Mengapa Tidak Boleh Langsung dari Frontend?)
* **Browser (React Frontend)** **TIDAK PERNAH** memegang `Client Secret`, `Private Key RSA`, atau menghubungi server BRI secara langsung.
* Browser hanya berbicara ke **Backend Django** kita. Backend Django-lah yang bertindak sebagai jembatan aman (*server-to-server*) ke server **BRI SNAP**.
* **Tujuannya:** Agar kunci rahasia (`private_key.pem` & `BRI_CLIENT_SECRET`) dan logika penentuan nominal tagihan tidak bisa dibaca atau dimanipulasi lewat *Inspect Element* browser.

### Pilar 2: Standar Otentikasi 2 Tahap BRI SNAP BI (RSA-SHA256 & HMAC-SHA512)
Tim BRI menggunakan standar Nasional **SNAP BI (Standar Nasional Open API Pembayaran Bank Indonesia)** yang terdiri dari 2 lapis tanda tangan digital:
1. **Tahap 1 — Minta Access Token B2B (`POST /snap/v1.0/access-token/b2b`)**
   * Menggunakan **Asymmetric Signature (`RSA-SHA256` / `PKCS1v15`)** yang ditandatangani dengan `private_key.pem` milik sekolah (`generate_rsa_signature()`).
   * Format data yang ditandatangani (`stringToSign`):
     `{X-CLIENT-KEY}|{X-TIMESTAMP}` (timestamp berformat ISO-8601 WIB `+07:00`, contoh `2026-12-03T10:30:00+07:00`).
   * Server BRI memverifikasi tanda tangan ini memakai `public_key.pem` yang sudah kita daftarkan di BRI Developer Portal.
   * Jika valid, BRI membalas `accessToken` yang di-cache server Django (`LocMemCache`, sekitar 13 menit agar hemat panggilan token).
2. **Tahap 2 — Panggil API Transaksi QRIS / BRIVA**
   * Setiap request transaksi memakai `Authorization: Bearer <accessToken>` + **Symmetric Signature (`HMAC-SHA512`)** (`generate_hmac_signature()`).
   * Format `stringToSign`:
     `METHOD:ENDPOINT_URL:ACCESS_TOKEN:LOWERCASE(HEX(SHA256(MINIFIED_BODY))):X-TIMESTAMP`
   * Ditandatangani memakai `BRI_CLIENT_SECRET`, ditambah header `X-PARTNER-ID`, `CHANNEL-ID`, dan `X-EXTERNAL-ID` (unik numerik per hari).

### Pilar 3: Alur Bisnis Pendaftaran hingga Pelunasan Otomatis
```mermaid
flowchart LR
    A["Calon Siswa Isi Form /daftar/:id"] --> B["Backend Django: Validasi File, Buat No Reg, Hitung Biaya & Kode Unik"]
    B --> C["Simpan TagihanPendaftaran (UNPAID) + UUID access_token"]
    C --> D["Backend Hit BRI SNAP: /qr/qr-mpm-generate (atau /transfer-va/create-va)"]
    D --> E["Tampilkan QRIS SVG / Nomor BRIVA di /tagihan/:no_reg?token=..."]
    E --> F["Siswa Bayar via BRImo / e-Wallet / ATM"]
    F --> G["BRI Kirim Webhook Callback ke /api/payment/bri/callback/..."]
    F --> H["Atau Siswa Klik 'Cek Status' -> Hit Query/Inquiry BRI"]
    G --> I["Verifikasi Signature & Timestamp -> mark_tagihan_paid() Atomik & Idempoten"]
    H --> I
    I --> J["Status Tagihan = PAID & Pendaftar = LUNAS (Tampil di Portal & Kwitansi)"]
```

### Pilar 4: Skema Database Inti (`ppdb` & `payment`)
Pahami 8 tabel/model utama yang menopang sistem:
* Modul **`ppdb`** ([Backend/ppdb/models.py](file:///c:/xampp/htdocs/mis_dev/Pendaftaran_MIS/Backend/ppdb/models.py)):
  1. `UnitPendidikan`: Daftar unit (TPA, KB, TK, SD, SMP, SMA), syarat, & aturan berkas upload per unit.
  2. `GelombangPendaftaran`: Periode tanggal aktif gelombang & `biaya_pendaftaran` resmi per unit.
  3. `JadwalSeleksi`: Jadwal tes pemetaan / observasi / wawancara per unit & gelombang.
  4. `Pendaftar`: Biodata lengkap calon siswa, path dokumen upload, `no_registrasi` unik (`MIS-2026-xxxxxx`), `status_pembayaran`, `status_dokumen`, `status_seleksi`, serta FK ke `JadwalSeleksi`.
* Modul **`payment`** ([Backend/payment/models.py](file:///c:/xampp/htdocs/mis_dev/Pendaftaran_MIS/Backend/payment/models.py)):
  5. `PengaturanSistem`: Fallback konfigurasi BRI API di Django Admin (prioritas utama tetap membaca dari `.env`).
  6. `VoucherDiskon`: Kode voucher diskon, nominal potongan, kuota, status aktif, & masa berlaku.
  7. `TagihanPendaftaran`: Relasi `1-to-1` ke `Pendaftar`, berisi `access_token` (UUID rahasia invoice), `biaya_pokok`, `kode_unik`, `potongan_voucher`, `total_tagihan`, `status` (`UNPAID`/`PAID`), `metode_pembayaran` (`QRIS`/`BRIVA`/`MANUAL`), `partner_reference_no`, `bri_reference_no`, `qris_string`, `briva_no`, `paid_at`, & `bukti_pembayaran`.
  8. `PaymentTransactionLog`: Audit trail komunikasi dengan BRI (`action`, `external_id`, `partner_reference_no`, `bri_reference_no`, `http_status`, `response_code`, `request_payload`, `response_payload`, `is_success`).

### Pilar 5: Lapisan Keamanan yang Sudah Diterapkan (Plus Hal yang Wajib Diaktifkan saat Production)
Pelajari daftar poin di Bagian 3 di bawah agar Anda bisa menjawab pertanyaan auditor/BRI dengan tepat.

---

## 3. Skema Sistem Keamanan `Pendaftaran_MIS`

### A. Keamanan Aplikasi Web & Data Pendaftar
1. **Proteksi Anti-IDOR pada Invoice (`_is_authorized_for_tagihan`)**
   * Seseorang tidak bisa sekadar menebak nomor registrasi di URL `/tagihan/MIS-2026-123456/` untuk mengintip tagihan siswa lain.
   * Backend memeriksa salah satu dari 3 kunci: JWT milik siswa bersangkutan, JWT Admin (`is_staff`/`is_superuser`), **atau** `access_token` UUID4 unik milik tagihan tersebut yang dibandingkan dengan `hmac.compare_digest()` (mencegah *timing attack*).
2. **Nomor Registrasi Acak Kriptografis**
   * Menggunakan `secrets.randbelow(900000)` (`MIS-2026-XXXXXX`) bukan nomor urut `0001, 0002`, sehingga pihak luar tidak mudah melakukan enumerasi jumlah pendaftar atau menebak ID siswa.
3. **RBAC (Role-Based Access Control) & Secure-by-Default DRF**
   * Di `settings.py`, default seluruh endpoint wajib terautentikasi (`IsAuthenticated`).
   * Seluruh endpoint `/api/admin/...` dan `/api/payment/admin/...` mewajibkan permission `IsPPDBAdmin` (`is_staff` atau `is_superuser`). Akun calon siswa ditolak dengan `403 Forbidden`.
   * Endpoint unit & gelombang memakai `IsAdminOrReadOnly` (publik hanya boleh baca, ubah/hapus wajib Admin).
4. **Anti Mass-Assignment (`PendaftarSerializer.read_only_fields`)**
   * Field sensitif (`no_registrasi`, `unit`, `status_pembayaran`, `status_dokumen`, `status_seleksi`, `jadwal`) dikunci *read-only* di serializer calon siswa agar pendaftar tidak bisa memalsukan status `LUNAS` atau `LULUS` lewat request API `PATCH /dashboard-data/`.
5. **Server-Side Pricing & Voucher Validation**
   * Biaya formulir selalu diambil langsung dari tabel `GelombangPendaftaran` aktif di database + kode unik acak `100–999` (`secrets.randbelow`).
   * Validasi voucher dilakukan di server (`ApplyVoucherAPIView`) dan otomatis men-regenerate QRIS dengan nominal terbaru.
6. **Validasi Upload Dokumen Berbasis Magic Bytes (`ppdb/validators.py`)**
   * Menolak file > 2 MB (serta batas global server 5 MB).
   * Memeriksa ekstensi (`.jpg`, `.jpeg`, `.png`, `.pdf`) **dan isi header biner (magic bytes)**: JPEG (`FF D8 FF`), PNG (`89 50 4E 47`), PDF (`%PDF-`). File `.php`/`.html`/`.exe` yang diganti ekstensi menjadi `.jpg` akan langsung ditolak!
   * File disimpan memakai nama acak **UUID4** (`dokumen/<uuid>.ext`, `bukti_bayar/<uuid>.ext`) agar aman dari *path traversal* maupun overwrite file.
7. **Verifikasi Ganda di Endpoint Cek Kelulusan Publik (`CekStatusPublikAPIView`)**
   * Wajib memasukkan **Nomor Registrasi + Tanggal Lahir** sekaligus, dan responsnya hanya mengembalikan status non-sensitif (tanpa NIK, HP, alamat, atau dokumen).
8. **Rate Limiting (Anti Brute-Force & Spam)**
   * Login: `10/menit`, Daftar: `15/jam`, Cek Status: `20/menit`, Payment Actions: `40/menit`, Anon: `120/menit`, User: `300/menit`.
9. **Production Hardening (`settings.py` saat `DEBUG=False`)**
   * Wajib ada `SECRET_KEY` acak dan `ALLOWED_HOSTS` eksplisit (`*` ditolak).
   * `CORS_ALLOWED_ORIGINS` & `CSRF_TRUSTED_ORIGINS` dikunci ke domain resmi `https://pendaftaran.mentariku.org`.
   * Header keamanan aktif: `HSTS` 1 tahun, `HttpOnly` & `Secure` cookies, `X_FRAME_OPTIONS = 'DENY'`, `SECURE_CONTENT_TYPE_NOSNIFF = True`, dan `JSONRenderer` (menonaktifkan Browsable API DRF di production).

### B. Keamanan Khusus Integrasi BRI SNAP & Transaksi
1. **Rahasia di Luar Kode & Repo (`.gitignore` + `.env` + `.pem`)**
   * File `.env`, `*.pem`, `*.key`, dan `db.sqlite3` masuk `.gitignore`.
   * `private_key.pem` dibaca via path (`BRI_PRIVATE_KEY_PATH`), bukan dikirim ke frontend atau dicatat ke `PaymentTransactionLog`.
2. **Transaksi Atomik & Idempoten (`mark_tagihan_paid`)**
   * Memakai `with transaction.atomic():` + `TagihanPendaftaran.objects.select_for_update()` untuk mencegah *race condition* jika webhook BRI dan tombol *Cek Status* berjalan bersamaan.
   * Jika tagihan sudah `PAID`/`LUNAS`, callback ulang langsung aman diabaikan (idempoten).
   * Nominal bayar yang dikirim BRI diverifikasi tidak boleh kurang dari `tagihan.total_tagihan` (anti *underpayment* / *short-pay*).
3. **Verifikasi Inbound Webhook (`verify_bri_callback_signature`)**
   * **Anti-Replay Attack:** Memvalidasi `X-TIMESTAMP` dengan toleransi selisih waktu maksimal 15 menit (`900` detik) jika `BRI_WEBHOOK_VERIFY_TIMESTAMP=True`.
   * **Signature Verification:** Mendukung verifikasi **Asymmetric RSA-SHA256** (`BRI_BANK_PUBLIC_KEY_PATH` / `bri_public_key`) dan **Symmetric HMAC-SHA512** (`client_secret`), aktif saat `BRI_WEBHOOK_VERIFY_SIGNATURE=True`.

### C. Status Audit Kode & Checklist Menuju Go-Live Production

**Sudah Diselesaikan di Kode Saat Ini ✅:**
* **`CORS_ALLOW_HEADERS` (`settings.py`):** Header `x-invoice-token` sudah diizinkan pada preflight CORS.
* **Helper Retry & Log Header (`bri_api.py`):** `_post_snap_service()` otomatis refresh token B2B 1x saat `401`, panjang `X-EXTERNAL-ID` BRIVA dibatasi 9 digit sesuai SNAP BRIVA, `inquiry_briva_status()` memakai padding 8 karakter `partnerServiceId`, dan header request tercatat pada log error.
* **Validasi Status Callback BRIVA (`views.py`):** `BriBrivaCallbackAPIView` sudah memvalidasi `paymentFlagStatus` / `trxStatus` sebelum melunaskan tagihan.
* **Atomic Lock Kuota Voucher (`views.py`):** `ApplyVoucherAPIView` sudah dibungkus `transaction.atomic()` + `select_for_update()` untuk `TagihanPendaftaran` dan `VoucherDiskon`, lalu otomatis memperbarui QRIS/BRIVA aktif.
* **Pembersihan Kredensial Helper:** `postman_helper.py` & `postman_helper_qris.py` sudah diubah membaca `.env`, tidak lagi menyimpan secret hardcoded.

**Masih Wajib Dilengkapi Saat / Setelah Zoom UAT Menuju Production ⏳:**
* **Whitelist & Kredensial Resmi Sandbox/Production dari BRI:** Minta tim BRI mem-binding `X-PARTNER-ID`, `merchantId`, `terminalId`, `CHANNEL-ID`, dan `Institution Code BRIVA` ke App Anda agar status QRIS (`4014700`) & BRIVA (`4012701`) menjadi `200`.
* **Aktifkan `BRI_WEBHOOK_VERIFY_SIGNATURE=True`:** Setelah mendapat **Public Key resmi BRI** saat UAT/Production, simpan filenya ke `BRI_BANK_PUBLIC_KEY_PATH` dan ubah ke `True` agar webhook palsu ditolak.
* **Konfirmasi Payload `stringToSign` & `virtualAccountData` Callback:** Sesuaikan jika dokumen UAT BRI punya format khusus pada callback webhook production.
* **Skala Traffic Tinggi (Opsional saat Puncak PPDB):** Pertimbangkan migrasi dari `db.sqlite3` ke **PostgreSQL** (+ Redis Cache bila memakai multi-worker Gunicorn).

---

## 4. Daftar Lengkap Endpoint API Sistem

### A. Endpoint Internal Backend (`https://pendaftaran.mentariku.org`)

| Kategori | Method & Path Endpoint | Akses / Keamanan | Fungsi |
| :--- | :--- | :--- | :--- |
| **Katalog Publik** | `GET /api/units/` & `GET /api/units/<kode>/` | Publik (Read Only; Write wajib Admin) | Daftar unit, syarat, konfigurasi berkas, gelombang aktif, & biaya. |
| | `GET /api/gelombang/` & `POST /api/gelombang/` | Publik Read / Admin Write | Daftar & kelola gelombang pendaftaran. |
| **Registrasi & Auth** | `POST /api/daftar/` | Publik + `DaftarRateThrottle` (`15/hr`) | Simpan biodata & berkas tervalidasi, buat User siswa & `TagihanPendaftaran`, lalu generate QRIS awal BRI. |
| | `POST /api/login/` & `POST /api/token/refresh/` | Publik + `LoginRateThrottle` (`10/min`) | Login siswa/admin mengembalikan JWT Access & Refresh Token + `role`. |
| | `POST /api/change-password/` | JWT Login (`IsAuthenticated`) | Ganti kata sandi akun yang sedang login. |
| | `POST /api/cek-status/` | Publik + `StatusCheckRateThrottle` (`20/min`) | Cek kelulusan/status publik (wajib `no_registrasi` + `tanggal_lahir`). |
| **Portal Siswa** | `GET / PATCH /api/dashboard-data/` | JWT Login (`IsAuthenticated`) | Lihat & perbarui biodata siswa (field status/bayar terkunci *read-only*). |
| | `PATCH / PUT /api/upload-dokumen/` | JWT Login (`IsAuthenticated`) | Unggah / ganti berkas Akta, KK, Foto, Ijazah, Rapor. |
| | `GET /api/jadwal/` | JWT Login (`IsAuthenticated`) | Lihat jadwal seleksi siswa sesuai jadwal terpasang / unitnya. |
| **Pembayaran (Student/Invoice)** | `GET /api/payment/tagihan/<no_registrasi>/` | JWT Pemilik / Admin / `X-Invoice-Token` + `PaymentRateThrottle` | Ambil detail tagihan, kode QRIS, dan nomor BRIVA. |
| | `POST /api/payment/cek-pembayaran/<no_registrasi>/` | JWT Pemilik / Admin / `X-Invoice-Token` | Trigger Inquiry/Query real-time ke server BRI SNAP (QRIS atau BRIVA). |
| | `POST /api/payment/regenerate/<no_registrasi>/` | JWT Pemilik / Admin / `X-Invoice-Token` | Buat QRIS baru / buat Virtual Account BRIVA untuk tagihan `UNPAID`. |
| | `POST /api/payment/apply-voucher/<no_registrasi>/` | JWT Pemilik / Admin / `X-Invoice-Token` | Terapkan/hapus voucher diskon di server & perbarui QRIS. |
| | `POST /api/payment/upload-bukti/<no_registrasi>/` | JWT Pemilik / Admin / `X-Invoice-Token` | Unggah struk pembayaran manual sebagai cadangan verifikasi panitia. |
| **Webhook BRI (Inbound)** | `POST /api/payment/bri/callback/qris/` | Server BRI (`X-TIMESTAMP` + `X-SIGNATURE`) | Menerima notifikasi pembayaran sukses QRIS MPM dari BRI secara real-time. |
| | `POST /api/payment/bri/callback/briva/` | Server BRI (`X-TIMESTAMP` + `X-SIGNATURE`) | Menerima notifikasi pembayaran sukses BRIVA dari BRI secara real-time. |
| **Admin Portal PPDB** | `GET /api/admin/stats/` | JWT Admin (`IsPPDBAdmin`) | Statistik total pendaftar, lunas, belum bayar, & rekap per unit. |
| | `GET /api/admin/pendaftar/` & `GET/PATCH/DELETE /api/admin/pendaftar/<id>/` | JWT Admin (`IsPPDBAdmin`) | Kelola daftar pendaftar, verifikasi berkas, & sinkron pelunasan manual. |
| | `POST /api/admin/pendaftar/<id>/keputusan/` | JWT Admin (`IsPPDBAdmin`) | Tetapkan kelulusan (`LULUS` / `TIDAK LULUS` / `BELUM PENGUMUMAN`). |
| | `GET/POST /api/admin/jadwal/` & `/api/admin/jadwal/<id>/`, `.../peserta/`, `.../assign/` | JWT Admin (`IsPPDBAdmin`) | CRUD jadwal seleksi, lihat peserta jadwal, & tugaskan peserta. |
| | `GET /api/payment/admin/logs/` | JWT Admin (`IsPPDBAdmin`) | Lihat 200 log audit transaksi komunikasi BRI SNAP terbaru. |

### B. Endpoint Outbound ke Server BRI Open API (SNAP BI)
*Base URL Sandbox:* `https://sandbox.partner.api.bri.co.id`  
*Base URL Production:* `https://partner.api.bri.co.id`

| Layanan BRI | Method & Endpoint BRI SNAP | Signature yang Dipakai | Dipakai di Fungsi (`Backend/payment/bri_api.py`) |
| :--- | :--- | :--- | :--- |
| **Access Token B2B** | `POST /snap/v1.0/access-token/b2b` | Asymmetric **RSA-SHA256** (`client_id\|timestamp`) | `get_b2b_snap_token()` |
| **QRIS MPM Generate** | `POST /snap/v1.1/qr/qr-mpm-generate` | Symmetric **HMAC-SHA512** + Bearer Token | `generate_qris_dynamic()` |
| **QRIS MPM Query Status** | `POST /snap/v1.0/qr/qr-mpm-query` | Symmetric **HMAC-SHA512** + Bearer Token | `query_qris_status()` |
| **BRIVA Create VA** | `POST /snap/v1.0/transfer-va/create-va` | Symmetric **HMAC-SHA512** + Bearer Token | `create_briva()` |
| **BRIVA Inquiry Status** | `POST /snap/v1.0/transfer-va/inquiry-va` | Symmetric **HMAC-SHA512** + Bearer Token | `inquiry_briva_status()` |

---

## 5. Apakah Kurang Paham Kode Program Berdampak saat Presentasi?

**Singkatnya: Tidak selama Anda paham alur, logika bisnis, dan keamanannya.**
Dalam sesi pertemuan teknis / UAT bersama pihak Bank (BRI Open API), mereka **tidak menyuruh Anda live-coding atau menguji hafalan syntax Python/React**. Yang mereka nilai adalah **kesiapan integrasi sistem mitra** (*Merchant/Partner Readiness*):
* Apakah sistem mitra mengikuti spesifikasi SNAP BI (Token RSA + Transaksi HMAC + format timestamp & header)?
* Apakah sistem punya endpoint HTTPS yang valid dan stabil?
* Apakah skenario pembayaran gagal, double-callback, nominal tidak cocok, dan logging rekonsiliasi sudah dipikirkan?
* Apakah kunci rahasia (`Client Secret` & `Private Key`) aman di backend?

Jika ada detail sintaks/spek baru dari BRI saat rapat (misalnya: *"Pak, untuk BRIVA Callback format field `virtualAccountData`-nya nanti pakai struktur V2"* atau *"Public Key BRI pakai key ini"*), Anda cukup mencatat kebutuhannya lalu mendiskusikan dan menyesuaikan kodenya setelah rapat — itu hal yang **100% normal** dalam integrasi API perbankan!

---

## 6. Prediksi Pertanyaan Programmer / Tim Teknis BRI API & Cara Menjawabnya

Berikut pertanyaan yang **paling sering muncul** saat presentasi / asesmen teknis BRI Open API beserta jawaban akurat sesuai kode `Pendaftaran_MIS`:

1. **Tanya BRI:** *"Bagaimana sistem Anda melakukan autentikasi dan penandatanganan request ke BRI SNAP?"*
   * **Jawaban Anda:** *"Sistem kami menggunakan arsitektur Backend Django server-to-server. Untuk token B2B (`/snap/v1.0/access-token/b2b`), backend kami menandatangani string `client_id|timestamp` (WIB `+07:00`) memakai Asymmetric RSA-SHA256 (`PKCS1v15`) dengan Private Key 2048-bit yang disimpan terpisah di luar webroot. Access token di-cache di server selama ~13 menit sebelum expired. Untuk request transaksi QRIS dan BRIVA, backend memakai `Bearer token` ditambah Symmetric Signature `HMAC-SHA512` dari `METHOD:ENDPOINT:TOKEN:SHA256(BODY):TIMESTAMP` dengan `Client Secret` dan `X-EXTERNAL-ID` numerik unik per transaksi."*

2. **Tanya BRI:** *"Apakah `Client Secret` atau `Private Key` ada yang terekspos di sisi frontend/browser?"*
   * **Jawaban Anda:** *"Tidak ada sama sekali. React Frontend hanya menerima string QRIS (`qrContent`) untuk dirender jadi QRCode SVG, nomor BRIVA, dan status pembayaran. Semua kredensial dan key RSA disimpan di file `.env` / file `.pem` di backend dengan permission terbatas (`chmod 600`) dan di-ignore dari Git."*

3. **Tanya BRI:** *"Bagaimana alur jika siswa sudah transfer atau scan QRIS? Apakah real-time?"*
   * **Jawaban Anda:** *"Kami menyiapkan mekanisme ganda (dual-verification): Pertama secara **real-time push** lewat endpoint Webhook Callback HTTPS kami (`/api/payment/bri/callback/qris/` dan `/api/payment/bri/callback/briva/`), sementara layar invoice user melakukan polling otomatis setiap 5 detik. Kedua secara **pull/rekonsiliasi aktif**, user bisa menekan tombol 'Cek Status Pembayaran' yang menembak endpoint `qr-mpm-query` / `inquiry-va` langsung ke server BRI."*

4. **Tanya BRI:** *"Bagaimana sistem Anda menangani jika BRI mengirim notifikasi callback dua kali (retry) atau terjadi klik cek status bersamaan dengan webhook?"*
   * **Jawaban Anda:** *"Di fungsi `mark_tagihan_paid()`, kami membungkus proses pelunasan dengan `transaction.atomic()` dan row-level database lock `select_for_update()`. Jika tagihan sudah berstatus `PAID` atau `LUNAS`, callback lanjutan bersifat idempoten — langsung mengembalikan respons sukses `200` tanpa memproses ulang atau merusak data."*

5. **Tanya BRI:** *"Bagaimana jika ada pihak tidak bertanggung jawab menembak URL webhook callback Anda seolah-olah dari BRI, atau memanipulasi nominal bayar?"*
   * **Jawaban Anda:** *"Kami menyiapkan 3 lapis pertahanan di webhook: Pertama validasi `X-TIMESTAMP` dengan batas deviasi maksimal 15 menit (anti replay-attack). Kedua verifikasi `X-SIGNATURE` menggunakan BRI Bank Public Key (`BRI_WEBHOOK_VERIFY_SIGNATURE=True` yang akan kami aktifkan setelah menerima Public Key resmi BRI pada tahap UAT). Ketiga validasi nominal (`paid_amount >= total_tagihan`) sehingga pembayaran kurang tidak akan melunaskan tagihan."*

6. **Tanya BRI:** *"Apakah semua transaksi tercatat jika suatu hari perlu rekonsiliasi atau investigasi error `responseCode`?"*
   * **Jawaban Anda:** *"Ya, setiap hit ke API BRI (Token B2B, QRIS Generate/Query, BRIVA Create/Inquiry, dan Webhook Callback) selalu kami catat di tabel `PaymentTransactionLog` berisi `external_id`, `partner_reference_no`, `bri_reference_no`, `http_status`, `response_code`, serta payload request/response tanpa menyimpan secret atau bearer token."*

7. **Tanya BRI:** *"Untuk BRIVA, `partnerServiceId` dan nomor VA-nya digenerate seperti apa?"*
   * **Jawaban Anda:** *"Sesuai spesifikasi SNAP BI, `partnerServiceId` (Institution Code BRIVA) kami pad rata kanan hingga 8 karakter (`rjust(8, ' ')`), `customerNo` kami ambil 12 digit numerik dari nomor registrasi siswa, dan `trxId` unik per transaksi, dengan masa berlaku default 48 jam."*

8. **Tanya BRI:** *"Berapa IP server dan URL callback HTTPS yang harus kami whitelist?"*
   * **Jawaban Anda (siapkan sebelum rapat):**
     * Domain HTTPS: `https://pendaftaran.mentariku.org`
     * Callback QRIS: `https://pendaftaran.mentariku.org/api/payment/bri/callback/qris/`
     * Callback BRIVA: `https://pendaftaran.mentariku.org/api/payment/bri/callback/briva/`
     * IP Public VPS saat ini (cek dulu via panel/terminal sebelum rapat): `31.97.111.124`

---

## 7. Panduan Presentasi Langkah demi Langkah ke Pihak BRI

Susun presentasi berdurasi **15–20 menit** dengan urutan yang rapi, fokus pada **bisnis + demo website HTTPS + kesiapan teknis SNAP BI + permintaan whitelist**:

### Tahap 1 — Pembukaan & Tujuan Bisnis (2–3 Menit)
* Perkenalkan profil lembaga (**PKBM Mentari Kayaarta / Mentari Islamic School Klaten**, unit TPA–KB–TK–SD–SMP–SMA).
* Jelaskan kebutuhan nyata: mempermudah wali murid membayar biaya formulir PPDB secara otomatis **24 jam** via **QRIS Dinamis** (semua bank & e-wallet) dan **BRIVA** tanpa panitia cek mutasi manual satu per satu.

### Tahap 2 — Demo Alur Live di Website `https://pendaftaran.mentariku.org` (5–7 Menit)
1. **Halaman Utama & Detail Unit (`/`, `/unit/sd`, `/unit/kb`)**: tunjukkan informasi unit dan biaya formulir per gelombang.
2. **Simulasi Pendaftaran (`/daftar/kb` atau `/daftar/sd`)**: tunjukkan formulir & validasi upload dokumen (ukuran maks 2 MB & pengecekan *magic bytes*), lalu hasil pembuatan Nomor Registrasi acak `MIS-2026-XXXXXX`.
3. **Halaman Invoice Pembayaran (`/tagihan/MIS-2026-652462?token=...`)**:
   * Tunjukkan URL memakai proteksi `access_token` UUID (kalau parameter `?token=` dihapus di tab incognito, otomatis ditolak `403`).
   * Tunjukkan rincian **Biaya Formulir + Kode Unik** dan fitur **Kode Voucher** yang memvalidasi & menghitung ulang tagihan di sisi server.
   * Tunjukkan switcher **QRIS Dinamis** dan **Virtual Account (BRIVA)**: jelaskan bahwa saat klik tombol **Generate QRIS / Buat Nomor BRIVA**, backend VPS langsung memanggil BRI Sandbox (`/snap/v1.0/access-token/b2b` sudah sukses `2007300`), lalu saat ini berhenti di `4014700 Unauthorized. Client` (QRIS) / `4012701 Invalid Token (B2B)` (BRIVA) menunggu whitelist & kredensial Merchant/Partner ID Sandbox resmi dari tim BRI.
4. **Admin Portal & Audit Trail (`/login` → `/admin-portal` & `/admin/` Django Admin)**:
   * *(Ingat akses Django Admin selalu pakai garis miring di akhir: `https://pendaftaran.mentariku.org/admin/`.)*
   * Tunjukkan tabel **`Log Transaksi Pembayaran` (`PaymentTransactionLog`)** yang menampilkan **`BRI_SNAP | TOKEN_B2B | 200 | 2007300` ✅** dan log request payload + header QRIS (`4014700`).

### Tahap 3 — Penjelasan Arsitektur & Keamanan Teknis (5 Menit)
* Jelaskan alur **React Frontend ↔ Django Backend (`bri_api.py`) ↔ BRI SNAP API**: rahasia tidak pernah ada di browser, Token B2B pakai RSA-SHA256 (`private_key.pem` ↔ `public_key.pem`), endpoint transaksi pakai HMAC-SHA512 + `X-EXTERNAL-ID` numerik unik, dan webhook callback sudah siap dengan validasi `X-TIMESTAMP` + `X-SIGNATURE` + `transaction.atomic()` idempoten.

### Tahap 4 — Daftar Pertanyaan & Permintaan Konkret ke Tim BRI (Closing)
Jangan sampai rapat selesai tanpa menanyakan/meminta 5 poin ini:
1. **Whitelist & Kredensial Sandbox App `Pendaftaran Mentari`:** *"Token B2B (`/snap/v1.0/access-token/b2b`) dari VPS kami sudah berhasil `2007300`, tetapi hit QRIS MPM v1.1 membalas `4014700 Unauthorized. Client` dan BRIVA `4012701 Invalid Token (B2B)`. Mohon bantuan aktivasi/whitelist kedua produk tersebut beserta nilai `X-PARTNER-ID`, `CHANNEL-ID`, `merchantId`, `terminalId`, dan `partnerServiceId`/kode institusi BRIVA yang ter-mapping ke Client ID kami."*
2. **Akses Dev Studio / Simulasi Pembayaran Sandbox:** *"Bagaimana cara melakukan simulasi bayar Sandbox QRIS & BRIVA agar callback webhook masuk ke server kami selama masa UAT?"*
3. **Verifikasi Signature Webhook (`BRI_WEBHOOK_VERIFY_SIGNATURE=True`):** *"Kami sudah menyiapkan endpoint `https://pendaftaran.mentariku.org/api/payment/bri/callback/qris/` dan `/briva/`. Mohon kirimkan **Public Key resmi BRI** serta konfirmasi format exact `stringToSign` webhook callback."*
4. **Whitelist IP & Payload BRIVA Production:** *"Apakah IP Public VPS kami (`31.97.111.124`) perlu di-whitelist di sisi BRI? Dan di payload callback BRIVA Production, field status sukses apa saja yang dikirim BRI (`paymentFlagStatus`/`trxStatus`)?"*
5. **Alur & SLA Menuju Go-Live Production:** *"Setelah hasil UAT Sandbox kami kirim, berapa lama proses penerbitan kredensial Production (`Client ID`, `Client Secret`, `Merchant ID`, `Terminal ID`, `BRIVA`)?"*

---

## 7B. Skrip Bicara Siap Baca Saat Zoom / Presentasi dengan Tim BRI API

Gunakan skrip berikut sebagai contekan bicara agar presentasi terasa tenang, teknis, dan tepat sasaran:

> **1. Pembukaan (± 1 menit)**
> *"Selamat pagi/siang Bapak/Ibu tim BRI API. Perkenalkan, saya Rizal Ahmad Maulana, pengelola IT Portal Pendaftaran Siswa Baru (PPDB) Mentari Islamic School / PKBM Mentari Kayaarta Klaten. Kami sedang mengintegrasikan sistem PPDB online kami di domain `https://pendaftaran.mentariku.org` dengan BRI Open API SNAP untuk pembayaran biaya formulir via QRIS MPM Dinamis v1.1 dan BRIVA Web Service."*
>
> **2. Demo Alur User & Keamanan Dasar (± 3 menit — Share Screen Website)**
> *"Ini adalah website production kami di `https://pendaftaran.mentariku.org`. Calon wali murid memilih unit sekolah, mengisi formulir pendaftaran, lalu diarahkan ke halaman invoice yang dilindungi token akses UUID per tagihan — jadi pendaftar tidak bisa mengintip tagihan siswa lain hanya dengan menebak nomor registrasi. Di halaman tagihan ini sistem menampilkan rincian biaya pendaftaran resmi dari server, kode unik rekonsiliasi, opsi voucher diskon server-side, serta pilihan metode bayar QRIS Dinamis dan BRIVA."*
>
> **3. Penjelasan Arsitektur Teknis BRI SNAP (± 3 menit — Tunjukkan `PaymentTransactionLog` di `/admin/`)**
> *"Dari sisi integrasi SNAP BI, seluruh komunikasi ke BRI dilakukan server-to-server dari Backend Django kami; frontend React sama sekali tidak memegang Client Secret maupun Private Key. Untuk mendapatkan B2B Access Token (`/snap/v1.0/access-token/b2b`), backend menandatangani `client_id|timestamp` dengan RSA-SHA256 PKCS8 2048-bit. Seperti yang terlihat di Log Transaksi Admin kami ini, permintaan `TOKEN_B2B` dari VPS kami ke Sandbox BRI sudah berhasil dengan status `HTTP 200` (`responseCode 2007300`), dan token kami cache di server."*
>
> *"Untuk endpoint bisnis QRIS MPM Dinamis (`/snap/v1.1/qr/qr-mpm-generate`) dan BRIVA (`/snap/v1.0/transfer-va/create-va`), backend kami sudah membentuk signature `HMAC-SHA512`, `X-TIMESTAMP` WIB ISO-8601, dan `X-EXTERNAL-ID` numerik unik. Di sisi penerimaan notifikasi, kami juga sudah menyiapkan dua endpoint HTTPS callback (`/api/payment/bri/callback/qris/` dan `/briva/`) lengkap dengan pengecekan `X-TIMESTAMP`, verifikasi `X-SIGNATURE`, validasi nominal bayar, serta row-level locking atomik agar idempoten bila terjadi callback ganda."*
>
> **4. Penyampaian Kondisi Sandbox Saat Ini & Permintaan ke Tim BRI (± 3 menit — Inti Diskusi)**
> *"Saat ini di Environment Sandbox dengan App `Pendaftaran Mentari`, `TOKEN_B2B` sudah berhasil (`2007300`). Namun ketika menembak `qr-mpm-generate` dengan sample Merchant ID dari docs (`00007100010926`), kami mendapat `4014700: Unauthorized. Client`. Sedangkan saat menembak `create-va` BRIVA, kami mendapat `4012701: Invalid Token (B2B)` dan menu Dev Studio meminta pengajuan whitelist.*
> *Oleh karena itu, hari ini kami mohon arahan dari tim BRI:*
> *1) Untuk aktivasi/whitelist produk QRIS MPM Dinamis dan BRIVA Sandbox pada App kami,*
> *2) Konfirmasi nilai `X-PARTNER-ID`, `CHANNEL-ID`, `merchantId`, `terminalId`, dan `Institution Code BRIVA` yang benar untuk App kami,*
> *3) Mekanisme simulasi pembayaran UAT, Public Key BRI untuk verifikasi callback, serta persyaratan whitelist IP (`31.97.111.124`) menuju Production. Terima kasih."*

---

## 8. Checklist Singkat Sebelum & Sesudah Rapat BRI

### Sebelum Presentasi / Zoom dengan BRI
- [ ] **Tutup semua tab rahasia di VS Code** (`private_key.pem`, `Backend/.env`, `postman_helper_qris.py`, `postman_helper.py`) sebelum share screen! (Jika ingin menunjukkan kode saat Zoom, cukup tampilkan [Backend/payment/bri_api.py](file:///c:/xampp/htdocs/mis_dev/Pendaftaran_MIS/Backend/payment/bri_api.py) atau [Backend/payment/views.py](file:///c:/xampp/htdocs/mis_dev/Pendaftaran_MIS/Backend/payment/views.py).)
- [ ] Pastikan `https://pendaftaran.mentariku.org` bisa dibuka lancar, SSL hijau aktif, dan `pm2 status` menunjukkan `pendaftaran-backend` `online`.
- [ ] Pastikan tab browser sudah siap: Halaman Utama, Form Daftar, Halaman Tagihan `MIS-2026-652462` (`Rp 350.445`), Portal Siswa (`/login`), Admin Portal (`/admin-portal`), dan Django Admin (`/admin/payment/paymenttransactionlog/` yang menunjukkan `TOKEN_B2B 2007300`).
- [ ] Siapkan teks salinan di Notepad: IP Public VPS (`31.97.111.124`), `Client ID` Sandbox (`2EAYwMs99t3YSmsak45GINC1s7aSDjmJ`), domain `https://pendaftaran.mentariku.org`, dua URL callback (`.../api/payment/bri/callback/qris/` & `.../briva/`), serta isi `public_key.pem` dari VPS.

### Setelah Mendapat Whitelist / Kredensial Resmi dari BRI
- [ ] Isi `BRI_PARTNER_ID`, `BRI_CHANNEL_ID`, `BRI_MERCHANT_ID`, `BRI_TERMINAL_ID`, dan `BRI_BRIVA_INSTITUTION_CODE` / `BRI_BRIVA_NO` resmi di `Backend/.env` VPS, lalu `pm2 restart pendaftaran-backend --update-env`.
- [ ] Jalankan skenario UAT Sandbox QRIS + BRIVA sesuai arahan tim BRI dan simpan screenshot + log `PaymentTransactionLog`.
- [ ] **Sebelum Go-Live Production:** generate keypair RSA baru khusus Production (`chmod 600 private_key.pem`), simpan Public Key resmi BRI ke `BRI_BANK_PUBLIC_KEY_PATH`, aktifkan **`BRI_WEBHOOK_VERIFY_SIGNATURE=True`**, ubah **`BRI_IS_PRODUCTION=True`**, lalu `pm2 restart pendaftaran-backend --update-env`.
- [ ] Pertimbangkan migrasi DB dari `db.sqlite3` ke **PostgreSQL** (+ Redis Cache bila multi-worker Gunicorn) sebelum puncak PPDB.

---

## 9. Peta File Penting yang Wajib Anda Pelajari (Sesuai Kode Real Saat Ini)

Jika Anda ingin membuka dan mempelajari langsung bagian inti sistem tanpa tersesat di banyaknya file, cukup fokus pada **16 file inti** berikut ini:

### A. Pintu Masuk Konfigurasi & Routing Utama
1. **`Backend/core/settings.py`**
   * Memuat `.env` dengan `load_dotenv(BASE_DIR / '.env', override=True)`, mengatur mode `DEBUG` (fail-closed di production jika `SECRET_KEY` kosong atau `ALLOWED_HOSTS=*`), koneksi DB, `CORS_ALLOWED_ORIGINS`, **`CORS_ALLOW_HEADERS` (`*default_headers, 'x-invoice-token'`)**, `CSRF_TRUSTED_ORIGINS`, Security Headers, `REST_FRAMEWORK` (JWT & Rate Limit), dan masa berlaku token `SIMPLE_JWT`.
2. **`Backend/core/urls.py`**
   * Pembagi URL root backend: `/admin/` (Django Admin), `/api/` (diteruskan ke `ppdb/urls.py`), dan `/api/payment/` (diteruskan ke `payment/urls.py`).
3. **`Backend/.env` & `Backend/.env.example`**
   * Menyimpan rahasia environment (`SECRET_KEY`, `BRI_IS_PRODUCTION`, `BRI_CLIENT_ID`, `BRI_CLIENT_SECRET`, `BRI_PARTNER_ID`, `BRI_CHANNEL_ID`, `BRI_MERCHANT_ID`, `BRI_TERMINAL_ID`, `BRI_BRIVA_INSTITUTION_CODE`, `BRI_BRIVA_NO`, `BRI_PRIVATE_KEY_PATH`, `BRI_BANK_PUBLIC_KEY_PATH`, `BRI_WEBHOOK_VERIFY_SIGNATURE`).
4. **`generate_rsa.py`** *(di root `Pendaftaran_MIS/` dan `Backend/`)*
   * Script untuk membuat pasangan kunci **RSA 2048-bit PKCS8** (`private_key.pem` & `public_key.pem`). File `public_key.pem` itulah yang didaftarkan ke portal BRI Developer (`Pengaturan Kunci SNAP`).

### B. Jantung Integrasi BRI API & Keamanan Pembayaran (`Backend/payment/`)
5. **`Backend/payment/urls.py`**
   * Daftar seluruh route endpoint pembayaran (`/api/payment/tagihan/<no_registrasi>/`, `cek-pembayaran/`, `regenerate/`, `apply-voucher/`, `upload-bukti/`, callback webhook `bri/callback/qris/` & `bri/callback/briva/`, serta `admin/logs/`).
6. **`Backend/payment/bri_api.py`** *(File paling penting saat presentasi ke tim BRI — 718 baris)*
   * `_read_pem_from_path()` (baris 29) & `get_bri_config_dict()` (baris 47): membaca file `.pem` (termasuk fallback `Backend/` dan parent root) serta kredensial BRI dari `.env` (prioritas 1) atau DB `PengaturanSistem` (prioritas 2).
   * `generate_external_id()` (baris 111): numerik unik 36 digit (QRIS) dan maks 9 digit (BRIVA).
   * `generate_rsa_signature()` (baris 152) & `get_b2b_snap_token()` (baris 201): tanda tangan RSA-SHA256 & permintaan Access Token B2B BRI SNAP + cache server.
   * `generate_hmac_signature()` (baris 170), `_build_snap_service_headers()` (baris 264), & `_post_snap_service()` (baris 280): tanda tangan HMAC-SHA512 + retry otomatis 1x bila `401`.
   * `generate_qris_dynamic()` (baris 300) & `query_qris_status()` (baris 423): generate & query QRIS MPM Dinamis v1.1/v1.0.
   * `mark_tagihan_paid()` (baris 389): fungsi atomik `select_for_update()` yang idempoten + validasi nominal bayar.
   * `create_briva()` (baris 500) & `inquiry_briva_status()` (baris 586): create & inquiry Virtual Account BRIVA v1.0 (dengan padding 8 karakter `partnerServiceId`).
   * `verify_bri_callback_signature()` (baris 653): verifikasi `X-TIMESTAMP` (window 15 menit) dan `X-SIGNATURE` webhook masuk.
7. **`Backend/payment/views.py`** *(428 baris)*
   * `_is_authorized_for_tagihan()` (baris 31): gerbang anti-IDOR invoice (cek JWT atau `X-Invoice-Token` via `hmac.compare_digest()`).
   * `TagihanDetailAPIView` (baris 56), `CekPembayaranAPIView` (baris 76), `RegeneratePaymentAPIView` (baris 108), `ApplyVoucherAPIView` (baris 151 — dengan `transaction.atomic()` & `select_for_update()`), `UploadBuktiPembayaranAPIView` (baris 249).
   * `BriQrisCallbackAPIView` (baris 282) & `BriBrivaCallbackAPIView` (baris 349 — dengan pengecekan `paymentFlagStatus` / `trxStatus`): penerima webhook notification BRI SNAP.
   * `AdminPaymentLogsAPIView` (baris 423): endpoint melihat 200 log audit transaksi terakhir khusus Admin.
8. **`Backend/payment/models.py`**
   * Definisi tabel `PengaturanSistem`, `VoucherDiskon`, `TagihanPendaftaran` (termasuk field `access_token` UUID), dan `PaymentTransactionLog`.
9. **`Backend/payment/tests.py` & `Backend/ppdb/tests.py`**
   * 9 unit test otomatis yang memverifikasi anti-IDOR, proteksi RBAC Admin, validasi nominal/status webhook QRIS & BRIVA, voucher, serta CORS preflight `x-invoice-token`.

### C. Inti Pendaftaran, Akun Siswa, & Keamanan Upload (`Backend/ppdb/`)
10. **`Backend/ppdb/urls.py` & `Backend/ppdb/views.py`**
    * Endpoint pendaftaran (`POST /api/daftar/` di `PendaftarCreateAPIView`), login JWT (`/api/login/`), cek status ganda (`/api/cek-status/` di `CekStatusPublikAPIView`), dashboard siswa (`/api/dashboard-data/`), dan seluruh endpoint Admin Portal (`/api/admin/...`).
11. **`Backend/ppdb/permissions.py`**
    * Definisi `IsPPDBAdmin` (`is_staff`/`is_superuser`), `IsAdminOrReadOnly`, dan kelas rate limit (`LoginRateThrottle`, `DaftarRateThrottle`, `StatusCheckRateThrottle`, `PaymentRateThrottle`).
12. **`Backend/ppdb/validators.py`**
    * Validasi ukuran maks 2 MB, ekstensi whitelist, pengecekan *magic bytes* biner file (`_check_magic_bytes`), dan generator nama file acak UUID (`safe_dokumen_upload_path`, `safe_bukti_upload_path`).
13. **`Backend/ppdb/serializers.py` & `Backend/ppdb/models.py`**
    * `PendaftarSerializer` mengunci field status (`read_only_fields`) untuk mencegah manipulasi status bayar/kelulusan; `models.py` mendefinisikan struktur data Pendaftar, Unit, Gelombang, dan Jadwal.

### D. Frontend React & Integrasi UI (`Frontend/src/`)
14. **`Frontend/src/api/axiosInstance.js` & `Frontend/src/App.jsx`**
    * `axiosInstance.js` mengatur `getBaseApiUrl()`, otomatis menyisipkan `Bearer access_token` pada header setiap request, dan auto-redirect ke `/login` saat `401`. `App.jsx` memetakan seluruh rute URL halaman web.
15. **`Frontend/src/pages/landingpage/FormDaftarAwal.jsx`**
    * Menangani formulir pendaftaran publik `/daftar/:id`, upload berkas, submit `FormData` ke `POST /api/daftar/`, lalu meneruskan `no_registrasi` & `invoice_token` ke halaman tagihan.
16. **`Frontend/src/pages/landingpage/TagihanPembayaran.jsx`** *(Halaman paling sering didemokan)*
    * Halaman `/tagihan/:id?token=...` yang menampilkan rincian biaya + kode unik, pesan error koneksi/CORS yang informatif, voucher diskon, render `QRCodeSVG` (`qrcode.react`) untuk QRIS Dinamis, tab BRIVA, polling status tiap 5 detik, dan tombol `Cek Status Pembayaran`.

