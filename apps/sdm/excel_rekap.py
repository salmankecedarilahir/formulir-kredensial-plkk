"""Template dan import Excel Rekap SIP Dokter (format tetap empat kolom).

    buat_template()        bytes Template_Rekap_SIP_Dokter.xlsx: kosong, header baris 1, dropdown Jenis Dokter
    periksa_keamanan(f)    tolak macro, ActiveX, objek tertanam, tautan eksternal, koneksi data, DTD/entity XML
    baca(f)                [BarisExcel] dari sheet rekap; ImporExcelTidakValid berisi SEMUA kesalahan + nomor baris

Format (sama dengan template, tanpa kolom nomor urut):

    A Nama Dokter | B Jenis Dokter | C Nomor SIP (teks) | D Berlaku Sampai (DD/MM/YYYY)

Jenis Dokter mengikuti pilihan tabel website (apps/sdm/rekap.PILIHAN_JENIS). Spesialisasi di luar 17 kategori resmi
ditulis "Spesialis lain: <nama spesialisasi>" pada kolom yang sama (tanpa kolom kelima). Import hanya mengisi tabel
rekap; keaslian SIP tetap diperiksa petugas sebelum konfirmasi.
"""

import functools
import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime

from django.utils import timezone

from . import katalog
from .services import SDMError

NAMA_FILE_TEMPLATE = "Template_Rekap_SIP_Dokter.xlsx"
JUDUL_SHEET = "Rekap SIP Dokter"
JUDUL_SHEET_DAFTAR = "Daftar Jenis Dokter"
JUDUL_SHEET_PETUNJUK = "Petunjuk"
HEADER = ("Nama Dokter", "Jenis Dokter", "Nomor SIP", "Berlaku Sampai")
FORMAT_TANGGAL_EXCEL = "DD/MM/YYYY"
BARIS_TEMPLATE = 5000          # baris berformat + dropdown pada template
MAKS_DOKTER = 5000             # baris dokter per file
MAKS_BARIS_DIPINDAI = 20000    # termasuk baris kosong; cegah file berisi jutaan baris bergaya
MAKS_KESALAHAN = 200           # kesalahan yang disimpan untuk ditampilkan
UKURAN_MAKS_BYTE = 2 * 1024 * 1024
MAKS_ENTRI_ZIP = 200
TEKS_SPESIALIS_LAIN = "Spesialis lain:"

PANJANG_MAKS = {"nama": 200, "nomor_sip": 150, "spesialisasi_lainnya": 100}

# Bagian arsip .xlsx yang tidak pernah dibutuhkan rekap dan berisiko (kode/objek aktif, tautan ke luar).
_BAGIAN_BERBAHAYA = (
    ("xl/vbaproject.bin", "berisi macro (VBA)"),
    ("xl/activex/", "berisi kontrol ActiveX"),
    ("xl/embeddings/", "berisi objek tertanam (OLE)"),
    ("xl/externallinks/", "berisi tautan ke file lain"),
    ("xl/connections.xml", "berisi koneksi data eksternal"),
    ("xl/macrosheets/", "berisi lembar macro Excel 4.0"),
    ("xl/dialogsheets/", "berisi lembar dialog macro"),
    ("customui/", "berisi kustomisasi ribbon"),
)
_CONTENT_TYPE_MACRO = (b"macroenabled", b"vbaproject", b"ms-office.activex")


class ImporExcelTidakValid(SDMError):
    """File dibaca tetapi isinya tidak memenuhi format; `kesalahan` = daftar pesan "Baris N: ..."."""

    def __init__(self, kesalahan, total=None):
        self.kesalahan = list(kesalahan)[:MAKS_KESALAHAN]
        self.total = total if total is not None else len(kesalahan)
        super().__init__(f"File Excel belum dapat diimpor: {self.total} kesalahan ditemukan.")


