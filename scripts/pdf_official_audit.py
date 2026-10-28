"""Final-form audit: local synthetic SQLite, final reference PDFs, actual PDF cells.

python scripts/pdf_official_audit.py --output <existing-local-directory>
Optional --publish <existing-directory> publishes only synthetic review artifacts.
No .env, remote database, network requests, application configuration writes or deployments.
"""
import argparse
import hashlib
import io
import json
from pathlib import Path
import shutil

from pdf_design_audit import bootstrap, choices_for_total, inspect_pdf, original_generator, ROOT


def hash_json(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str, ensure_ascii=False).encode()).hexdigest()


def snapshot():
    from django.db import connection
    with connection.cursor() as cur:
        result = {}
        for name in connection.introspection.table_names():
            cur.execute(f'SELECT * FROM "{name}" ORDER BY 1')
            result[name] = hash_json(cur.fetchall())
        return result


def reference_audit(directory):
    from pypdf import PdfReader
    from apps.pratama import katalog as pratama
    from apps.plkb import katalog as plkb
    from apps.export_pdf.tests.official_pdf_checks import compact, numbered
    report = {}
    for kind, cat in (("pratama", pratama), ("plkb", plkb)):
        source = ROOT / f"data/raw/{kind}-formulir-fix.pdf"
        reader = PdfReader(source)
        text = compact(" ".join(p.extract_text() for p in reader.pages))
        exceptions = {"B117": "Jumlah program pelatihan kerja berbasis kompetensi kerja bagi"} if kind == "plkb" else {}
        ledger = []
        for aspect in cat.ASPEK:
            for number, item in numbered(aspect):
                label = exceptions.get(item["kode"], item["label"])
                assert compact(label) in text, (kind, item["kode"], label)
                for p in item["pilihan"]:
                    if p["label"]:
                        assert compact(p["label"]) + str(p["skor"]) in text, (kind, item["kode"], p)
                ledger.append(dict(code=item["kode"], number=number, group=item.get("kelompok", ""), label=item["label"],
                                   reference_label=label, options=item["pilihan"], aspect=aspect["kode"]))
        for item in cat.LEGALITAS:
            assert compact(item.get("label_source", item["label"])) in text, (kind, item)
        rendered = inspect_pdf(source.read_bytes(), directory / f"reference-{kind}.pdf")
        report[kind] = dict(sha256=hashlib.sha256(source.read_bytes()).hexdigest(), source=str(source.relative_to(ROOT)),
                           pages=len(reader.pages), page_sizes=[list(p.mediabox)[2:] for p in reader.pages],
                           scored=ledger, legal=cat.LEGALITAS, render=rendered)
    return report


