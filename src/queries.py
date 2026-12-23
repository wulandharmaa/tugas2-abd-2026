"""Pipeline data dan kueri dashboard berita.

Jalankan `python -m src.queries` untuk mengunduh, membersihkan, dan mengolah data.
"""
import json
import shutil
import time
from pathlib import Path

import duckdb
import polars as pl
import streamlit as st

# ---------- Pipeline data ----------
CSV = Path("data/data.csv")
WAJIB = {"id", "source", "title", "url", "content", "summary", "date", "created_at"}


def unduh():
    """Mengunduh dataset dari Kaggle jika data/data.csv belum ada."""
    if CSV.exists():
        return
    import kagglehub

    folder = Path(kagglehub.dataset_download("iqbalmaulana/indonesian-news-dataset"))
    daftar = list(folder.rglob("*.csv"))
    if not daftar:
        raise SystemExit(f"Tidak ada file CSV di {folder}")
    CSV.parent.mkdir(exist_ok=True)
    shutil.copy(max(daftar, key=lambda f: f.stat().st_size), CSV)


def log(pesan):
    print(f"[{time.strftime('%H:%M:%S')}] {pesan}")


def ekstrak(con):
    if not CSV.exists():
        raise SystemExit("data/data.csv tidak ada. Unduh dari Kaggle dulu.")
    con.sql("""
        CREATE TABLE mentah AS
        SELECT * FROM read_csv('data/data.csv', header=true,
                               all_varchar=true, max_line_size=20000000)
    """)


def validasi(con):
    kurang = WAJIB - set(con.table("mentah").columns)
    if kurang:
        raise SystemExit(f"Kolom tidak ditemukan: {sorted(kurang)}")


def bersihkan(con):
    con.sql(r"""
    CREATE MACRO baca_tanggal(t) AS COALESCE(
        TRY_CAST(substr(trim(t), 1, 19) AS TIMESTAMP),
        try_strptime(trim(t), ['%d/%m/%Y %H:%M:%S', '%d/%m/%Y %H:%M',
                               '%d-%m-%Y %H:%M:%S', '%d/%m/%Y']),
        try_strptime(substr(trim(t), 1, 25), '%a, %d %b %Y %H:%M:%S')
    )
""")
    con.sql("""
    CREATE TABLE berita AS
    SELECT id, source, title, url, content, summary,
           COALESCE(baca_tanggal(date), baca_tanggal(created_at)) AS tanggal,
           baca_tanggal(date) IS NULL AS tanggal_dari_created_at,
           length(content) AS panjang_artikel
    FROM mentah
    WHERE title IS NOT NULL AND content IS NOT NULL
      AND source IN ('kumparan', 'okezone', 'cnbcindonesia', 'suara',
                     'tempo', 'cnnindonesia', 'jawapos')
    QUALIFY row_number() OVER (PARTITION BY coalesce(url, id)) = 1
    """)


def transformasi(con) -> pl.DataFrame:
    return con.table("berita").pl().with_columns(
        pl.col("tanggal").dt.truncate("1mo").dt.date().alias("bulan"),
        pl.col("content").str.count_matches(r"\S+").alias("jumlah_kata"),
    ).sort("tanggal")


def agregat(df: pl.DataFrame) -> pl.DataFrame:
    """Ringkasan harian per portal, dengan rata-rata bergerak 7 hari."""
    return (
        df.group_by("source", pl.col("tanggal").dt.date().alias("hari"))
        .agg(pl.len().alias("jumlah"),
             pl.col("jumlah_kata").mean().round(1).alias("rata_kata"))
        .sort("source", "hari")
        .with_columns(
            pl.col("jumlah")
            .rolling_mean_by("hari", window_size="7d")
            .over("source").round(2).alias("ma_7_hari"))
    )


def jalankan_pipeline():
    con = duckdb.connect()
    log("1/6 Ekstrak CSV")
    ekstrak(con)
    log("2/6 Validasi skema")
    validasi(con)
    log("3/6 Pembersihan")
    bersihkan(con)
    log("4/6 Transformasi (Polars)")
    df = transformasi(con)
    log("5/6 Simpan Parquet")
    df.write_parquet("data/berita.parquet", compression="zstd")
    agregat(df).write_parquet("data/agregat_harian.parquet")
    log("6/6 Laporan kualitas data")
    mentah = con.sql("SELECT COUNT(*) FROM mentah").fetchall()[0][0]
    laporan = {
        "baris_mentah": mentah,
        "baris_bersih": df.height,
        "baris_dibuang": mentah - df.height,
        "tanggal_awal": str(df["tanggal"].min()),
        "tanggal_akhir": str(df["tanggal"].max()),
        "tanpa_tanggal": df["tanggal"].null_count(),
        "per_portal": dict(df.group_by("source").len().sort("len", descending=True).rows()),
        "ukuran_csv_mb": round(CSV.stat().st_size / 1024**2, 1),
        "ukuran_parquet_mb": round(Path("data/berita.parquet").stat().st_size / 1024**2, 1),
    }
    Path("data/laporan_kualitas.json").write_text(json.dumps(laporan, indent=2))
    print(json.dumps(laporan, indent=2))