@dataclass
class BarisExcel:
    baris: int
    nama: str
    nomor_sip: str
    berlaku_sampai: date
    kategori: str
    spesialisasi: str
    spesialisasi_lainnya: str
    catatan: list = field(default_factory=list)

    @property
    def kunci_nomor(self):
        return kunci_nomor_sip(self.nomor_sip)

    def data_model(self):
        return {"halaman": self.baris, "nama": self.nama, "nomor_sip": self.nomor_sip,
                "berlaku_sampai": self.berlaku_sampai, "kategori": self.kategori, "spesialisasi": self.spesialisasi,
                "spesialisasi_lainnya": self.spesialisasi_lainnya, "catatan": self.catatan}


def kunci_nomor_sip(nomor):
    """Kunci pembanding duplikat: huruf besar, tanpa spasi. Nilai tersimpan tetap apa adanya."""
    return "".join((nomor or "").split()).upper()


# ---------------------------------------------------------------------------
# Jenis dokter
# ---------------------------------------------------------------------------


def _kunci(teks):
    return " ".join(str(teks or "").lower().split())


def label_jenis_excel():
    """Isi dropdown Jenis Dokter (urutan sama dengan tabel website)."""
    return ("Dokter umum",
            *(f"Spesialis {label[0].lower()}{label[1:]}" for _, label in katalog.SPESIALISASI_RESMI),
            TEKS_SPESIALIS_LAIN,
            "Dokter gigi / lainnya")


def _peta_jenis():
    peta = {_kunci("Dokter umum"): (katalog.DOKTER_UMUM, "")}
    for kode, label in katalog.SPESIALISASI_RESMI:
        for teks in (f"Spesialis {label}", f"Dokter spesialis {label}"):
            peta[_kunci(teks)] = (katalog.DOKTER_SPESIALIS, kode)
    for teks in ("Dokter gigi / lainnya", "Dokter gigi/lainnya", dict(katalog.KATEGORI_DOKTER)[katalog.DOKTER_LAINNYA]):
        peta[_kunci(teks)] = (katalog.DOKTER_LAINNYA, "")
    return peta


PETA_JENIS = _peta_jenis()
_RE_SPESIALIS_LAIN = re.compile(r"^(?:dokter\s+)?spesialis\s+lain(?:nya)?(?:\s*\(sebutkan\))?\s*[:\-–]\s*(.*)$",
                                re.IGNORECASE)
_SPESIALIS_LAIN_TANPA_NAMA = {"spesialis lain", "spesialis lainnya", "spesialis lain (sebutkan)"}
PESAN_LAIN_TANPA_NAMA = "Spesialis lain: tulis nama spesialisasinya, contoh \"Spesialis lain: Anak\"."


def klasifikasi_jenis(teks):
    """(kategori, spesialisasi, spesialisasi_lainnya, pesan galat atau "") dari isi kolom Jenis Dokter."""
    asli = " ".join(str(teks or "").split())
    kunci = asli.lower()
    if not kunci:
        return "", "", "", "Jenis Dokter wajib diisi."
    if kunci in PETA_JENIS:
        kategori, kode = PETA_JENIS[kunci]
        return kategori, kode, "", ""
    cocok = _RE_SPESIALIS_LAIN.match(asli)
    if cocok is None and kunci in _SPESIALIS_LAIN_TANPA_NAMA:
        return "", "", "", PESAN_LAIN_TANPA_NAMA
    if cocok is None:
        return "", "", "", (f"Jenis Dokter \"{asli[:80]}\" tidak dikenal. Pilih dari dropdown template, atau tulis "
                            "\"Spesialis lain: <nama spesialisasi>\".")
    nama = cocok.group(1).strip()
    if not nama:
        return "", "", "", PESAN_LAIN_TANPA_NAMA
    if len(nama) > PANJANG_MAKS["spesialisasi_lainnya"]:
        return "", "", "", f"Nama spesialisasi lain lebih dari {PANJANG_MAKS['spesialisasi_lainnya']} karakter."
    resmi = {_kunci(label): label for _, label in katalog.SPESIALISASI_RESMI}
    if _kunci(nama) in resmi:
        label = resmi[_kunci(nama)]
        return "", "", "", (f"\"{nama}\" termasuk 17 spesialisasi resmi; pilih \"Spesialis {label[0].lower()}{label[1:]}\" "
                            "pada dropdown.")
    return katalog.DOKTER_SPESIALIS, katalog.SPESIALISASI_LAINNYA, nama[0].upper() + nama[1:], ""