def run(directory):
    from django.db import connection
    from django.test import Client
    from django.urls import reverse
    from pypdf import PdfReader
    from apps.faskes.models import Faskes, KantorCabang, Wilayah
    from apps.kredensial.services import buat_kredensial
    from apps.pratama import katalog as pratama, pdf as p_pdf
    from apps.plkb import katalog as plkb, pdf as b_pdf
    from apps.pratama.models import FormulirPratama
    from apps.plkb.models import KredensialPLKB
    from apps.pratama.scoring import hitung as p_hitung
    from apps.plkb.scoring import hitung as b_hitung
    from apps.pratama.tests.test_pdf import IDENTITAS
    from apps.export_pdf.tests.official_pdf_checks import compact, generate_and_read_cells, verify_data_to_pdf
    from apps.export_pdf import overlay
    from apps.export_pdf.tests.test_overlay import isian_contoh

    reference = reference_audit(directory)
    w = Wilayah.objects.create(nama="KANWIL HIDDEN SENTINEL")
    office = KantorCabang.objects.create(wilayah=w, nama="OFFICE HIDDEN SENTINEL")
    old = {kind: original_generator(kind, "784aa20") for kind in ("pratama", "plkb")}
    client = Client()
    cases = {}
    for kind, cat, maximum, totals in (("pratama", pratama, 140, [4, 69, 70, 105, 106, 114, 140]),
                                       ("plkb", plkb, 242, [14, 120, 121, 181, 182, 228, 242])):
        scenarios = [(str(t), choices_for_total(cat, t)) for t in totals]
        for index in range(4):
            scenarios.append((f"option-{index}", {i["kode"]: i["pilihan"][index % len(i["pilihan"])]["kode"]
                              for i in (*cat.ITEM_SKOR, *cat.LEGALITAS)}))
        scenarios += [(name, choices_for_total(cat, maximum)) for name in ("long", "multiline", "empty-approval")]
        for label, answers in scenarios:
            allowed = {i["kode"] for i in (*cat.IDENTITAS, *cat.PENGESAHAN)}
            identity = {k: v for k, v in IDENTITAS.items() if k in allowed}
            if label == "long":
                identity.update(alamat=" ".join(f"Lokasi{n:02d} & <b>Sintetis</b> é ñ —" for n in range(32)),
                                tim_penilai="Tim Penilai Sintetis " * 10, kepala_kantor="Kepala Sintetis " * 12)
            if label == "multiline":
                identity["alamat"] = "\n".join(f"Lokasi{n:03d} Sintetis" for n in range(95))
            if label == "empty-approval":
                for field in ("tim_penilai", "kepala_kantor", "jabatan_tim", "kota_penilaian", "tanggal_penilaian"):
                    identity[field] = ""
            if kind == "pratama":
                f = Faskes.objects.create(wilayah=w, kantor=office, kode_faskes=f"HIDDEN-CODE-{label}",
                                          nama_faskes=f"KLINIK SINTETIS {label}", jenis_faskes="KLINIK")
                record = buat_kredensial(faskes=f, periode=2026)
                FormulirPratama.objects.filter(kredensial=record).update(identitas=identity, jawaban=answers, selesai=True, revisi=1)
                record.refresh_from_db()
                generate = lambda: p_pdf.bangun_pdf(record)
                result = p_hitung(answers)
                url = reverse("pratama:hasil", args=[record.pk])
                name = record.nama_faskes_snapshot
            else:
                record = KredensialPLKB.objects.create(wilayah=w, kantor=office, periode=2026,
                    nama=f"PLKB SINTETIS {label}", identitas=identity, jawaban=answers, selesai=True, revisi=1)
                generate = lambda: b_pdf.bangun_pdf(record)
                result = b_hitung(answers)
                url = reverse("plkb:hasil", args=[record.pk])
                name = record.nama
            before = snapshot()
            response = client.get(url)
            assert response.status_code == 200 and response.context["hasil"] == result
            html = response.content

            def only_select(execute, query, params, many, context):
                assert query.lstrip().upper().startswith("SELECT"), query
                return execute(query, params, many, context)

            with connection.execute_wrapper(only_select):
                content, tables = generate_and_read_cells(generate)
                old_content = old[kind].bangun_pdf(record)
            assert before == snapshot(), "Database changed during export"
            assert html == client.get(url).content, "HTML changed during export"
            cells = verify_data_to_pdf(tables, cat, answers, result)
            text = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(content)).pages)
            for hidden in (w.nama, office.nama, "HIDDEN-CODE", "Periode", "Kode Faskes", "Versi katalog", "Sumber:"):
                assert hidden not in text
            assert compact(name) in compact(text)
            for field, value in identity.items():
                if field in {"status_kepemilikan", "tanggal_penilaian"} or not value:
                    continue
                assert compact(value) in compact(text), (kind, label, field)
            assert "Kategori Kredensial: " + result["kategori"] in text
            assert text.count("(•)") == len(cat.ITEM_SKOR) + len(cat.LEGALITAS) + (2 if kind == "pratama" else 1)
            key = kind + "-" + label
            info = inspect_pdf(content, directory / f"{key}.pdf")
            assert all(c["a4_portrait"] and c["monochrome"] and c["nonblank"] and c["chars_outside_page"] == 0 for c in info["page_checks"])
            cells.update(result=result, identity=identity, answers=answers, pages=info["pages"],
                         layout=info["page_checks"], database_identical=True, select_only=True, html_identical=True,
                         html_sha256=hashlib.sha256(html).hexdigest(), old_pdf_sha256=hashlib.sha256(old_content).hexdigest(),
                         pdf_sha256=hashlib.sha256(content).hexdigest())
            cases[key] = cells
            if label in ("114", "228", "long"):
                (directory / f"{key}-before.pdf").write_bytes(old_content)
            print(f"PASS {key}: {info['pages']} pages; {result['total']}/{maximum} {result['kategori']}; {len(cells['scored'])} score + {len(cells['legal'])} legal indicators")

    template = ROOT / "templates/official/Formulir_Kredensial_PLKK_Rumah_Sakit.pdf"
    rs_data = overlay.buat_pdf(template.read_bytes(), isian_contoh(), footer="RS SINTETIS Halaman {halaman}/{jumlah}").data
    rs = inspect_pdf(rs_data, directory / "rs-output.pdf")
    previous = json.loads((ROOT / "docs/pdf-design-review/after/report.json").read_text(encoding="utf-8"))
    assert rs["canonical_text"] == previous["rs_output"]["canonical_text"]
    assert [p["render_sha256"] for p in rs["page_checks"]] == [p["render_sha256"] for p in previous["rs_output"]["page_checks"]]
    for path, checksum in previous["rs_hashes"].items():
        assert hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == checksum
    report = dict(status="PASS", references=reference, cases=cases, rs_identical=True,
                  database="fresh local SQLite only", no_migrations_created=True)
    summary = dict(status="PASS", cases=len(cases), pages=sum(c["pages"] for c in cases.values()),
                   rs_identical=True, references={k: {f: v[f] for f in ("source", "pages", "sha256", "page_sizes")}
                                                 for k, v in reference.items()},
                   results={k: {f: c[f] for f in ("pages", "total", "maximum", "category", "database_identical", "select_only", "html_identical")}
                            for k, c in cases.items()})
    (directory / "audit.json").write_text(json.dumps(report, default=str, indent=2, ensure_ascii=False), encoding="utf-8")
    (directory / "summary.json").write_text(json.dumps(summary, default=str, indent=2), encoding="utf-8")
    return report


def publish(directory, output):
    assert output.is_dir()
    shutil.copy2(directory / "audit.json", output / "audit.json")
    shutil.copy2(directory / "summary.json", output / "summary.json")
    for source in directory.glob("*.png"):
        if "contact" in source.stem or any(source.stem.startswith(prefix) for prefix in ("pratama-114-", "plkb-228-", "pratama-long-", "plkb-long-", "reference-")):
            shutil.copy2(source, output / source.name)
    for name in ("pratama-114", "plkb-228", "pratama-long", "plkb-long"):
        for suffix in (".pdf", "-before.pdf"):
            shutil.copy2(directory / (name + suffix), output / (name + suffix))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--publish", type=Path)
    args = parser.parse_args()
    directory = bootstrap(args.output)
    # A test request needs context capture but never a running HTTP server.
    from django.test.utils import setup_test_environment
    setup_test_environment()
    result = run(directory)
    if args.publish:
        publish(directory, args.publish)
    print(f"PASS: {len(result['cases'])} scenarios; immutable RS; data-to-PDF cells verified. Evidence: {directory}")


if __name__ == "__main__":
    main()
