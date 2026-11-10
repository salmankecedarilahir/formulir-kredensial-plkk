"""Pra-proses gambar sebelum OCR: luruskan kemiringan kecil, lalu hapus garis tabel panjang.

Dokumen berbentuk tabel (absensi/daftar hadir, rekap SIP, daftar dokter) membuat analisis tata letak Tesseract
kehilangan isi sel: garis tabel dianggap gambar sehingga nama/jabatan di dalam sel tidak terbaca. Garis
horizontal/vertikal yang jauh lebih panjang dari goresan huruf dideteksi dengan rata-rata blok (Pillow, tanpa
dependency tambahan) lalu diputihkan; teks tidak diubah. Garis hanya terdeteksi bila lurus, sehingga kemiringan kecil
(foto/scan miring) diluruskan lebih dahulu dengan metode profil proyeksi baris.

Fungsi murni: gambar PIL -> gambar PIL abu-abu. Tidak menyimpan file dan tidak mencatat isi dokumen.
"""

from PIL import Image, ImageChops, ImageOps, ImageStat

# Garis dianggap garis tabel bila tinta menutup >= AMBANG_TUTUPAN dari blok sepanjang PANJANG_GARIS_INCI.
# 0,2 inci (5 mm) jauh lebih panjang dari goresan huruf ukuran isi surat, lebih pendek dari garis tabel.
PANJANG_GARIS_INCI = 0.2
AMBANG_TUTUPAN = 0.8
# Garis harus penuh tinta sepanjang sedikitnya sekian blok berturut-turut (4 x 0,2 = 0,8 inci, ~20 mm). Dua blok
# tidak cukup: kaki huruf/angka tebal yang rapat (mis. "S/2025" pada "Nomor SIP" hasil scan) bisa menutup dua-tiga
# blok dan ikut terhapus sehingga Tesseract melewatkan seluruh baris. Garis tabel jauh lebih panjang dari ini.
BLOK_BERSAMBUNG_MIN = 4
# Garis tabel lebih tipis dari ini (0,03 inci = 9 px pada 300 DPI, setara garis 2 pt); pita lebih tebal dibiarkan.
TEBAL_GARIS_MAKS_INCI = 0.03
AMBANG_TINTA = 110  # piksel abu-abu terbalik di atas nilai ini dianggap tinta
SUDUT_MAKS = 4.0  # derajat; kemiringan lebih besar dibiarkan (ditangani Tesseract)
LANGKAH_SUDUT = 0.5
SISI_ESTIMASI = 1000  # px; estimasi sudut memakai gambar kecil agar cepat


def _sudut_kemiringan(abu):
    """Sudut putar (derajat) yang membuat baris teks/garis paling tegak lurus, dari profil proyeksi baris."""
    kecil = abu.copy()
    kecil.thumbnail((SISI_ESTIMASI, SISI_ESTIMASI))
    tinta = ImageOps.invert(kecil)
    langkah = int(SUDUT_MAKS / LANGKAH_SUDUT)
    terbaik, skor_terbaik = 0.0, None
    for sudut in sorted((i * LANGKAH_SUDUT for i in range(-langkah, langkah + 1)), key=abs):  # 0 lebih dulu
        putar = tinta.rotate(sudut, resample=Image.BILINEAR, fillcolor=0)
        profil = putar.resize((1, putar.height), Image.BOX)  # rata-rata tinta per baris
        skor = ImageStat.Stat(profil).var[0]
        if skor_terbaik is None or skor > skor_terbaik * 1.01:  # harus jelas lebih baik; seri -> sudut terkecil
            terbaik, skor_terbaik = sudut, skor
    return terbaik


def perkiraan_dpi(gambar):
    """DPI kira-kira untuk foto/scan tanpa metadata: sisi terpanjang dianggap tinggi kertas A4 (11,69 inci)."""
    return min(600, max(100, round(max(gambar.size) / 11.69)))


def luruskan(abu):
    sudut = _sudut_kemiringan(abu)
    if not sudut:
        return abu, 0.0
    return abu.rotate(sudut, resample=Image.BICUBIC, expand=True, fillcolor=255), sudut


