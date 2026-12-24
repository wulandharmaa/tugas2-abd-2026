# Panduan Dataset — Tugas 2 (Data Product)

Folder ini digunakan untuk menempatkan dataset yang dipakai dalam dashboard analitik.

> **PENTING:** Jangan pernah melakukan `git commit` atau `git push` file dataset besar (>100MB) langsung ke repository GitHub! File data besar harus diabaikan melalui `.gitignore`.

---

## Informasi Dataset Kelompok

- **Nama Dataset:** [Indonesian News Dataset]
- **Sumber Data:** [Kaggle — iqbalmaulana/indonesian-news-dataset](https://www.kaggle.com/datasets/
- **Ukuran File Mentah:** [702 MB]
- **Jumlah Baris:** [39.498 Baris]
- **Format File:** [CSV]

---

## Instruksi Pengunduhan & Penyiapan Data

Seluruh tahap pengunduhan, validasi skema, pembersihan, transformasi Polars, dan penyimpanan Parquet sudah disatukan di dalam [`src/queries.py`](../src/queries.py):

```bash
pip install -r requirements.txt
pip install kagglehub      # hanya diperlukan jika data/data.csv belum ada (belum tercantum di requirements.txt)
python -m src.queries      # mengunduh (bila belum ada), membersihkan, dan membuat file Parquet
```

Jika `data/data.csv` sudah tersedia di folder `data/`, perintah `python -m src.queries` otomatis melewati tahap unduh dan langsung menjalankan pipeline pembersihan.
```

---

## Skema Struktur Kolom Data

| Nama Kolom | Tipe Data | Deskripsi Makna |
|------------|:---------:|-----------------|
| `id` | `String` | Identitas unik artikel dari sumber dataset |
| `source` | `String` | Kode portal berita (`kumparan`, `okezone`, `cnbcindonesia`, `suara`, `tempo`, `cnnindonesia`, `jawapos`) |
| `title` | `String` | Judul artikel berita |
| `url` | `String` | Tautan asli menuju artikel pada situs penerbit |
| `content` | `String` | Teks isi lengkap artikel berita |
| `summary` | `String` | Ringkasan singkat artikel *(10 baris bernilai kosong/null)* |
| `tanggal` | `Datetime[μs]` | Waktu tayang artikel hasil normalisasi format tanggal |
| `tanggal_dari_created_at` | `Boolean` | Penanda apakah `tanggal` diisi dari kolom fallback `created_at` *(seluruh baris saat ini `false`)* |
| `panjang_artikel` | `Int64` | Panjang isi artikel dalam jumlah karakter |
| `bulan` | `Date` | Awal bulan dari `tanggal` untuk pengelompokan bulanan |
| `jumlah_kata` | `UInt32` | Jumlah kata pada isi artikel (dipakai untuk median/rata-rata kedalaman dan estimasi waktu baca) |
