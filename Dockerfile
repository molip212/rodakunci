# Image dasar: Python 3.12 versi Alpine (kecil, celahnya lebih sedikit)
FROM python:3.12-alpine

# Pengaturan: tidak membuat file .pyc, log langsung tampil, lokasi database
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DB_PATH=/data/rental.db

# Folder kerja di dalam container
WORKDIR /app

# Salin daftar library dulu supaya instalasinya bisa dipakai ulang (cache)
COPY requirements.txt .

# Pasang library (Flask dan gunicorn) tanpa menyimpan cache pip
RUN pip install --no-cache-dir -r requirements.txt

# Buat user biasa "appuser" (bukan root) dan folder /data miliknya
RUN adduser -S -D -H -u 10001 appuser \
 && mkdir /data && chown appuser /data

# Salin kode aplikasi dan tampilan HTML, pemiliknya appuser
COPY --chown=appuser app.py .
COPY --chown=appuser templates templates

# Mulai dari sini aplikasi berjalan sebagai appuser
USER appuser

# Aplikasi memakai port 5000 di dalam container
EXPOSE 5000

# Jalankan aplikasi dengan gunicorn (1 proses, 4 thread)
CMD ["gunicorn", "-b", "0.0.0.0:5000", "--worker-class", "gthread", "--threads", "4", "app:app"]