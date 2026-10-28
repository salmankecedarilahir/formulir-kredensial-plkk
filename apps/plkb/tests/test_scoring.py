"""Oracles traced to PLKB!D35:D131 and A134/B137:C139, independent of RS/Pratama."""
from decimal import Decimal
from pathlib import Path
from unittest import skipUnless

from django.conf import settings
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from apps.plkb import katalog, scoring


def answers(high=True):
    result = {i["kode"]: "ya" for i in katalog.LEGALITAS}
    for item in katalog.ITEM_SKOR:
        result[item["kode"]] = (max if high else min)(item["pilihan"], key=lambda p: p["skor"])["kode"]
    return result


class ScoringTests(SimpleTestCase):
    def test_inventory_and_independent_maximum(self):
        self.assertEqual(len(katalog.LEGALITAS), 9)
        self.assertEqual(len(katalog.ITEM_SKOR), 37)
        self.assertEqual([(len(a["items"]), a["maksimum"], a["bobot"]) for a in katalog.ASPEK],
                         [(4, 12, 4), (24, 48, 3), (9, 25, 2)])
        result = scoring.hitung(answers())
        self.assertEqual([a["nilai"] for a in result["aspek"]], [12, 48, 25])
        self.assertEqual([a["berbobot"] for a in result["aspek"]], [48, 144, 50])
        self.assertEqual((result["total"], result["maksimum"], result["persentase"], result["kategori"]),
                         (242, 242, Decimal("100.00"), "A"))

    def test_minimum_is_not_zero_and_legalitas_does_not_change_score(self):
        data = answers(False)
        # Instructor 2*4, days 1*2, hours 1*2, training programs 1*2 = 14.
        result = scoring.hitung(data)
        self.assertEqual((result["total"], result["persentase"], result["kategori"]), (14, Decimal("5.79"), "C"))
        data.update({i["kode"]: "tidak" for i in katalog.LEGALITAS})
        self.assertEqual(scoring.hitung(data)["total"], 14)

    def test_thresholds_before_rounding(self):
        for total, category in ((0, "C"), (120, "C"), (121, "B"), (181, "B"), (182, "A"), (242, "A")):
            with self.subTest(total=total):
                self.assertEqual(scoring.kategori(total), category)

    def test_partial_answers_never_become_zero_or_final_category(self):
        for data in ({}, {"B35": "C37"}, {k: v for k, v in answers().items() if k != "B35"},
                     {k: v for k, v in answers().items() if k != "A22"}):
            with self.subTest(data=data):
                result = scoring.hitung(data)
                self.assertFalse(result["lengkap"])
                self.assertIsNone(result["total"])
                self.assertIsNone(result["kategori"])

    def test_each_choice_is_scored_by_its_source_weight(self):
        baseline = answers()
        for aspect in katalog.ASPEK:
            for item in aspect["items"]:
                maximum = max(p["skor"] for p in item["pilihan"])
                for option in item["pilihan"]:
                    with self.subTest(cell=option["kode"]):
                        data = {**baseline, item["kode"]: option["kode"]}
                        self.assertEqual(scoring.hitung(data)["total"],
                                         242 - (maximum - option["skor"]) * aspect["bobot"])

    def test_invalid_inputs_are_rejected(self):
        for data in (None, [], "242", {"score": 242}, {"B35": 6}, {"B35": "C39"}, {"B35": []},
                     {"A22": "YA"}, {"A22": True}):
            with self.subTest(data=data), self.assertRaises(ValidationError):
                scoring.hitung(data)


SOURCE = Path(settings.BASE_DIR) / "data/raw/formulir-kredensialing-plkb.xlsx"


@skipUnless(SOURCE.exists(), "Workbook lokal tidak dibundel ke Git")
class WorkbookCrosscheckTests(SimpleTestCase):
    def test_catalogue_matches_every_indicator_choice_and_recap_cell(self):
        import hashlib
        from openpyxl import load_workbook

        self.assertEqual(hashlib.sha256(SOURCE.read_bytes()).hexdigest(), katalog.SUMBER["workbook_sha256"])
        book = load_workbook(SOURCE, data_only=False)
        self.addCleanup(book.close)
        sheet = book["PLKB"]
        self.assertEqual(book.sheetnames, ["PLKB"])
        self.assertEqual(len(sheet.data_validations.dataValidation), 0)
        self.assertFalse(any(c.data_type == "f" for row in sheet for c in row))
        for item in (*katalog.LEGALITAS, *katalog.ITEM_SKOR):
            with self.subTest(item=item["kode"]):
                label = sheet[item["cell"]].value.strip()
                self.assertEqual(item["label_source"], label)
                if item in katalog.ITEM_SKOR:
                    for option in item["pilihan"]:
                        self.assertEqual(option["label"], sheet[option["kode"]].value.strip().lstrip(":").strip())
                        self.assertEqual(option["skor"], sheet[f'D{sheet[option["kode"]].row}'].value)
        self.assertEqual([sheet[f"D{r}"].value for r in (129, 130, 131)], [4, 3, 2])
        self.assertIn("/242", sheet["A134"].value)
        self.assertEqual([(sheet[f"B{r}"].value, sheet[f"C{r}"].value) for r in (137, 138, 139)],
                         [("> 75%", "A"), ("50% - 75%", "B"), ("< 50%", "C")])
