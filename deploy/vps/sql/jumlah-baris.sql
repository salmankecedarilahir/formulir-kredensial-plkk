-- Jumlah baris EKSAK setiap tabel di schema public (untuk membandingkan database sebelum dump dan sesudah restore).
-- Baca-saja. Jalankan: psql -X -A -t -v ON_ERROR_STOP=1 -d <database> -f jumlah-baris.sql   -> baris "nama_tabel|jumlah"
-- Memakai \gexec milik psql (tanpa query_to_xml, yang membutuhkan PostgreSQL dengan libxml).
-- Bandingkan hanya saat aplikasi berhenti (selama berjalan, jumlah dapat berubah di antara dua pengukuran).
SELECT format('SELECT %L || ''|'' || count(*) FROM %I.%I', table_name, table_schema, table_name)
FROM information_schema.tables
WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
ORDER BY table_name
\gexec
