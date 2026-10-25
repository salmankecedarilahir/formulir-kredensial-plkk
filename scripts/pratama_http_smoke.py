"""HTTP smoke khusus demo sintetis loopback yang sudah diinisialisasi. Tidak menerima hostname/URL."""
import argparse
from html.parser import HTMLParser
from http.cookiejar import CookieJar
import json
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from urllib.request import build_opener, HTTPCookieProcessor, HTTPRedirectHandler, ProxyHandler


class Fields(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.inputs = {}
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "input" and a.get("name"):
            self.inputs[a["name"]] = a.get("value", "")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8025)
    parser.add_argument("--periode", type=int, default=2026)
    args = parser.parse_args()
    assert 1024 <= args.port <= 65535 and 2000 <= args.periode <= 2100
    base = f"http://127.0.0.1:{args.port}"

    def check_url(url):
        u = urlsplit(url)
        if (u.scheme, u.hostname, u.port) != ("http", "127.0.0.1", args.port) or u.username or u.password:
            raise RuntimeError("Hanya server demo loopback yang boleh diakses.")

    class LocalRedirect(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            check_url(newurl)
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    opener = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()), LocalRedirect())

    def get(path, data=None):
        url = base + path
        check_url(url)
        with opener.open(url, data=urlencode(data).encode() if data else None, timeout=15) as r:
            check_url(r.url)
            return r.url, r.read().decode()

    _, dashboard = get("/")
    if "DEMO LOKAL — DATA SINTETIS." not in dashboard:
        raise RuntimeError("Banner database sintetis tidak ditemukan; tidak melakukan POST.")
    _, offices = get("/faskes/api/kantor/?wilayah=1")
    offices = json.loads(offices)["results"]
    if len(offices) != 1 or offices[0]["nama"] != "KANTOR DEMO SINTETIS":
        raise RuntimeError("Fixture kantor tidak sesuai; tidak melakukan POST.")
    kantor = offices[0]["id"]
    _, rows = get(f"/faskes/api/faskes/?wilayah=1&kantor={kantor}")
    rows = json.loads(rows)["results"]
    if len(rows) != 6 or {r["kode"] for r in rows} != {f"DEMO25-{i:02}" for i in range(1, 7)}:
        raise RuntimeError("Fixture faskes tidak sesuai; tidak melakukan POST.")
    catalog = json.loads((Path(__file__).resolve().parents[1] / "apps/pratama/workbook.json").read_text(encoding="utf-8"))
    results = []
    for r in sorted(rows, key=lambda r: r["kode"]):
        _, html = get("/kredensial/baru/")
        token = Fields(html).inputs["csrfmiddlewaretoken"]
        url, html = get("/kredensial/baru/", dict(csrfmiddlewaretoken=token, wilayah="1", kantor=kantor,
                                               faskes=r["id"], periode=args.periode))
        if r["jenis"] == "BELUM_DIVERIFIKASI":
            assert url.endswith("/kredensial/baru/") and "belum diverifikasi" in html
            results.append(dict(jenis=r["jenis"], result="REJECTED_WITHOUT_GUESSING"))
            continue
        expected = "/identitas/" if r["jenis"] == "RUMAH_SAKIT" else "/pratama/"
        assert url.endswith(expected), "Routing tidak sesuai atau periode sudah ada; tidak mengulang otomatis."
        pk = int(urlsplit(url).path.split("/")[2])
        if r["jenis"] == "RUMAH_SAKIT":
            results.append(dict(jenis=r["jenis"], pk=pk, result="RS_FORM_OPENED"))
            continue
        fields = Fields(html).inputs
        data = {i["kode"]: "Contoh sintetis" for i in catalog["identitas"]}
        data.update(csrfmiddlewaretoken=fields["csrfmiddlewaretoken"], revisi=fields["revisi"], aksi="selesai",
                    email="klinik@example.test", email_pemilik="pemilik@example.test", kode_pos="00123",
                    nomor_telepon="081200000001", telepon_dokter="081200000002", telepon_pemilik="081200000003",
                    npwp="01.234.567.8-901.000", status_kepemilikan="Swasta")
        data.update({i["kode"]: "YA" for i in catalog["legalitas"]})
        for a in catalog["aspek"]:
            data.update({i["kode"]: max(i["pilihan"], key=lambda p: p["skor"])["kode"] for i in a["items"]})
        url, html = get(f"/kredensial/{pk}/pratama/", data)
        assert url.endswith("/hasil/") and "Total 140 / 140" in html and "Kategori A" in html
        _, reopened = get(f"/kredensial/{pk}/pratama/")
        assert 'value="klinik@example.test"' in reopened
        results.append(dict(jenis=r["jenis"], pk=pk, result="SAVED_REOPENED_140_A"))
    print(json.dumps(dict(host="127.0.0.1", port=args.port, periode=args.periode, results=results)))


if __name__ == "__main__":
    main()
