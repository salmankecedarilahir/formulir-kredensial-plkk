#!/usr/bin/env bash
# Restore backup PostgreSQL PLKK ke database BARU (tidak pernah menimpa/mengganti database yang sedang dipakai).
#
#   restore-postgres.sh <berkas.dump> <nama_database_baru>
#
# - Memverifikasi SHA-256 (bila ada <berkas>.sha256) dan uji baca sebelum apa pun dibuat.
# - Menolak bila database tujuan sudah ada. Restore dalam satu transaksi: gagal di tengah = database baru tidak terbentuk utuh,
#   lalu dihapus HANYA oleh skrip ini (database yang baru saja dibuatnya sendiri).
# - Sesudahnya menghitung jumlah baris tiap tabel dan membandingkannya dengan <berkas>.baris.txt (dibuat backup-postgres.sh).
#   Gagal-tertutup: hitungan kosong -> exit 3; jumlah berbeda -> exit 4 (database baru dibiarkan untuk diperiksa, jangan dipakai).
# - Pergantian database aktif (cutover) SENGAJA tidak dilakukan skrip ini: lihat docs/DEPLOY-VPS.md (langkah manual).
#
# Variabel: PLKK_DB_OWNER (plkk)  PG_RESTORE / PSQL / CREATEDB (path biner bila tidak ada di PATH)
set -euo pipefail
umask 077

[ "$#" -eq 2 ] || { echo "Pemakaian: $0 <berkas.dump> <nama_database_baru>" >&2; exit 2; }
BERKAS="$1"
DB_BARU="$2"
PEMILIK="${PLKK_DB_OWNER:-plkk}"
PG_RESTORE="${PG_RESTORE:-pg_restore}"
PSQL="${PSQL:-psql}"
SQL_BARIS="$(cd "$(dirname "${BASH_SOURCE[0]}")/../sql" && pwd)/jumlah-baris.sql"

[[ "$DB_BARU" =~ ^[A-Za-z0-9_]+$ ]] || { echo "Nama database baru tidak valid (hanya huruf, angka, garis bawah)." >&2; exit 2; }
[[ "$PEMILIK" =~ ^[A-Za-z0-9_]+$ ]] || { echo "PLKK_DB_OWNER tidak valid." >&2; exit 2; }
[ -f "$BERKAS" ] || { echo "Berkas backup tidak ada: $BERKAS" >&2; exit 2; }

if [ -f "$BERKAS.sha256" ]; then
  ( cd "$(dirname "$BERKAS")" && sha256sum --check --status "$(basename "$BERKAS").sha256" ) \
    || { echo "SHA-256 backup TIDAK cocok: berkas rusak atau diubah. Dihentikan." >&2; exit 1; }
  echo "SHA-256 cocok."
else
  echo "PERINGATAN: tidak ada $BERKAS.sha256; integritas hanya diperiksa lewat uji baca." >&2
fi
"$PG_RESTORE" --list "$BERKAS" >/dev/null || { echo "Backup tidak terbaca." >&2; exit 1; }

ada="$("$PSQL" -X -A -t -d postgres -c "SELECT 1 FROM pg_database WHERE datname = '$DB_BARU'")"
[ -z "$ada" ] || { echo "Database '$DB_BARU' sudah ada. Skrip ini tidak menimpa database. Pilih nama lain." >&2; exit 1; }

"$PSQL" -X -v ON_ERROR_STOP=1 -d postgres -c "CREATE DATABASE \"$DB_BARU\" OWNER \"$PEMILIK\" TEMPLATE template0 ENCODING 'UTF8'"
if ! "$PG_RESTORE" --exit-on-error --single-transaction --no-owner --no-privileges --role="$PEMILIK" --dbname="$DB_BARU" "$BERKAS"; then
  echo "Restore GAGAL. Menghapus database baru '$DB_BARU' yang dibuat skrip ini (database lain tidak disentuh)." >&2
  "$PSQL" -X -d postgres -c "DROP DATABASE IF EXISTS \"$DB_BARU\""
  exit 1
fi

echo "RESTORE OK ke database '$DB_BARU'. Jumlah baris per tabel:"
HASIL="$BERKAS.restore-$DB_BARU.baris.txt"
"$PSQL" -X -A -t -q -v ON_ERROR_STOP=1 --dbname="$DB_BARU" -f "$SQL_BARIS" > "$HASIL"
echo "  tabel: $(wc -l < "$HASIL")"
# Gagal-tertutup: hitungan kosong atau berbeda TIDAK pernah dilaporkan sebagai cocok. Database baru dibiarkan untuk diperiksa.
[ -s "$HASIL" ] || { echo "Jumlah baris hasil restore tidak dapat dihitung (kosong). Integritas BELUM terbukti." >&2; exit 3; }
if [ ! -s "$BERKAS.baris.txt" ]; then
  echo "PERINGATAN: tidak ada $BERKAS.baris.txt (jumlah baris saat backup); bandingkan manual dengan sumber." >&2
elif diff -q "$BERKAS.baris.txt" "$HASIL" >/dev/null; then
  echo "  jumlah baris SAMA dengan saat backup dibuat ($(wc -l < "$HASIL") tabel)."
else
  echo "  JUMLAH BARIS BERBEDA dari saat backup. Selisih (kiri = backup, kanan = hasil restore):" >&2
  diff "$BERKAS.baris.txt" "$HASIL" >&2 || true
  echo "Database '$DB_BARU' dibiarkan untuk diperiksa; JANGAN dipakai sebelum selisih dijelaskan." >&2
  exit 4
fi
