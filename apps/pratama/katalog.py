"""Katalog terlacak ke workbook; runtime tidak membutuhkan workbook atau openpyxl."""
import hashlib
import json
from pathlib import Path

_RAW = Path(__file__).with_name("workbook.json").read_bytes()
VERSI = hashlib.sha256(_RAW).hexdigest()
SUMBER = json.loads(_RAW)
ASPEK = SUMBER["aspek"]
LEGALITAS = SUMBER["legalitas"]
IDENTITAS = SUMBER["identitas"]
PENGESAHAN = SUMBER["pengesahan"]
ITEM_SKOR = tuple(item for aspek in ASPEK for item in aspek["items"])
JENIS = {
    "KLINIK": "Klinik",
    "PUSKESMAS": "Pusat kesehatan masyarakat",
    "BALAI_PENGOBATAN": "Balai pengobatan",
    "PRAKTIK_DOKTER_BERSAMA": "Praktik dokter bersama",
}
MAKSIMUM = SUMBER["maksimum"]
assert sum(a["maksimum"] * a["bobot"] for a in ASPEK) == MAKSIMUM == 140
assert list(JENIS.values()) == SUMBER["jenis"]


def label_pilihan(pilihan):
    return pilihan["label"] or "Pilihan skor 0 — label C91 kosong pada workbook"
