"""Import master wilayah & faskes dari file Excel.

Contoh (dataset DKI Jakarta; mapping kolom default sudah dikonfirmasi):

  1) Periksa struktur file (tidak menyimpan apa pun):
       python manage.py import_faskes "data/raw/DKI JAKARTA.xlsx" --inspeksi \
           --contoh nama_wilayah --contoh kode_faskes_detil --contoh nama_faskes_detil

  2) Simulasi import (database tidak berubah):
       python manage.py import_faskes "data/raw/DKI JAKARTA.xlsx" --dry-run

  3) Import sungguhan: perintah yang sama tanpa --dry-run. Aman dijalankan
     ulang karena faskes di-upsert berdasarkan wilayah + kode faskes.

Untuk file dengan struktur lain, berikan --kolom-kode, --kolom-nama, dan
--kolom-wilayah atau --wilayah. Lihat apps/faskes/importers.py.
"""

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.faskes import importers
from apps.faskes.importers import ImportFaskesError, KolomMapping
from apps.faskes.xlsx_stream import huruf_kolom

MAKS_CONTOH = 20
JUMLAH_CONTOH_NILAI = 5


class Command(BaseCommand):
    help = (
        "Import master wilayah & faskes dari file Excel (.xlsx). File sumber hanya dibaca. "
        "Aman dijalankan ulang (upsert berdasarkan wilayah + kode faskes)."
    )

    def add_arguments(self, parser):
        parser.add_argument("path", help='Path file Excel, mis. "data/raw/DKI JAKARTA.xlsx"')
        parser.add_argument(
            "--inspeksi",
            action="store_true",
            help="Tampilkan sheet, kolom, jumlah baris, nilai kosong/unik, dan tipe data tanpa menyimpan apa pun.",
        )
        parser.add_argument(
            "--contoh",
            action="append",
            default=[],
            metavar="KOLOM",
            help="(Dengan --inspeksi) tampilkan nilai terbanyak untuk kolom ini. Bisa diulang. "
            "Hanya untuk kolom yang tidak berisi data pribadi.",
        )
        parser.add_argument("--sheet", help="Nama sheet (wajib bila file memiliki lebih dari satu sheet).")
        parser.add_argument("--baris-header", type=int, help="Nomor baris header (mulai 1). Default: dicari otomatis.")
        parser.add_argument(
            "--kolom-kode", default=importers.DEFAULT_KOLOM_KODE, help="Nama header kolom kode faskes."
        )
        parser.add_argument(
            "--kolom-nama", default=importers.DEFAULT_KOLOM_NAMA, help="Nama header kolom nama faskes."
        )
        parser.add_argument("--kolom-wilayah", help="Nama header kolom wilayah (jika wilayah ada di file).")
        parser.add_argument(
            "--wilayah",
            help='Nama wilayah untuk semua baris, mis. "DKI JAKARTA" (jika file tidak punya kolom wilayah).',
        )
        parser.add_argument(
            "--perbarui-nama",
            action="store_true",
            help="Izinkan nama faskes yang sudah ada di database diperbarui sesuai file.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Jalankan seluruh proses lalu batalkan; database tidak berubah.",
        )

    def handle(self, *args, **options):
        if options["baris_header"] is not None and options["baris_header"] < 1:
            raise CommandError("--baris-header harus bernilai 1 atau lebih.")
        try:
            if options["inspeksi"]:
                self.inspeksi(options)
            else:
                self.import_faskes(options)
        except ImportFaskesError as exc:
            raise CommandError(str(exc)) from exc

    def progres(self, jumlah):
        if self.verbosity >= 1:
            self.stdout.write(f"  ... {jumlah:,} baris dibaca".replace(",", "."))

    # ------------------------------------------------------------------
    # Import
    # ------------------------------------------------------------------

    def import_faskes(self, options):
        self.verbosity = options["verbosity"]
        mapping, wilayah_tetap = self.mapping_kolom(options)
        self.stdout.write(f"Membaca {options['path']} ...")

        ekstraksi = importers.baca_faskes(
            options["path"],
            mapping,
            sheet=options["sheet"],
            wilayah_tetap=wilayah_tetap,
            baris_header=options["baris_header"],
            progres=self.progres,
        )
        dedup = importers.deduplikasi(ekstraksi.records)
        self.laporan_ekstraksi(options["path"], mapping, wilayah_tetap, ekstraksi, dedup)

        if dedup.konflik:
            baris = [
                f"  {wilayah} / {kode}: " + "; ".join(f'"{r.nama}" (baris {r.baris})' for r in varian)
                for (wilayah, kode), varian in list(dedup.konflik.items())[:MAKS_CONTOH]
            ]
            raise CommandError(
                f"{len(dedup.konflik)} kode faskes memiliki lebih dari satu nama pada wilayah yang sama:\n"
                + "\n".join(baris)
                + "\nImport dibatalkan; tidak ada data yang disimpan."
            )
        if not dedup.unik:
            raise CommandError("Tidak ada data faskes valid untuk diimport.")

        with transaction.atomic():
            hasil = importers.simpan_faskes(dedup.unik, perbarui_nama=options["perbarui_nama"])
            if options["dry_run"]:
                transaction.set_rollback(True)

        self.stdout.write("")
        self.stdout.write(f"Wilayah baru               : {hasil.wilayah_baru}")
        self.stdout.write(f"Faskes baru                : {hasil.faskes_baru}")
        self.stdout.write(f"Faskes sudah ada (tetap)   : {hasil.faskes_tetap}")
        self.stdout.write(f"Faskes diperbarui namanya  : {hasil.faskes_diperbarui}")
        if options["dry_run"]:
            self.stdout.write(self.style.WARNING("DRY RUN: semua perubahan dibatalkan, database tidak berubah."))
        else:
            self.stdout.write(self.style.SUCCESS("Import master faskes selesai."))

    def mapping_kolom(self, options):
        kolom_kode, kolom_nama = options["kolom_kode"], options["kolom_nama"]
        kolom_wilayah, wilayah = options["kolom_wilayah"], options["wilayah"]

        if kolom_wilayah and wilayah is not None:
            raise CommandError("Gunakan salah satu: --kolom-wilayah atau --wilayah.")
        if not kolom_wilayah and wilayah is None:
            kolom_wilayah = importers.DEFAULT_KOLOM_WILAYAH
        if wilayah is not None and not importers.rapikan_teks(wilayah):
            raise CommandError("--wilayah tidak boleh kosong.")
        if not kolom_kode or not kolom_nama or not (kolom_wilayah or wilayah):
            raise CommandError(
                "Mapping kolom belum lengkap. Jalankan dulu dengan --inspeksi untuk melihat nama kolom, "
                "lalu berikan --kolom-kode, --kolom-nama, serta --kolom-wilayah atau --wilayah."
            )
        return KolomMapping(kode=kolom_kode, nama=kolom_nama, wilayah=kolom_wilayah or None), wilayah

    def laporan_ekstraksi(self, path, mapping, wilayah_tetap, ekstraksi, dedup):
        sumber_wilayah = f"kolom {mapping.wilayah!r}" if mapping.wilayah else f"tetap {wilayah_tetap!r}"
        self.stdout.write("")
        self.stdout.write(f"File                       : {path}")
        self.stdout.write(f"Sheet                      : {ekstraksi.sheet}")
        self.stdout.write(f"Baris header               : {ekstraksi.baris_header}")
        self.stdout.write(
            f"Kolom                      : kode={mapping.kode!r}, nama={mapping.nama!r}, wilayah={sumber_wilayah}"
        )
        self.stdout.write(f"Baris data (setelah header): {ekstraksi.jumlah_baris}")
        self.stdout.write(f"  - kosong (dilewati)      : {ekstraksi.baris_kosong}")
        self.stdout.write(f"  - tidak valid (dilewati) : {len(ekstraksi.tidak_valid)}")
        self.stdout.write(f"  - relevan/valid          : {len(ekstraksi.records)}")
        self.stdout.write(f"Sel dengan spasi dirapikan : {ekstraksi.whitespace_dirapikan}")
        self.stdout.write(f"Kode tersimpan sbg angka   : {ekstraksi.kode_numerik}")
        self.stdout.write(f"Duplikat identik dibuang   : {dedup.jumlah_duplikat}")
        self.stdout.write(f"  - beda kapitalisasi saja : {dedup.beda_kapitalisasi}")
        self.stdout.write(f"Faskes unik (wilayah+kode) : {len(dedup.unik)}")
        self.stdout.write(f"Konflik (kode, nama beda)  : {len(dedup.konflik)}")
        self.stdout.write(f"Nama dengan >1 kode (info) : {len(dedup.nama_banyak_kode)}")

        if ekstraksi.tidak_valid:
            self.stdout.write(self.style.WARNING("Baris tidak valid (tidak diimport):"))
            for nomor, alasan in ekstraksi.tidak_valid[:MAKS_CONTOH]:
                self.stdout.write(f"  baris {nomor}: {alasan}")
            if len(ekstraksi.tidak_valid) > MAKS_CONTOH:
                self.stdout.write(f"  ... dan {len(ekstraksi.tidak_valid) - MAKS_CONTOH} baris lain")
        if ekstraksi.kode_numerik:
            self.stdout.write(
                self.style.WARNING(
                    f"{ekstraksi.kode_numerik} sel kode faskes tersimpan sebagai angka di Excel; "
                    "angka 0 di depan (leading zero) mungkin sudah hilang dari file sumber."
                )
            )
        if dedup.nama_banyak_kode:
            self.stdout.write(
                self.style.WARNING("Nama faskes yang memiliki lebih dari satu kode (tetap diimport sebagai faskes terpisah):")
            )
            for (wilayah, nama), varian in list(dedup.nama_banyak_kode.items())[:MAKS_CONTOH]:
                self.stdout.write(f"  {wilayah} / {nama}: " + ", ".join(r.kode for r in varian))

    # ------------------------------------------------------------------
    # Inspeksi
    # ------------------------------------------------------------------

    def inspeksi(self, options):
        self.verbosity = options["verbosity"]
        path = options["path"]
        semua_sheet = importers.daftar_sheet(path)
        dipilih = [importers.pilih_sheet(semua_sheet, options["sheet"])] if options["sheet"] else semua_sheet

        self.stdout.write(f"File  : {path}")
        self.stdout.write(f"Sheet : {len(semua_sheet)} -> {semua_sheet}")
        for sheet in dipilih:
            self.inspeksi_sheet(path, sheet, options)
        self.stdout.write("")
        self.stdout.write("Mode inspeksi: tidak ada data yang disimpan. Isi baris tidak ditampilkan;")
        self.stdout.write("contoh nilai hanya untuk kolom yang diminta dengan --contoh.")

    def inspeksi_sheet(self, path, sheet, options):
        self.stdout.write("")
        self.stdout.write(self.style.MIGRATE_HEADING(f'=== Sheet "{sheet}" ==='))
        nomor_header, jumlah_baris, statistik = importers.inspeksi_sheet(
            path,
            sheet,
            baris_header=options["baris_header"],
            kolom_contoh=options["contoh"],
            progres=self.progres,
        )
        if nomor_header is None:
            self.stdout.write("  (tidak ada baris header)")
            return

        asal = "ditentukan" if options["baris_header"] else "ditebak; ubah dengan --baris-header"
        dipetakan = {
            importers._kunci(k)
            for k in (options["kolom_kode"], options["kolom_nama"], options["kolom_wilayah"] or importers.DEFAULT_KOLOM_WILAYAH)
            if k
        }
        self.stdout.write(f"Baris header : {nomor_header} ({asal})")
        self.stdout.write(f"Baris data   : {jumlah_baris}")
        self.stdout.write(f"Jumlah kolom : {len(statistik)}  (* = dipakai mapping import)")
        self.stdout.write(f"  {'Kol':>4}  {'Judul':<32} {'terisi':>8} {'kosong':>8} {'NULL':>7} {'unik':>8}  tipe")
        for s in statistik:
            tanda = "*" if s.judul and importers._kunci(s.judul) in dipetakan else " "
            tipe = ", ".join(f"{k} {v}" for k, v in s.tipe.most_common()) or "-"
            self.stdout.write(
                f"{tanda} {huruf_kolom(s.indeks):>4}  {(s.judul or '(tanpa judul)')[:32]:<32} {s.terisi:>8} "
                f"{jumlah_baris - s.terisi:>8} {s.penanda_kosong:>7} {s.unik:>8}  {tipe}"
            )

        diminta = [s for s in statistik if s.contoh is not None]
        tidak_ada = {importers._kunci(k) for k in options["contoh"]} - {importers._kunci(s.judul) for s in diminta}
        if diminta or tidak_ada:
            self.stdout.write("Contoh nilai terbanyak:")
            for s in diminta:
                nilai = ", ".join(f"{v!r} ({n})" for v, n in s.contoh.most_common(JUMLAH_CONTOH_NILAI))
                self.stdout.write(f"  {s.judul}: {nilai}")
            for k in sorted(tidak_ada):
                self.stdout.write(self.style.WARNING(f"  kolom {k!r} tidak ditemukan"))
