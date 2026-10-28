"""Reproducible before/after PDF audit using only a new local synthetic SQLite.

Usage: python scripts/pdf_design_audit.py before|after --output <existing-directory>
The second run compares with the first. No .env, network, Blob or existing DB is used.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import types
import uuid
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


def bootstrap(output):
    if os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV") or not output.is_dir():
        raise RuntimeError("Requires a local computer and existing output directory")
    scratch = Path(tempfile.mkdtemp(prefix="pdf-design-", dir=output))
    keep = {"SYSTEMROOT", "WINDIR", "COMSPEC", "SYSTEMDRIVE", "TEMP", "TMP", "PATH", "USERPROFILE",
            "APPDATA", "LOCALAPPDATA", "HOMEDRIVE", "HOMEPATH", "HOME"}
    for key in tuple(os.environ):
        if key.upper() not in keep:
            del os.environ[key]
    os.environ.update(PYTHON_DOTENV_DISABLED="1", DJANGO_SETTINGS_MODULE="config.settings", AUTH_WAJIB="False",
                      DJANGO_SECRET_KEY="synthetic-pdf-design-audit", DATABASE_URL="", DB_ENGINE="sqlite",
                      DB_NAME=str(scratch / "scratch.sqlite3"), DOKUMEN_STORAGE="filesystem",
                      KLASIFIKASI_FASKES_AKTIF="True", FORMULIR_PRATAMA_AKTIF="True",
                      DJANGO_ALLOWED_HOSTS="localhost,127.0.0.1,testserver")
    sys.path.insert(0, str(ROOT))
    import django
    django.setup()
    from django.conf import settings
    assert settings.DATABASES["default"]["ENGINE"] == "django.db.backends.sqlite3"
    assert Path(settings.DATABASES["default"]["NAME"]).parent == scratch
    settings.MEDIA_ROOT = scratch / "storage"
    from django.core.management import call_command
    call_command("migrate", interactive=False, verbosity=0)
    return scratch


def canonical(text):
    # Only page furniture is excluded: repeated column headings and page numbers.
    text = re.sub(r"Kredensialing PLKK Pratama · .*? · Periode \d{4}", "", text)
    text = re.sub(r"Kredensial PLKB · Periode \d{4}", "", text)
    text = re.sub(r"Halaman \d+(?: dari \d+)?", "", text)
    for header in ("No Kategori Pemantauan Skor", "No Butir Jawaban", "Indikator Pemantauan Nilai"):
        text = re.sub(r"\s+".join(map(re.escape, header.split())), "", text)
    # Wrapping may insert whitespace even inside long words or the catalogue hash.
    return re.sub(r"\s+", "", text)


def inspect_pdf(content, path):
    import pypdfium2 as pdfium
    from pypdf import PdfReader
    from PIL import Image, ImageChops, ImageDraw
    path.write_bytes(content)
    reader = PdfReader(io.BytesIO(content))
    texts = [page.extract_text() for page in reader.pages]
    normalized = canonical("\n".join(texts))
    info = dict(pages=len(texts), canonical_text=normalized,
                text_sha256=hashlib.sha256(normalized.encode()).hexdigest(), page_checks=[])
    sheet = Image.new("RGB", (373 * min(3, len(texts)), 550 * ((len(texts) + 2) // 3)), "#dddddd")
    with pdfium.PdfDocument(content) as doc:
        for index, page in enumerate(doc):
            bitmap = page.render(scale=1.25)
            image = bitmap.to_pil().convert("RGB")
            image.save(path.with_name(f"{path.stem}-{index + 1:02d}.png"))
            red, green, blue = image.split()
            monochrome = not ImageChops.difference(red, green).getbbox() and not ImageChops.difference(green, blue).getbbox()
            # Text geometry from a separate renderer, independent of ReportLab.
            textpage = page.get_textpage()
            outside = []
            for char in range(textpage.count_chars()):
                box = textpage.get_charbox(char)
                if box[0] < 0 or box[1] < 0 or box[2] > page.get_width() or box[3] > page.get_height():
                    outside.append(char)
            info["page_checks"].append(dict(page=index + 1, monochrome=bool(monochrome),
                                             chars_outside_page=len(outside), nonblank=len(texts[index].strip()) > 40,
                                             render_sha256=hashlib.sha256(image.tobytes()).hexdigest(),
                                             a4_portrait=abs(page.get_width() - 595.28) < 1 and abs(page.get_height() - 841.89) < 1))
            thumbnail = image.copy()
            thumbnail.thumbnail((373, 527))
            x, y = (index % 3) * 373, (index // 3) * 550
            sheet.paste(thumbnail, (x, y + 23))
            ImageDraw.Draw(sheet).text((x + 8, y + 5), f"{path.stem} / {index + 1}", fill="black")
            textpage.close()
            bitmap.close()
            page.close()
    sheet.save(path.with_name(f"{path.stem}-contact.png"))
    return info


def choices_for_total(catalogue, total):
    possibilities = {0: {}}
    for aspect in catalogue.ASPEK:
        next_values = possibilities
        for item in aspect["items"]:
            next_values = {value + option["skor"] * aspect["bobot"]: {**chosen, item["kode"]: option["kode"]}
                           for value, chosen in next_values.items() for option in item["pilihan"]}
        possibilities = next_values
    return {**{i["kode"]: i["pilihan"][-1]["kode"] for i in catalogue.LEGALITAS}, **possibilities[total]}


def original_generator(kind, ref):
    """Load committed old generator in memory, leaving working-tree code untouched."""
    path = f"apps/{kind}/pdf.py"
    source = subprocess.check_output(["git", "show", f"{ref}:{path}"], cwd=ROOT)
    module = types.ModuleType(f"apps.{kind}._audit_baseline")
    module.__package__ = f"apps.{kind}"
    module.__file__ = str(ROOT / path)
    exec(compile(source, module.__file__, "exec"), module.__dict__)
    return module


def generate(output, phase, baseline_ref=None):
    from django.test import Client
    from django.urls import reverse
    from apps.faskes.models import Faskes, Wilayah, KantorCabang
    from apps.kredensial.services import buat_kredensial
    from apps.pratama import katalog as pratama, pdf as pratama_pdf
    from apps.pratama.models import FormulirPratama
    from apps.pratama.scoring import hitung as pratama_hitung
    from apps.pratama.tests.test_pdf import IDENTITAS
    from apps.plkb import katalog as plkb, pdf as plkb_pdf, services as plkb_services
    from apps.plkb.models import KredensialPLKB
    from reportlab.platypus import Paragraph

    if baseline_ref:
        pratama_pdf = original_generator("pratama", baseline_ref)
        plkb_pdf = original_generator("plkb", baseline_ref)

    directory = output / phase
    directory.mkdir(exist_ok=True)
    w = Wilayah.objects.create(nama="KANWIL SINTETIS")
    office = KantorCabang.objects.create(wilayah=w, nama="KANTOR SINTETIS")
    cases = {}
    client = Client()
    for kind, catalogue, totals in (("pratama", pratama, [4, 69, 70, 105, 106, 114, 140]),
                                    ("plkb", plkb, [14, 120, 121, 181, 182, 228, 242])):
        for label, total in [*( (str(t), t) for t in totals), ("long", totals[-1]), ("blank-signatures", totals[-1])]:
            identity = dict(IDENTITAS)
            if label == "long":
                identity["alamat"] = " ".join(f"Lokasi{n:02d} & <b>Sintetis</b> é ñ —" for n in range(32))
                identity["tim_penilai"] = "Tim Penilai Sintetis " * 10
                identity["kepala_kantor"] = "Kepala Sintetis " * 12
            if label == "blank-signatures":
                for key in ("tim_penilai", "kepala_kantor", "kota_penilaian", "tanggal_penilaian", "jabatan_tim"):
                    identity[key] = ""
            answers = choices_for_total(catalogue, total)
            if kind == "pratama":
                f = Faskes.objects.create(wilayah=w, kantor=office, kode_faskes=f"SINT-{label}",
                                          nama_faskes=f"KLINIK SINTETIS {label}", jenis_faskes="KLINIK")
                record = buat_kredensial(faskes=f, periode=2026)
                FormulirPratama.objects.filter(kredensial=record).update(
                    identitas=identity, jawaban=answers, selesai=True, revisi=1,
                    updated_at=datetime(2026, 10, 28, 0, 0, tzinfo=timezone.utc))
                record.refresh_from_db()
                module, get_result = pratama_pdf, lambda: pratama_hitung(record.pratama.jawaban)
                state = lambda: (FormulirPratama.objects.values().get(kredensial=record),)
                html_url = reverse("pratama:hasil", args=[record.pk])
            else:
                record = KredensialPLKB.objects.create(id=uuid.uuid5(uuid.NAMESPACE_URL, f"pdf-design-{label}"),
                    wilayah=w, kantor=office, nama=f"PLKB SINTETIS {label}",
                    periode=2026, identitas=identity, jawaban=answers, selesai=True, revisi=1)
                KredensialPLKB.objects.filter(pk=record.pk).update(
                    created_at=datetime(2026, 10, 28, 0, 0, tzinfo=timezone.utc),
                    updated_at=datetime(2026, 10, 28, 0, 0, tzinfo=timezone.utc))
                record.refresh_from_db()
                module, get_result = plkb_pdf, lambda: plkb_services.hasil(record)["hasil"]
                state = lambda: (KredensialPLKB.objects.values().get(pk=record.pk),)
                html_url = reverse("plkb:hasil", args=[record.pk])
            before_state = state()
            before_result = get_result()
            before_html = client.get(html_url).content
            cells = []

            def paragraph(*args, **kwargs):
                p = Paragraph(*args, **kwargs)
                cells.append(p.getPlainText())
                return p

            with patch.object(module, "Paragraph", side_effect=paragraph):
                content = module.bangun_pdf(record)
            assert before_state == state(), "PDF wrote database data"
            assert before_result == get_result(), "PDF changed scoring"
            assert before_html == client.get(html_url).content, "PDF changed HTML result"
            # CSRF tokens are absent from the result body; verify across phases too.
            key = f"{kind}-{label}"
            info = inspect_pdf(content, directory / f"{key}.pdf")
            info.update(cells=cells, result=before_result, identity=identity, answers=answers,
                        html_sha256=hashlib.sha256(before_html).hexdigest(), database_readonly=True)
            cases[key] = info
            print(f"{key}: {info['pages']} pages; {before_result['total']}/{before_result['maksimum']} {before_result['kategori']}")
    # The exact official template and RS generator must be unchanged across phases.
    rs_files = [ROOT / "templates/official/Formulir_Kredensial_PLKK_Rumah_Sakit.pdf",
                *sorted((ROOT / "apps/export_pdf").glob("*.py"))]
    rs_hashes = {str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest() for path in rs_files}
    if phase == "before":
        inspect_pdf(rs_files[0].read_bytes(), directory / "rs-reference.pdf")
    from apps.export_pdf import overlay
    from apps.export_pdf.tests.test_overlay import isian_contoh
    rs = inspect_pdf(overlay.buat_pdf(rs_files[0].read_bytes(), isian_contoh(),
                     footer="RS SINTETIS Halaman {halaman}/{jumlah}").data, directory / "rs-output.pdf")
    report = dict(cases=cases, rs_hashes=rs_hashes, rs_output=rs)
    report["generator_ref"] = baseline_ref or "working-tree"
    (directory / "report.json").write_text(json.dumps(report, indent=2, default=str, ensure_ascii=False), encoding="utf-8")
    return report


def compare(before, after):
    checks = {}
    assert before["rs_hashes"] == after["rs_hashes"], "RS implementation or template changed"
    assert before["rs_output"] == after["rs_output"], "RS rendered output changed"
    for key, new in after["cases"].items():
        old = before["cases"][key]
        same = {field: old[field] == new[field] for field in ("cells", "result", "identity", "answers", "html_sha256", "canonical_text")}
        # Counts catch omissions/duplications even when extracting split table rows changes reading order.
        same["text_character_counts"] = Counter(old["canonical_text"]) == Counter(new["canonical_text"])
        same["layout_checks"] = all(p["monochrome"] and p["nonblank"] and p["a4_portrait"] and not p["chars_outside_page"]
                                    for p in new["page_checks"])
        checks[key] = dict(checks=same, pages_before=old["pages"], pages_after=new["pages"],
                           before_text_sha256=old["text_sha256"], after_text_sha256=new["text_sha256"])
        assert all(same.values()), (key, same)
    return dict(status="PASS", rs_unchanged=True, cases=checks)


def publish(output, destination):
    """Publish only synthetic evidence, never scratch databases or environment files."""
    if not destination.is_dir():
        raise RuntimeError("Publish destination must already exist")
    shutil.copy2(output / "comparison.json", destination / "comparison.json")
    for phase in ("before", "after"):
        folder = destination / phase
        folder.mkdir(exist_ok=True)
        shutil.copy2(output / phase / "report.json", folder / "report.json")
        if phase == "after":
            for path in (output / phase).glob("*-contact.png"):
                shutil.copy2(path, folder / path.name)
        for case in ("pratama-114", "plkb-228", "pratama-long", "plkb-long"):
            shutil.copy2(output / phase / f"{case}.pdf", folder / f"{case}.pdf")
            if phase == "after":
                report = json.loads((folder / "report.json").read_text(encoding="utf-8"))
                for number in range(1, report["cases"][case]["pages"] + 1):
                    filename = f"{case}-{number:02d}.png"
                    shutil.copy2(output / phase / filename, folder / filename)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["before", "after"])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--baseline-ref", help="Commit containing the original generators (before phase only)")
    parser.add_argument("--publish", type=Path, help="Existing directory for synthetic review evidence (after only)")
    args = parser.parse_args()
    if (args.phase == "after" and args.baseline_ref) or (args.phase == "before" and args.publish):
        parser.error("--baseline-ref is for before only; --publish is for after only")
    bootstrap(args.output)
    report = generate(args.output, args.phase, args.baseline_ref)
    if args.phase == "after":
        baseline = json.loads((args.output / "before/report.json").read_text(encoding="utf-8"))
        comparison = compare(baseline, json.loads(json.dumps(report, default=str)))
        (args.output / "comparison.json").write_text(json.dumps(comparison, indent=2), encoding="utf-8")
        if args.publish:
            publish(args.output, args.publish)
        print("PASS: all PDF text, cells, answers, identities, scores, HTML and RS hashes identical")


if __name__ == "__main__":
    main()
