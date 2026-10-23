"""Skor Pratama murni, terpisah dari skor RS (319). Tidak menerima skor kiriman browser."""
from fractions import Fraction
from decimal import Decimal, ROUND_HALF_UP
from django.core.exceptions import ValidationError
from . import katalog


def hitung(jawaban):
    if not isinstance(jawaban, dict):
        raise ValidationError("Jawaban harus berupa objek.")
    known = {i["kode"] for i in (*katalog.ITEM_SKOR, *katalog.LEGALITAS)}
    if set(jawaban) - known:
        raise ValidationError("Butir jawaban tidak dikenal.")
    for item in (*katalog.ITEM_SKOR, *katalog.LEGALITAS):
        value = jawaban.get(item["kode"], "")
        if not isinstance(value, str) or (value and value not in {p["kode"] for p in item["pilihan"]}):
            raise ValidationError("Pilihan jawaban tidak sesuai katalog.")
    rows, lengkap = [], True
    for aspek in katalog.ASPEK:
        nilai = 0
        missing = []
        for item in aspek["items"]:
            pilihan = next((p for p in item["pilihan"] if p["kode"] == jawaban.get(item["kode"])), None)
            if pilihan is None:
                missing.append(item["kode"])
            else:
                nilai += pilihan["skor"]
        lengkap = lengkap and not missing
        rows.append(dict(label=aspek["label"], nilai=None if missing else nilai,
                         terjawab=nilai, maksimum=aspek["maksimum"], bobot=aspek["bobot"],
                         berbobot=None if missing else nilai * aspek["bobot"], kosong=missing))
    total = sum(r["berbobot"] for r in rows) if lengkap else None
    persen = Fraction(total * 100, katalog.MAKSIMUM) if lengkap else None
    kategori = ("A" if persen > 75 else "B" if persen >= 50 else "C") if lengkap else None
    tampil = (Decimal(persen.numerator) / Decimal(persen.denominator)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP) if lengkap else None
    return dict(aspek=rows, lengkap=lengkap, total=total, maksimum=katalog.MAKSIMUM,
                persentase=tampil, kategori=kategori)
