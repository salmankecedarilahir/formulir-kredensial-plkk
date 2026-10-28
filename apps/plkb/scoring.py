"""Scoring PLKB murni: pilihan -> nilai aspek -> bobot -> /242, tanpa skor kiriman klien."""
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction

from django.core.exceptions import ValidationError

from . import katalog


def kategori(total):
    persen = Fraction(total * 100, katalog.MAKSIMUM)
    return "A" if persen > 75 else "B" if persen >= 50 else "C"


def hitung(jawaban):
    if not isinstance(jawaban, dict):
        raise ValidationError("Jawaban harus berupa objek.")
    items = (*katalog.LEGALITAS, *katalog.ITEM_SKOR)
    if set(jawaban) - {i["kode"] for i in items}:
        raise ValidationError("Butir jawaban tidak dikenal.")
    for item in items:
        value = jawaban.get(item["kode"], "")
        if not isinstance(value, str) or (value and value not in {p["kode"] for p in item["pilihan"]}):
            raise ValidationError("Pilihan jawaban tidak sesuai katalog PLKB.")
    missing = [i["kode"] for i in items if not jawaban.get(i["kode"])]
    rows = []
    for aspect in katalog.ASPEK:
        subtotal = sum(next((p["skor"] for p in i["pilihan"] if p["kode"] == jawaban.get(i["kode"])), 0)
                       for i in aspect["items"])
        empty = [i["kode"] for i in aspect["items"] if not jawaban.get(i["kode"])]
        rows.append(dict(label=aspect["label"], nilai=None if empty else subtotal, terjawab=subtotal,
                         maksimum=aspect["maksimum"], bobot=aspect["bobot"],
                         berbobot=None if empty else subtotal * aspect["bobot"], kosong=empty))
    total = None if missing else sum(row["berbobot"] for row in rows)
    percent = None if missing else (Decimal(total * 100) / Decimal(katalog.MAKSIMUM)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP)
    return dict(aspek=rows, lengkap=not missing, kosong=missing, total=total, maksimum=katalog.MAKSIMUM,
                persentase=percent, kategori=None if missing else kategori(total))
