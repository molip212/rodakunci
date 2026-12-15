# RodaKunci - Sistem Sewa Motor

Aplikasi web sewa motor berbasis **Python Flask** dan **SQLite** yang dijalankan di dalam **Docker**, lengkap dengan security hardening. Dibuat untuk tugas personal *Secure Containerized Application* (Cloud Computing).

Alur tugas: **Build, Containerize, Test, Secure, Document**.

## Fitur

- Login dengan password ter-hash dan dua peran: **ADMIN** (pengelola) dan **USER** (penyewa)
- Dashboard: spidometer penggunaan armada dan ringkasan biaya (belum dibayar, berjalan, sudah dibayar)
- Papan kunci: melihat, menyaring, dan menyewa motor (1 sampai 14 hari)
- Halaman admin: tambah, ubah, hapus motor, serta log aktivitas
- Status sewa dan pembayaran: ADMIN menandai lunas dan mengonfirmasi motor kembali

| Fitur | USER | ADMIN |
|---|---|---|
| Melihat dashboard dan daftar motor | Ya (data sendiri) | Ya (semua data) |
| Menyewa motor | Ya | Ya |
| Tambah, ubah, hapus motor | Tidak | Ya |
| Tandai lunas, konfirmasi motor kembali | Tidak | Ya |
| Melihat log aktivitas | Tidak | Ya |

## Teknologi

Python 3.12, Flask 3.1.3, gunicorn 23.0.0, SQLite, Tailwind CSS (CDN), Docker.

## Struktur Proyek

```
.
├── app.py
├── requirements.txt
├── Dockerfile
├── .dockerignore
├── .gitignore
├── .env.example
├── README.md
├── templates/
└── screenshots/
```

## Cara Menjalankan dengan Docker

Prasyarat: Docker Desktop sudah terpasang dan berjalan.

**1. Ambil proyek**

```
git clone https://github.com/USERNAME/rodakunci.git
cd rodakunci
```

**2. Buat berkas `.env`**

Salin `.env.example` menjadi `.env`, lalu isi nilainya:

```
SECRET_KEY=isi-dengan-string-acak-panjang
ADMIN_PASSWORD=isi-password-admin
USER_PASSWORD=isi-password-user
```

Contoh membuat `SECRET_KEY`:

```
python -c "import secrets; print(secrets.token_hex(32))"
```

**3. Build image**

```
docker build -t rodakunci .
```

**4. Jalankan container**

```
docker run -d --name rodakunci -p 5001:5000 --env-file .env -v rodakunci-data:/data rodakunci
```

**5. Buka aplikasi**

Buka http://localhost:5001 dan login:

| Username | Peran | Password |
|---|---|---|
| `admin` | ADMIN | nilai `ADMIN_PASSWORD` di `.env` |
| `rina` | USER | nilai `USER_PASSWORD` di `.env` |

### Catatan

- Port **5001** dipakai karena port 5000 bisa ditolak oleh Windows. Port di dalam container tetap 5000. Kalau 5001 juga terpakai, ganti angka di sebelah kiri, misalnya `-p 5002:5000`.
- Data disimpan di volume Docker `rodakunci-data`, jadi tidak hilang saat container dihapus.
- Akun dibuat **sekali** saat database pertama kali dibuat. Mengubah password di `.env` setelah itu tidak mengubah password yang sudah tersimpan. Untuk mengganti password, hapus volume lalu jalankan ulang (seluruh data akan hilang):

```
docker rm -f rodakunci
docker volume rm rodakunci-data
```

### Perintah berguna

```
docker ps                      # cek container yang berjalan
docker logs rodakunci          # lihat log
docker rm -f rodakunci         # hentikan dan hapus container
```

## Menjalankan Tanpa Docker (opsional)

PowerShell di folder proyek:

```
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:SECRET_KEY="isi"; $env:ADMIN_PASSWORD="isi"; $env:USER_PASSWORD="isi"
python app.py
```

Buka http://127.0.0.1:5000

## Keamanan yang Diterapkan

| Area | Penerapan |
|---|---|
| Authentication | Login, password disimpan sebagai hash, pesan gagal yang seragam, session dibersihkan saat login |
| Authorization (RBAC) | Peran ADMIN dan USER dicek di server pada setiap permintaan, USER ke `/admin` mendapat 403 |
| Least privilege | USER hanya melihat data miliknya dan tidak bisa mengelola armada |
| Secret management | `SECRET_KEY` dan password dari environment variable, `.env` tidak masuk image maupun repository |
| Container security | Image `python:3.12-alpine`, berjalan sebagai user non-root (`appuser`), `.dockerignore`, tanpa secret di image |
| Perlindungan aplikasi | Query SQL berparameter, validasi input, token CSRF, cookie HttpOnly dan SameSite, header keamanan, login diblokir 5 menit setelah 5 kali gagal |
| Monitoring | Log aktivitas (login, login gagal, akses ditolak, sewa, perubahan data) di halaman admin dan `docker logs` |

## Hasil Pemindaian Image (Docker Scout)

| Base image | Critical | High | Medium | Low |
|---|---|---|---|---|
| `python:3.12-slim` (sebelum) | 0 | 6 | 11 | 41 |
| `python:3.12-alpine` (sesudah) | 0 | 0 | 5 | 1 |

## Pengujian Singkat

| Pengujian | Cara | Hasil yang diharapkan |
|---|---|---|
| Login | Login sebagai `admin` dengan password benar | Dashboard tampil |
| Password salah | Login dengan password salah | Ditolak |
| USER ke halaman admin | Login sebagai `rina`, buka `/admin` | 403 akses ditolak |
| Secret | `docker run --rm rodakunci ls -a /app` | Tidak ada berkas `.env` |
| Pembatasan login | Salah password 6 kali pada username yang sama | Percobaan ke-6 diblokir |
| Container non-root | `docker exec rodakunci whoami` | `appuser` |

## Screenshot

Simpan gambar di folder `screenshots/` dengan nama berikut agar tampil di sini.

| Berkas | Isi |
|---|---|
| `login.png` | Halaman login |
| `dashboard-admin.png` | Dashboard setelah login sebagai ADMIN |
| `login-gagal.png` | Login dengan password salah |
| `akses-ditolak.png` | Halaman 403 untuk USER |
| `build.png` | Proses `docker build` |
| `docker-ps.png` | Hasil `docker ps` |
| `whoami.png` | Hasil `docker exec rodakunci whoami` dan `id` |
| `log-aktivitas.png` | Log aktivitas di halaman admin |

![Halaman login](screenshots/login.png)
![Dashboard admin](screenshots/dashboard-admin.png)
![Akses ditolak](screenshots/akses-ditolak.png)

## Keterbatasan

Aplikasi ini dibuat untuk pembelajaran dan belum setara sistem produksi: belum memakai HTTPS dan autentikasi dua faktor, blokir percobaan login hilang saat container dimulai ulang, dan image masih memiliki 5 celah Medium dan 1 Low.

Jangan unggah berkas `.env` ke repository.