# ---------- Kueri dashboard ----------
DATA = "data/berita.parquet"


def _jalankan(sql: str, params: list | None = None) -> pl.DataFrame:
    with duckdb.connect() as con:
        return con.sql(sql, params=params or []).pl()


def _filter(mulai, selesai, portal: tuple, kata: str) -> tuple[str, list]:
    """Menyusun klausa WHERE berparameter. Nilai kosong berarti tanpa filter."""
    syarat, params = ["TRUE"], [DATA]
    if mulai:
        syarat.append("CAST(tanggal AS DATE) >= ?")
        params.append(mulai)
    if selesai:
        syarat.append("CAST(tanggal AS DATE) <= ?")
        params.append(selesai)
    if portal:
        syarat.append(f"source IN ({', '.join('?' * len(portal))})")
        params.extend(portal)
    if kata:
        syarat.append("contains(lower(title || ' ' || content), lower(?))")
        params.append(kata)
    return "FROM read_parquet(?) WHERE " + " AND ".join(syarat), params


@st.cache_data
def daftar_portal() -> list[str]:
    df = _jalankan(
        "SELECT DISTINCT source FROM read_parquet(?) "
        "WHERE source IS NOT NULL ORDER BY 1", [DATA])
    return df["source"].to_list()


@st.cache_data
def rentang_tanggal() -> tuple:
    df = _jalankan(
        "SELECT CAST(MIN(tanggal) AS DATE) AS awal, "
        "CAST(MAX(tanggal) AS DATE) AS akhir FROM read_parquet(?)", [DATA])
    return df.row(0)


@st.cache_data
def rentang_aktif() -> tuple:
    """Rentang tanggal utama (mengecualikan pencilan arsip terisolasi)."""
    df = _jalankan(
        "WITH harian AS ("
        "  SELECT CAST(tanggal AS DATE) AS hari, COUNT(*) AS n "
        "  FROM read_parquet(?) WHERE tanggal IS NOT NULL GROUP BY 1"
        "), aktif AS ("
        "  SELECT hari FROM harian WHERE n >= 5"
        ") "
        "SELECT MIN(hari) AS awal, MAX(hari) AS akhir FROM aktif", [DATA])
    row = df.row(0)
    if row[0] is None or row[1] is None:
        return rentang_tanggal()
    return row


@st.cache_data
def ringkasan(mulai=None, selesai=None, portal=(), kata="") -> dict:
    dari, p = _filter(mulai, selesai, portal, kata)
    dasar = _jalankan(
        "SELECT COUNT(*) AS artikel, "
        "COUNT(DISTINCT source) AS portal, "
        "ROUND(AVG(panjang_artikel)) AS rata_panjang, "
        "ROUND(AVG(jumlah_kata)) AS rata_kata, "
        "ROUND(MEDIAN(jumlah_kata)) AS median_kata, "
        "COALESCE(SUM(jumlah_kata), 0) AS total_kata, "
        f"COUNT(DISTINCT CAST(tanggal AS DATE)) AS hari_aktif {dari}", p
    ).row(0, named=True)
    puncak = _jalankan(
        f"SELECT CAST(tanggal AS DATE) AS puncak_hari, COUNT(*) AS puncak_jumlah "
        f"{dari} AND tanggal IS NOT NULL GROUP BY 1 ORDER BY 2 DESC LIMIT 1", p
    )
    if puncak.height > 0:
        row_p = puncak.row(0, named=True)
        dasar["puncak_hari"] = row_p["puncak_hari"]
        dasar["puncak_jumlah"] = row_p["puncak_jumlah"]
    else:
        dasar["puncak_hari"] = None
        dasar["puncak_jumlah"] = 0
    return dasar


@st.cache_data
def tren_harian(mulai=None, selesai=None, portal=(), kata="") -> pl.DataFrame:
    dari, p = _filter(mulai, selesai, portal, kata)
    return _jalankan(
        f"SELECT CAST(tanggal AS DATE) AS hari, COUNT(*) AS jumlah {dari} "
        "AND tanggal IS NOT NULL GROUP BY 1 ORDER BY 1", p)