def _garis_searah(tinta, ukuran_blok, geser, tebal_maks):
    """Masker garis searah: blok yang hampir penuh tinta, bersambung (>= BLOK_BERSAMBUNG_MIN blok), dan tipis.

    Syarat bersambung mencegah goresan huruf yang berdekatan (mis. "FT" pada judul, kaki "S/2025" yang tebal) terhapus:
    huruf ukuran isi surat tidak membentuk tinta penuh sepanjang empat blok berturut-turut. Syarat tipis
    (<= `tebal_maks` piksel tegak lurus garis) melindungi judul tebal berukuran besar (mis. "TTD" 23 pt) yang goresan
    datarnya lebih tebal dari garis tabel.
    """
    batas = 255 * AMBANG_TUTUPAN
    blok = tinta.resize(ukuran_blok, Image.BOX).point(lambda v: 255 if v >= batas else 0)
    dx, dy = geser
    tegak_x, tegak_y = dy, dx  # arah tegak lurus garis (resolusi penuh pada gambar blok)
    tebal = ImageChops.darker(blok, _geser(blok, tegak_x * tebal_maks, tegak_y * tebal_maks))
    if tebal.getbbox():  # ada pita lebih tebal dari garis tabel: buang seluruh pita itu
        pita = tebal
        for k in range(1, tebal_maks + 1):
            pita = ImageChops.lighter(pita, _geser(tebal, -tegak_x * k, -tegak_y * k))
        blok = ImageChops.subtract(blok, pita)
    # Ujung deretan: blok yang (BLOK_BERSAMBUNG_MIN - 1) tetangga sebelumnya juga penuh tinta.
    ujung = blok
    for k in range(1, BLOK_BERSAMBUNG_MIN):
        ujung = ImageChops.darker(ujung, _geser(blok, dx * k, dy * k))
    blok = ujung
    for k in range(1, BLOK_BERSAMBUNG_MIN):  # pulihkan blok-blok sebelumnya dalam deretan itu
        blok = ImageChops.lighter(blok, _geser(ujung, -dx * k, -dy * k))
    # Ujung garis jarang tepat mengisi blok: perpanjang satu blok ke kedua arah. Yang dihapus nanti hanya piksel tinta
    # pada pita baris/kolom garis itu sendiri (lihat hapus_garis_tabel), sehingga teks di sel tidak ikut terhapus.
    blok = ImageChops.lighter(blok, ImageChops.lighter(_geser(blok, dx, dy), _geser(blok, -dx, -dy)))
    return blok.resize(tinta.size, Image.NEAREST)


def _geser(gambar, dx, dy):
    """Geser tanpa melingkar (ImageChops.offset melingkar): tepi yang kosong diisi 0."""
    hasil = ImageChops.offset(gambar, dx, dy)
    lebar, tinggi = gambar.size
    if dx > 0:
        hasil.paste(0, (0, 0, dx, tinggi))
    elif dx < 0:
        hasil.paste(0, (lebar + dx, 0, lebar, tinggi))
    if dy > 0:
        hasil.paste(0, (0, 0, lebar, dy))
    elif dy < 0:
        hasil.paste(0, (0, tinggi + dy, lebar, tinggi))
    return hasil


def hapus_garis_tabel(abu, dpi):
    """Putihkan garis horizontal/vertikal panjang (garis tabel, garis kop surat). Teks tidak disentuh."""
    lebar, tinggi = abu.size
    blok = max(8, int(PANJANG_GARIS_INCI * dpi))
    if lebar < 2 * blok and tinggi < 2 * blok:
        return abu
    tinta = ImageOps.invert(abu).point(lambda v: 255 if v > AMBANG_TINTA else 0)
    tebal_maks = max(4, round(TEBAL_GARIS_MAKS_INCI * dpi))
    mendatar = _garis_searah(tinta, (max(1, lebar // blok), tinggi), (1, 0), tebal_maks)
    tegak = _garis_searah(tinta, (lebar, max(1, tinggi // blok)), (0, 1), tebal_maks)
    garis = ImageChops.lighter(mendatar, tegak)
    garis = ImageChops.darker(garis, tinta)  # hanya piksel tinta di pita garis
    if not garis.getbbox():
        return abu
    # Lebarkan sedikit agar tepi garis yang anti-alias ikut terhapus (pelebaran di skala kecil: murah).
    garis = garis.resize((max(1, lebar // 2), max(1, tinggi // 2)), Image.BOX).point(lambda v: 255 if v else 0)
    garis = garis.resize((lebar, tinggi), Image.NEAREST)
    hasil = abu.copy()
    hasil.paste(255, mask=garis)
    return hasil


def rapikan_untuk_ocr(gambar, *, dpi=300):
    """Gambar siap OCR: abu-abu, kemiringan kecil diluruskan, garis tabel panjang dihapus."""
    abu = gambar.convert("L")
    abu, _ = luruskan(abu)
    return hapus_garis_tabel(abu, dpi)
