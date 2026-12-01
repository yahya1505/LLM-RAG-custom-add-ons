# Optimasi Persediaan Tekstil dengan AI | Odoo 18 Community

**Status pengembangan** · Prototipe beta untuk skripsi Richard Yahya

Berapa kilogram benang perlu dipesan untuk memenuhi kebutuhan produksi tanpa melampaui batas stok gudang? Custom add-on `textile_replenishment` membantu pengguna Odoo membandingkan alternatif pemesanan berdasarkan stok awal, kebutuhan komponen dari pesanan produksi, dan penerimaan terjadwal. Pengguna dapat melihat proyeksi stok, menelusuri peringatan kekurangan, dan meminta penjelasan AI dalam bahasa Indonesia.

## Fitur prototipe

| Fitur | Cara kerja |
| --- | --- |
| Simulasi pemesanan | Memproyeksikan stok harian serta membandingkan kekurangan, stok puncak, dan estimasi biaya antaralternatif. |
| Rekomendasi pemesanan | Memilih alternatif dengan estimasi biaya terendah di antara pilihan yang memenuhi kebutuhan dan batas stok. |
| Dashboard persediaan | Menampilkan kebutuhan produksi, penerimaan terjadwal, dan proyeksi stok akhir. Titik peringatan kekurangan dapat diklik untuk membuka detail. |
| Tanya AI Persediaan | Menerima pertanyaan tentang simulasi dan peringatan. Qwen melalui Ollama menggunakan hasil perhitungan serta cuplikan SOP yang relevan untuk menjelaskan kondisi dan menyarankan tindak lanjut. |

## Cara kerja

1. **Odoo ORM** membaca stok fisik, kebutuhan komponen dari *Manufacturing Orders* yang terbuka, dan penerimaan terjadwal untuk bahan baku dan gudang yang dipilih.
2. **Python** menghitung proyeksi serta memilih alternatif berdasarkan kendala stok dan biaya. **Odoo Owl** dan **Chart.js** menampilkan hasil dan peringatan.
3. Saat pengguna meminta penjelasan, add-on mencari cuplikan dalam `data/inventory_sop.json` dengan pencocokan kata kunci. Fakta dari simulasi dan cuplikan SOP dikirim ke model lokal `qwen2.5:3b` melalui Ollama.
4. Pengguna meninjau rekomendasi dan memutuskan apakah perlu membuat transaksi pembelian di Odoo.

## Instalasi lokal

1. Siapkan database uji **Odoo 18 Community**. Add-on menggunakan modul `web`, `stock` (Inventory), dan `mrp` (Manufacturing).
2. Salin folder `textile_replenishment/` beserta isinya ke direktori custom add-ons, misalnya `addons_custom/`. Pastikan direktori induknya terdaftar di `addons_path` pada konfigurasi Odoo.
3. Restart Odoo. Aktifkan *Developer Mode*, buka **Apps → Update Apps List**, lalu cari **Simulasi Persediaan Tekstil**. Pilih **Activate** untuk instalasi pertama atau **Upgrade** untuk memperbarui modul.
4. Buka **Simulasi Persediaan Tekstil**. Pilih produk dan gudang uji, atur tanggal mulai serta batas stok, lalu klik **Jalankan Simulasi**.

Untuk fitur AI, jalankan Ollama di mesin yang sama dengan server Odoo dan unduh model berikut.

```bash
ollama pull qwen2.5:3b
```

Kode menggunakan endpoint lokal `http://127.0.0.1:11434/api/chat`. Simulasi dan dashboard dapat digunakan tanpa Ollama.

## Contoh hasil demo

Skenario sintetis menggunakan 50 kg stok awal, kebutuhan 40 kg, 55 kg, dan 35 kg selama tiga hari, serta batas stok 120 kg. Alternatif pemesanan diterima pada awal hari kedua. Contoh ini mengasumsikan tidak ada penerimaan terjadwal lain.

| Alternatif | Stok akhir hari 1–3 | Stok puncak | Estimasi biaya total |
| --- | --- | ---: | ---: |
| Pesan 80 kg | 10, 35, 0 kg | 90 kg | Rp829.500 |
| Pesan 100 kg | 10, 55, 20 kg | 110 kg | Rp1.033.500 |

Kedua alternatif memenuhi kebutuhan dan batas stok. Sistem merekomendasikan **80 kg**, dengan biaya simulasi **Rp204.000 lebih rendah** daripada alternatif 100 kg. Konfigurasi dan asumsi biaya dapat dilihat di `textile_replenishment/data/replenishment_demo.json`.

## Struktur kode

```text
textile_replenishment/
├── __manifest__.py
├── simulation.py
├── inventory_assistant.py
├── data/
├── security/
├── static/src/
├── views/
└── wizard/
```

## Cakupan penelitian

Beta saat ini mencakup keputusan pengisian kembali bahan baku pada **Inventory dan Manufacturing**. Pengembangan berikutnya mencakup integrasi **Sales**, skenario pemulihan produksi, dan evaluasi kualitas rekomendasi dengan kasus operasional perusahaan. Angka pada demo berasal dari simulasi sintetis.

## Referensi teknis

- [Dokumentasi aplikasi dan modul Odoo 18](https://www.odoo.com/documentation/18.0/id/applications/general/apps_modules.html)
- [Model Qwen2.5 3B di Ollama](https://ollama.com/library/qwen2.5:3b)