@st.cache_data
def tren_harian_portal(mulai=None, selesai=None, portal=(), kata="") -> pl.DataFrame:
    dari, p = _filter(mulai, selesai, portal, kata)
    return _jalankan(
        f"SELECT CAST(tanggal AS DATE) AS hari, source, COUNT(*) AS jumlah {dari} "
        "AND tanggal IS NOT NULL GROUP BY 1, 2 ORDER BY 1, 2", p)


@st.cache_data
def heatmap_waktu(mulai=None, selesai=None, portal=(), kata="") -> pl.DataFrame:
    dari, p = _filter(mulai, selesai, portal, kata)
    return _jalankan(
        "SELECT isodow(tanggal) AS hari_ke, "
        "hour(tanggal) AS jam, "
        f"COUNT(*) AS jumlah {dari} "
        "AND tanggal IS NOT NULL GROUP BY 1, 2 ORDER BY 1, 2", p)


@st.cache_data
def per_portal(mulai=None, selesai=None, portal=(), kata="") -> pl.DataFrame:
    dari, p = _filter(mulai, selesai, portal, kata)
    return _jalankan(
        "SELECT source, COUNT(*) AS jumlah, "
        "ROUND(AVG(panjang_artikel)) AS rata_panjang, "
        "ROUND(AVG(jumlah_kata)) AS rata_kata, "
        "ROUND(MEDIAN(jumlah_kata)) AS median_kata, "
        "MIN(CAST(tanggal AS DATE)) AS mulai_data, "
        "MAX(CAST(tanggal AS DATE)) AS akhir_data, "
        f"COUNT(DISTINCT CAST(tanggal AS DATE)) AS hari_aktif {dari} "
        "GROUP BY 1 ORDER BY 2 DESC", p)


@st.cache_data
def statistik_kata_portal(mulai=None, selesai=None, portal=(), kata="") -> pl.DataFrame:
    """Ringkasan kuartil jumlah kata per portal untuk box plot ringan."""
    dari, p = _filter(mulai, selesai, portal, kata)
    return _jalankan(
        "SELECT source, "
        "QUANTILE_CONT(jumlah_kata, 0.05) AS p05, "
        "QUANTILE_CONT(jumlah_kata, 0.25) AS q1, "
        "QUANTILE_CONT(jumlah_kata, 0.50) AS median, "
        "QUANTILE_CONT(jumlah_kata, 0.75) AS q3, "
        "QUANTILE_CONT(jumlah_kata, 0.95) AS p95, "
        "ROUND(AVG(jumlah_kata), 1) AS mean, "
        f"COUNT(*) AS jumlah {dari} "
        "GROUP BY 1 ORDER BY median DESC", p)


@st.cache_data
def kata_kunci_judul(
    mulai=None, selesai=None, portal=(), kata="", top_n: int = 15
) -> pl.DataFrame:
    """Frekuensi kata kunci teratas pada judul berita terfilter."""
    from collections import Counter
    import re

    stopwords = {
        "yang", "dan", "di", "ke", "dari", "ini", "itu", "untuk", "dengan",
        "pada", "adalah", "akan", "tidak", "bisa", "juga", "dalam", "ada",
        "oleh", "atau", "saat", "sudah", "lebih", "jadi", "karena", "tak",
        "bukan", "masih", "lagi", "seperti", "hanya", "antara", "sebuah",
        "para", "tahun", "hari", "baru", "kali", "soal", "usai", "kata",
        "bikin", "simak", "cek", "apa", "siapa", "bagaimana", "cara",
        "begini", "fakta", "berikut", "tapi", "namun", "kalau",
        "jika", "agar", "tanpa", "hingga", "sampai", "setelah", "sebelum",
        "selama", "sejak", "tersebut", "bila", "bahwa", "saja", "dapat",
        "harus", "minta", "sebut", "ungkap", "nilai", "mulai", "masuk",
        "keluar", "naik", "turun", "banyak", "semua", "punya", "makan",
        "orang", "dunia", "indonesia", "jakarta", "kota", "daerah", "lain",
        "satu", "dua", "tiga", "empat", "lima", "minggu", "bulan", "waktu",
        "the", "of", "in", "to", "for", "and", "on", "with", "at", "by",
        "vs", "video", "foto", "infografis", "berita", "update",
        "daftar", "lengkap", "terbaru", "langsung", "resmi", "jelang",
        "momen", "alasan", "nasib", "kini", "tetap",
        "paling", "tinggi", "besar", "kecil", "dekat", "jauh", "cepat",
        "ramai", "heboh", "viral", "seru", "wajib", "tahu", "lihat",
        "perlu", "bakal", "ingin", "mau", "suka", "ikut", "ajak",
        "beri", "buat", "pakai", "cari", "beli", "jual", "bayar", "buka",
        "tutup", "lalu", "nanti", "besok", "kemarin", "malam", "pagi",
        "siang", "sore", "awal", "akhir", "tengah", "atas", "bawah",
        "depan", "belakang", "sendiri", "bersama", "seluruh", "tiap",
        "serta", "maupun", "walaupun", "meski", "sebab", "maka", "pun",
        "kok", "sih", "yuk", "nah", "dong", "loh", "ya", "ok", "yg",
    }
    if kata:
        stopwords.update(re.findall(r"[a-z]{3,}", kata.lower()))

    dari, p = _filter(mulai, selesai, portal, kata)
    df = _jalankan(f"SELECT title {dari} LIMIT 40000", p)
    if df.height == 0:
        return pl.DataFrame({"kata": [], "jumlah": []})

    penghitung: Counter[str] = Counter()
    pola = re.compile(r"[a-zA-Z]{4,}")
    for judul in df["title"].to_list():
        if not judul:
            continue
        unik = {w.lower() for w in pola.findall(judul)}
        for w in unik:
            if w not in stopwords:
                penghitung[w] += 1

    teratas = penghitung.most_common(top_n)
    if not teratas:
        return pl.DataFrame({"kata": [], "jumlah": []})
    return pl.DataFrame(
        {"kata": [k for k, _ in teratas], "jumlah": [v for _, v in teratas]}
    )


