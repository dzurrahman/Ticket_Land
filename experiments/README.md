# Eksperimen beban Ticket_Land

Direktori ini adalah artefak eksperimen untuk branch `experiment/load-eval`, terpisah dari PR perbaikan konkurensi.

## Lingkungan

- VPS: 4 vCPU Intel Xeon E5-2690 v4, RAM 7,8 GiB, Ubuntu 20.04.6
- PHP 8.6.1 (CLI dan FPM, OPcache aktif)
- Nginx 1.18.0 (2 worker) dan PHP-FPM 8 worker statis
- MySQL 8.0.42 InnoDB, `innodb_buffer_pool_size` 2 GiB, `max_connections` 1000, isolasi `REPEATABLE-READ`
- Basis data terpisah `db_ticketland_exp`; host VPS juga menjalankan layanan lain
- Klien beban: Python 3.8.10 dengan modul `requests` dan thread

## Berkas

- `harness.py`: reset basis data, penulisan `.env`, helper HTTP, ringkasan persentil
- `e1_flash_sale.py`: eksperimen flash sale, mode `reservation` lawan `optimistic`
- `e2_email.py`: eksperimen email sinkron lawan antrean `email_outbox`
- `e3_cache.py`: eksperimen cache katalog mati lawan hidup
- `results/*.json`: hasil mentah tiga putaran per perlakuan

## Catatan

Jalankan skrip di VPS pada branch `experiment/load-eval` setelah PHP 8.6, Nginx, PHP-FPM, dan basis data uji disiapkan; path di skrip mengacu ke `/opt/ticketland-exp`. Hasil pada `results/` adalah data mentah yang menjadi dasar tabel eksperimen pada draf jurnal.
