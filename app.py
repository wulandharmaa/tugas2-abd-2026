from __future__ import annotations

from pathlib import Path

import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from src import queries

st.set_page_config(
    page_title="Dashboard Analitik Berita Indonesia",
    page_icon="",
    layout="wide",
    initial_sidebar_state="expanded",
)

DATA_PATH = Path(queries.DATA)

HARI_MAP = {
    1: "Senin",
    2: "Selasa",
    3: "Rabu",
    4: "Kamis",
    5: "Jumat",
    6: "Sabtu",
    7: "Minggu",
}


def format_compact(value: float | int) -> str:
    abs_val = abs(value)
    if abs_val >= 1_000_000_000:
        return f"{value / 1_000_000_000:.2f}B"
    if abs_val >= 1_000_000:
        return f"{value / 1_000_000:.2f}M"
    if abs_val >= 1_000:
        return f"{value / 1_000:.1f}K"
    return f"{value:,.0f}"


def main() -> None:
    st.title(" Dashboard Analitik Berita Indonesia")
    st.caption("Frontend Streamlit & Visualisasi Plotly — Tugas 2 Analisis Big Data")

    if not DATA_PATH.exists():
        st.warning(
            f"File `{DATA_PATH}` belum ditemukan. Jalankan pipeline (`python -m src.queries`) "
            "atau upload `data/berita.parquet` ke HuggingFace Spaces / folder `data/`."
        )
        return

    # --- Sidebar Filters ---
    st.sidebar.header(" Filter Berita")

    portals = queries.daftar_portal()
    selected_portals = st.sidebar.multiselect(
        "Portal Berita",
        options=portals,
        default=portals,
    )
    portal_tuple = tuple(selected_portals)

    min_tgl, max_tgl = queries.rentang_tanggal()
    aktif_awal, aktif_akhir = queries.rentang_aktif()
    use_active = st.sidebar.checkbox("Gunakan rentang aktif (tanpa pencilan)", value=True)

    default_start = aktif_awal if (use_active and aktif_awal) else min_tgl
    default_end = aktif_akhir if (use_active and aktif_akhir) else max_tgl

    date_range = None
    if min_tgl and max_tgl:
        date_range = st.sidebar.date_input(
            "Rentang Tanggal",
            value=(default_start, default_end),
            min_value=min_tgl,
            max_value=max_tgl,
        )

    mulai, selesai = None, None
    if isinstance(date_range, tuple) and len(date_range) == 2:
        mulai, selesai = date_range

    kata = st.sidebar.text_input("Cari kata kunci (judul / isi)", value="").strip()

    # --- KPI Summary ---
    kpi = queries.ringkasan(mulai=mulai, selesai=selesai, portal=portal_tuple, kata=kata)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total Artikel", format_compact(kpi.get("artikel", 0)))
    c2.metric("Portal Aktif", format_compact(kpi.get("portal", 0)))
    c3.metric("Rata-rata Kata", f"{kpi.get('rata_kata') or 0:,.0f}")
    c4.metric("Total Kata", format_compact(kpi.get("total_kata", 0)))

    # --- 4 Tab Dashboard ---
    tab1, tab2, tab3, tab4 = st.tabs(
        [
            " Tren & Heatmap",
            " Performa Portal",
            " Panjang Artikel & Kata Kunci",
            " Daftar Berita & Audit",
        ]
    )

    with tab1:
        df_tren = queries.tren_harian(mulai=mulai, selesai=selesai, portal=portal_tuple, kata=kata)
        if df_tren.height > 0:
            pdf_tren = df_tren.to_pandas()
            fig_tren = px.line(
                pdf_tren,
                x="hari",
                y="jumlah",
                title="Tren Publikasi Harian",
                labels={"hari": "Tanggal", "jumlah": "Jumlah Artikel"},
            )
            st.plotly_chart(fig_tren, use_container_width=True)
        else:
            st.info("Tidak ada data tren untuk filter ini.")

        df_hm = queries.heatmap_waktu(mulai=mulai, selesai=selesai, portal=portal_tuple, kata=kata)
        if df_hm.height > 0:
            pdf_hm = df_hm.to_pandas()
            pdf_hm["hari_nama"] = pdf_hm["hari_ke"].map(HARI_MAP)
            pivot_hm = pdf_hm.pivot(
                index="hari_nama", columns="jam", values="jumlah"
            ).fillna(0)
            fig_hm = go.Figure(
                data=go.Heatmap(
                    z=pivot_hm.values,
                    x=[f"{int(j):02d}:00" for j in pivot_hm.columns],
                    y=list(pivot_hm.index),
                    colorscale="Blues",
                )
            )
            fig_hm.update_layout(title="Heatmap Jam Publikasi per Hari")
            st.plotly_chart(fig_hm, use_container_width=True)

    with tab2:
        df_portal = queries.per_portal(mulai=mulai, selesai=selesai, portal=portal_tuple, kata=kata)
        if df_portal.height > 0:
            pdf_portal = df_portal.to_pandas()
            fig_bar = px.bar(
                pdf_portal,
                x="jumlah",
                y="source",
                orientation="h",
                title="Jumlah Artikel per Portal",
                labels={"jumlah": "Jumlah Artikel", "source": "Portal"},
            )
            st.plotly_chart(fig_bar, use_container_width=True)
            st.dataframe(pdf_portal, use_container_width=True)
        else:
            st.info("Tidak ada data portal untuk filter ini.")

    with tab3:
        col_a, col_b = st.columns(2)
        with col_a:
            df_stat = queries.statistik_kata_portal(
                mulai=mulai, selesai=selesai, portal=portal_tuple, kata=kata
            )
            if df_stat.height > 0:
                pdf_stat = df_stat.to_pandas()
                fig_med = px.bar(
                    pdf_stat,
                    x="source",
                    y="median",
                    title="Median Jumlah Kata per Portal",
                    labels={"source": "Portal", "median": "Median Kata"},
                )
                st.plotly_chart(fig_med, use_container_width=True)
        with col_b:
            df_kw = queries.kata_kunci_judul(
                mulai=mulai, selesai=selesai, portal=portal_tuple, kata=kata, top_n=15
            )
            if df_kw.height > 0:
                fig_kw = px.bar(
                    df_kw.to_pandas(),
                    x="jumlah",
                    y="kata",
                    orientation="h",
                    title="Top 15 Kata Kunci Judul",
                    labels={"jumlah": "Frekuensi", "kata": "Kata Kunci"},
                )
                st.plotly_chart(fig_kw, use_container_width=True)

    with tab4:
        urut = st.selectbox(
            "Urutkan artikel",
            options=["terbaru", "terlama", "terpanjang", "terpendek"],
            index=0,
        )
        n_rows = st.slider("Jumlah baris", min_value=25, max_value=300, value=100, step=25)
        df_art = queries.artikel_terbaru(
            mulai=mulai, selesai=selesai, portal=portal_tuple, kata=kata, n=n_rows, urut=urut
        )
        pdf_art = df_art.to_pandas()
        st.dataframe(pdf_art, use_container_width=True, height=380)
        st.download_button(
            "Unduh CSV Berita",
            data=pdf_art.to_csv(index=False).encode("utf-8"),
            file_name="berita_terfilter.csv",
            mime="text/csv",
        )

        with st.expander("Audit Kualitas Data"):
            audit = queries.audit_kualitas()
            st.json(audit.get("detail", {}))


if __name__ == "__main__":
    main()