@st.cache_data
def artikel_terbaru(
    mulai=None, selesai=None, portal=(), kata="", n=100, urut="terbaru"
) -> pl.DataFrame:
    order_map = {
        "terbaru": "tanggal DESC NULLS LAST",
        "terlama": "tanggal ASC NULLS LAST",
        "terpanjang": "jumlah_kata DESC NULLS LAST",
        "terpendek": "jumlah_kata ASC NULLS LAST",
    }
    order_sql = order_map.get(urut, "tanggal DESC NULLS LAST")
    dari, p = _filter(mulai, selesai, portal, kata)
    return _jalankan(
        "SELECT tanggal, source, title, summary, jumlah_kata, panjang_artikel, url "
        f"{dari} ORDER BY {order_sql} LIMIT ?", p + [n])


@st.cache_data
def audit_kualitas() -> dict:
    """Membaca laporan kualitas pipeline dan ringkasan anomali aktual."""
    laporan_path = Path("data/laporan_kualitas.json")
    laporan = {}
    if laporan_path.exists():
        laporan = json.loads(laporan_path.read_text(encoding="utf-8"))

    detail_null = _jalankan(
        "SELECT COUNT(*) AS total, "
        "SUM(CASE WHEN summary IS NULL OR trim(summary) = '' THEN 1 ELSE 0 END) AS summary_kosong, "
        "SUM(CASE WHEN tanggal_dari_created_at THEN 1 ELSE 0 END) AS fallback_tanggal, "
        "SUM(CASE WHEN EXTRACT(YEAR FROM tanggal) < 2023 THEN 1 ELSE 0 END) AS pra_2023 "
        "FROM read_parquet(?)", [DATA]
    ).row(0, named=True)

    pencilan = _jalankan(
        "SELECT tanggal, source, title, url FROM read_parquet(?) "
        "WHERE EXTRACT(YEAR FROM tanggal) < 2023 ORDER BY tanggal LIMIT 10", [DATA]
    )

    per_portal_audit = _jalankan(
        "SELECT source, COUNT(*) AS artikel, "
        "SUM(CASE WHEN summary IS NULL OR trim(summary) = '' THEN 1 ELSE 0 END) AS summary_kosong, "
        "MIN(CAST(tanggal AS DATE)) AS tanggal_awal, "
        "MAX(CAST(tanggal AS DATE)) AS tanggal_akhir, "
        "COUNT(DISTINCT CAST(tanggal AS DATE)) AS hari_aktif "
        "FROM read_parquet(?) GROUP BY 1 ORDER BY artikel DESC", [DATA]
    )

    return {
        "laporan": laporan,
        "detail": detail_null,
        "pencilan": pencilan,
        "per_portal": per_portal_audit,
    }


if __name__ == "__main__":
    unduh()
    jalankan_pipeline()
    print("Portal :", daftar_portal())
    print("Rentang:", rentang_tanggal())
    print("KPI    :", ringkasan())