# ---------------------------------------------------------------------------
# Template
# ---------------------------------------------------------------------------


@functools.lru_cache(maxsize=1)
def template_bytes():
    """Template yang sama untuk semua pengguna; dibuat sekali per proses."""
    return buat_template()


def buat_template():
    """Bytes file template kosong (tanpa contoh data dokter)."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.worksheet.datavalidation import DataValidation

    wb = Workbook()
    ws = wb.active
    ws.title = JUDUL_SHEET
    tepi = Side(style="thin", color="9CA3AF")
    for kolom, (judul, lebar) in enumerate(zip(HEADER, (40, 48, 32, 18)), start=1):
        sel = ws.cell(row=1, column=kolom, value=judul)
        sel.font = Font(bold=True, color="FFFFFF")
        sel.fill = PatternFill("solid", fgColor="0F5132")
        sel.alignment = Alignment(horizontal="center", vertical="center")
        sel.border = Border(top=tepi, bottom=tepi, left=tepi, right=tepi)
        ws.column_dimensions[sel.column_letter].width = lebar
    ws.row_dimensions[1].height = 22
    ws.freeze_panes = "A2"
    # Nomor SIP = teks (nol di depan dan karakter khusus tidak berubah); Berlaku Sampai = tanggal DD/MM/YYYY.
    # Format per sel (bukan per kolom) agar dipakai juga oleh LibreOffice dan Google Sheets.
    for r in range(2, BARIS_TEMPLATE + 2):
        ws.cell(row=r, column=3).number_format = "@"
        ws.cell(row=r, column=4).number_format = FORMAT_TANGGAL_EXCEL

    daftar = wb.create_sheet(JUDUL_SHEET_DAFTAR)
    pilihan = label_jenis_excel()
    for i, teks in enumerate(pilihan, start=1):
        daftar.cell(row=i, column=1, value=teks)
    daftar.column_dimensions["A"].width = 64
    daftar.sheet_state = "hidden"
    daftar.protection.sheet = True

    jenis = DataValidation(
        type="list", formula1=f"='{JUDUL_SHEET_DAFTAR}'!$A$1:$A${len(pilihan)}", allow_blank=True,
        showDropDown=False, showErrorMessage=True, errorStyle="warning",
        errorTitle="Jenis Dokter", error=("Pilih dari daftar. Untuk spesialisasi lain tulis: Spesialis lain: "
                                          "<nama spesialisasi>. Tekan Ya untuk tetap memakai isian ini."),
        showInputMessage=True, promptTitle="Jenis Dokter",
        prompt="Pilih dari daftar. Spesialisasi lain: pilih \"Spesialis lain:\" lalu tulis namanya, mis. Spesialis lain: Anak",
    )
    jenis.add(f"B2:B{BARIS_TEMPLATE + 1}")
    tanggal = DataValidation(
        type="date", operator="between", formula1="DATE(1950,1,1)", formula2="DATE(2100,12,31)", allow_blank=True,
        showErrorMessage=True, errorStyle="warning", errorTitle="Berlaku Sampai",
        error="Isi tanggal dengan format DD/MM/YYYY, mis. 31/12/2027.",
        showInputMessage=True, promptTitle="Berlaku Sampai", prompt="Format DD/MM/YYYY, mis. 31/12/2027",
    )
    tanggal.add(f"D2:D{BARIS_TEMPLATE + 1}")
    nomor = DataValidation(type="textLength", operator="lessThanOrEqual", formula1="150", allow_blank=True,
                           showInputMessage=True, promptTitle="Nomor SIP",
                           prompt="Ditulis sebagai teks; angka nol di depan dan tanda / . - tetap tersimpan.")
    nomor.add(f"C2:C{BARIS_TEMPLATE + 1}")
    for dv in (jenis, tanggal, nomor):
        ws.add_data_validation(dv)

    petunjuk = wb.create_sheet(JUDUL_SHEET_PETUNJUK)
    petunjuk.column_dimensions["A"].width = 110
    for i, teks in enumerate((
        "Petunjuk pengisian Template Rekap SIP Dokter",
        "",
        f"1. Isi data pada sheet \"{JUDUL_SHEET}\" mulai baris 2. Jangan mengubah judul kolom pada baris 1.",
        "2. Satu baris = satu dokter. Nomor urut dibuat otomatis oleh website; tidak perlu kolom nomor.",
        "3. Nama Dokter: nama lengkap beserta gelar sesuai SIP.",
        "4. Jenis Dokter: pilih dari dropdown. Spesialisasi di luar daftar: tulis \"Spesialis lain: <nama spesialisasi>\",",
        "   contoh \"Spesialis lain: Anak\" (tetap pada kolom yang sama).",
        "5. Nomor SIP: tulis persis seperti pada dokumen SIP (format teks; angka nol di depan tidak hilang).",
        "6. Berlaku Sampai: tanggal berakhirnya SIP dengan format DD/MM/YYYY, contoh 31/12/2027.",
        "7. Semua kolom wajib diisi. Baris kosong diabaikan. Jangan memakai rumus (formula) atau macro.",
        f"8. Maksimal {MAKS_DOKTER} dokter per file; ukuran file maksimal {UKURAN_MAKS_BYTE // (1024 * 1024)} MB.",
        "9. Simpan sebagai .xlsx lalu upload pada bagian A. Rekap SIP Dokter.",
        "",
        "Import Excel hanya mengisi tabel Rekap SIP Dokter. Petugas tetap wajib memeriksa data terhadap dokumen SIP",
        "asli yang diupload pada Aspek Legalitas, lalu menekan tombol konfirmasi rekap.",
    ), start=1):
        sel = petunjuk.cell(row=i, column=1, value=teks)
        if i == 1:
            sel.font = Font(bold=True, size=13)

    wb.active = 0
    keluaran = io.BytesIO()
    wb.save(keluaran)
    return keluaran.getvalue()


# ---------------------------------------------------------------------------
# Keamanan file
# ---------------------------------------------------------------------------


def periksa_keamanan(berkas):
    """SDMError bila file bukan workbook .xlsx biasa (macro, ActiveX, OLE, tautan eksternal, DTD/entity XML, dll.)."""
    ukuran = getattr(berkas, "size", None)
    if ukuran is not None and ukuran > UKURAN_MAKS_BYTE:
        raise SDMError(f"Ukuran file Excel rekap melebihi batas {UKURAN_MAKS_BYTE // (1024 * 1024)} MB.")
    berkas.seek(0)
    try:
        with zipfile.ZipFile(berkas) as arsip:
            daftar = arsip.infolist()
            if len(daftar) > MAKS_ENTRI_ZIP:
                raise SDMError("File Excel berisi terlalu banyak bagian; simpan ulang dari template.")
            nama = [i.filename.lower() for i in daftar]
            for awalan, alasan in _BAGIAN_BERBAHAYA:
                if any(n == awalan or n.startswith(awalan) for n in nama):
                    raise SDMError(f"File Excel ditolak karena {alasan}. Salin data ke template kosong lalu upload lagi.")
            if any(n.endswith(".bin") for n in nama):
                raise SDMError("File Excel ditolak karena berisi objek biner. Salin data ke template kosong lalu upload lagi.")
            tipe = arsip.read("[Content_Types].xml").lower() if "[content_types].xml" in nama else b""
            if any(t in tipe for t in _CONTENT_TYPE_MACRO):
                raise SDMError("File Excel ditolak karena berisi macro. Simpan sebagai .xlsx biasa lalu upload lagi.")
            for info in daftar:
                if info.filename.lower().endswith((".xml", ".rels")):
                    with arsip.open(info) as bagian:
                        kepala = bagian.read(4096).lower()
                    if b"<!doctype" in kepala or b"<!entity" in kepala:
                        raise SDMError("File Excel ditolak karena struktur XML tidak wajar.")
    except SDMError:
        raise
    except (zipfile.BadZipFile, KeyError, OSError, RuntimeError, ValueError) as exc:
        raise SDMError("File Excel rusak atau tidak dapat dibaca. Simpan ulang sebagai .xlsx lalu upload lagi.") from exc
    finally:
        berkas.seek(0)


# ---------------------------------------------------------------------------
# Baca isi
# ---------------------------------------------------------------------------

_RE_TANGGAL = re.compile(r"^(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})$")
_KONTROL = re.compile(r"[\x00-\x1f\x7f]")


def _teks(nilai):
    if nilai is None:
        return ""
    if isinstance(nilai, float) and nilai.is_integer():
        nilai = int(nilai)
    return " ".join(_KONTROL.sub(" ", str(nilai)).split())


def _tanggal(nilai):
    """(date atau None, pesan galat). Tanggal Excel, serial Excel, atau teks DD/MM/YYYY."""
    if isinstance(nilai, datetime):
        return nilai.date(), ""
    if isinstance(nilai, date):
        return nilai, ""
    if isinstance(nilai, (int, float)) and not isinstance(nilai, bool):
        if 18264 <= nilai <= 73415:  # 01/01/1950 .. 31/12/2100 sebagai nomor seri tanggal Excel
            from openpyxl.utils.datetime import from_excel

            return from_excel(nilai).date(), ""
        return None, "Berlaku Sampai bukan tanggal. Gunakan format DD/MM/YYYY, mis. 31/12/2027."
    teks = _teks(nilai)
    cocok = _RE_TANGGAL.match(teks)
    if not cocok:
        return None, f"Berlaku Sampai \"{teks[:30]}\" bukan tanggal DD/MM/YYYY (contoh 31/12/2027)."
    hari, bulan, tahun = (int(x) for x in cocok.groups())
    try:
        return date(tahun, bulan, hari), ""
    except ValueError:
        return None, f"Berlaku Sampai \"{teks}\" bukan tanggal yang valid."


def _sheet(workbook):
    for ws in workbook.worksheets:
        if ws.title.strip().lower() == JUDUL_SHEET.lower():
            return ws
    return workbook.worksheets[0]


def baca(berkas, *, tanggal_acuan=None):
    """[BarisExcel] dari file; ImporExcelTidakValid (seluruh kesalahan, dengan nomor baris Excel) atau SDMError."""
    from openpyxl import load_workbook

    acuan = tanggal_acuan or timezone.localdate()
    berkas.seek(0)
    try:
        workbook = load_workbook(berkas, read_only=True, data_only=False, keep_links=False)
    except Exception as exc:  # noqa: BLE001 - openpyxl melempar berbagai galat untuk file rusak
        raise SDMError("File Excel rusak atau tidak dapat dibaca. Simpan ulang sebagai .xlsx lalu upload lagi.") from exc
    hasil, kesalahan = [], []
    total_kesalahan = 0

    def galat(nomor, pesan):
        nonlocal total_kesalahan
        total_kesalahan += 1
        if len(kesalahan) < MAKS_KESALAHAN:
            kesalahan.append(f"Baris {nomor}: {pesan}" if nomor else pesan)

    try:
        ws = _sheet(workbook)
        baris_iter = ws.iter_rows()
        try:
            header = next(baris_iter)
        except StopIteration:
            raise SDMError("File Excel kosong. Gunakan Template Rekap SIP Dokter.") from None
        judul = [_kunci(c.value) for c in header]
        if [*judul[:4], *[""] * (4 - len(judul[:4]))] != [_kunci(h) for h in HEADER] or any(judul[4:]):
            raise SDMError("Format file tidak sesuai template. Baris 1 harus berisi tepat empat judul kolom: "
                           + ", ".join(HEADER) + ". Unduh Template Excel lalu salin data ke template tersebut.")
        dipindai = 1
        for sel_baris in baris_iter:
            dipindai += 1
            if dipindai > MAKS_BARIS_DIPINDAI:
                raise SDMError(f"File Excel berisi lebih dari {MAKS_BARIS_DIPINDAI} baris. Hapus baris yang tidak "
                               "dipakai lalu upload lagi.")
            nomor = getattr(sel_baris[0], "row", None) if sel_baris else None
            nomor = nomor or dipindai
            if any(getattr(c, "data_type", None) == "f" for c in sel_baris):
                galat(nomor, "berisi rumus (formula). Salin sebagai nilai (Paste Values) lalu upload lagi.")
                continue
            nilai = [c.value for c in sel_baris]
            nilai += [None] * (4 - len(nilai))
            if all(v is None or _teks(v) == "" for v in nilai):
                continue  # baris kosong diabaikan
            if any(v is not None and _teks(v) != "" for v in nilai[4:]):
                galat(nomor, "ada isian di luar kolom A-D. Template hanya memiliki empat kolom.")
                continue
            if len(hasil) >= MAKS_DOKTER:
                raise SDMError(f"File Excel berisi lebih dari {MAKS_DOKTER} dokter. Pisahkan file atau periksa isinya.")
            nama, jenis, nomor_sip, berlaku = nilai[:4]
            pesan = []
            nama_t = _teks(nama)
            if not nama_t:
                pesan.append("Nama Dokter wajib diisi.")
            elif len(nama_t) > PANJANG_MAKS["nama"]:
                pesan.append(f"Nama Dokter lebih dari {PANJANG_MAKS['nama']} karakter.")
            kategori, spesialisasi, lainnya, p = klasifikasi_jenis(jenis)
            if p:
                pesan.append(p)
            catatan = []
            if isinstance(nomor_sip, (int, float)) and not isinstance(nomor_sip, bool):
                catatan.append("Nomor SIP tersimpan sebagai angka di Excel; periksa angka nol di depan.")
            nomor_t = _teks(nomor_sip)
            if not nomor_t:
                pesan.append("Nomor SIP wajib diisi.")
            elif len(nomor_t) > PANJANG_MAKS["nomor_sip"]:
                pesan.append(f"Nomor SIP lebih dari {PANJANG_MAKS['nomor_sip']} karakter.")
            tgl = None
            if berlaku is None or _teks(berlaku) == "":
                pesan.append("Berlaku Sampai wajib diisi (DD/MM/YYYY).")
            else:
                tgl, p = _tanggal(berlaku)
                if p:
                    pesan.append(p)
                elif not (1950 <= tgl.year <= 2100):
                    pesan.append("Berlaku Sampai di luar rentang tahun 1950-2100.")
                    tgl = None
            if pesan:
                galat(nomor, " ".join(pesan))
                continue
            if tgl < acuan:
                catatan.append(f"SIP kedaluwarsa (berlaku sampai {tgl:%d/%m/%Y}).")
            hasil.append(BarisExcel(baris=nomor, nama=nama_t, nomor_sip=nomor_t, berlaku_sampai=tgl, kategori=kategori,
                                    spesialisasi=spesialisasi, spesialisasi_lainnya=lainnya, catatan=catatan))
    finally:
        workbook.close()
        berkas.seek(0)

    pertama = {}
    for b in hasil:
        if b.kunci_nomor in pertama:
            galat(b.baris, f"Nomor SIP sama dengan baris {pertama[b.kunci_nomor]} (duplikat dalam file).")
        else:
            pertama[b.kunci_nomor] = b.baris
    if total_kesalahan:
        kesalahan.sort(key=lambda s: int(re.match(r"Baris (\d+)", s)[1]) if s.startswith("Baris ") else 0)
        raise ImporExcelTidakValid(kesalahan, total_kesalahan)
    if not hasil:
        raise SDMError("File Excel tidak berisi data dokter di bawah baris judul.")
    return hasil


def ringkasan(baris, *, tanggal_acuan=None):
    """Jumlah per jenis dokter (label tabel) + jumlah SIP kedaluwarsa, untuk pesan hasil import dan panel rekap."""
    from collections import Counter

    acuan = tanggal_acuan or timezone.localdate()
    per_jenis = Counter(b.label_jenis or "Belum dipilih" for b in baris)
    return {
        "jumlah": len(baris),
        "per_jenis": sorted(per_jenis.items(), key=lambda x: (-x[1], x[0])),
        "kedaluwarsa": sum(1 for b in baris if b.berlaku_sampai and b.berlaku_sampai < acuan),
        "tanpa_tanggal": sum(1 for b in baris if not b.berlaku_sampai),
    }
