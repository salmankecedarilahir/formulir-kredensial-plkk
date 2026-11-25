"""Bangkitkan Postman Collection + Environment keamanan PLKK (security/postman/). Jalankan ulang setelah mengubah daftar uji.

    python scripts/security/buat_postman.py

Collection TIDAK memuat token, cookie, sandi, atau URL Production: semua nilai identitas adalah variabel environment yang diisi
runner (scripts/security/jalankan_postman.py) saat run lokal dengan data sintetis. Cookie dikelola manual (disableCookies) agar
setiap identitas (anonim, browser A, browser B, plkkmonitor, akun lain) terpisah tegas.
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "security" / "postman"

UMUM = r"""
pm.test("[umum] header keamanan lengkap", function () {
  pm.expect(pm.response.headers.get("X-Content-Type-Options"), "nosniff").to.eql("nosniff");
  pm.expect(pm.response.headers.get("X-Frame-Options"), "X-Frame-Options").to.eql("DENY");
  const csp = pm.response.headers.get("Content-Security-Policy") || "";
  ["default-src 'self'", "script-src 'self'", "frame-ancestors 'none'", "object-src 'none'"].forEach(a => pm.expect(csp).to.include(a));
  pm.expect(pm.response.headers.get("Permissions-Policy") || "").to.include("camera=()");
});
pm.test("[umum] tanpa CORS terbuka", function () {
  pm.expect(pm.response.headers.has("Access-Control-Allow-Origin")).to.be.false;
});
pm.test("[umum] tanpa kebocoran informasi (traceback/secret/stack)", function () {
  const t = pm.response.text();
  ["Traceback", "DJANGO_SECRET_KEY", "django.core.exceptions", "File \"/", "psycopg", "OperationalError", "vercel_blob_rw_",
   "DATABASE_URL", "BLOB_READ_WRITE_TOKEN", "HAPUS_DRAFT_SECRET", "Exception Value"].forEach(s => pm.expect(t).to.not.include(s));
  pm.expect([500, 501, 502, 504], "bukan galat server").to.not.include(pm.response.code);
});
pm.test("[umum] halaman dinamis tidak disimpan cache bersama", function () {
  const cc = pm.response.headers.get("Cache-Control") || "";
  pm.expect(cc).to.match(/no-store|private/);
});
"""


def script(kode):
    return {"listen": "test", "script": {"type": "text/javascript", "exec": kode.strip("\n").split("\n")}}


def pre(kode):
    return {"listen": "prerequest", "script": {"type": "text/javascript", "exec": kode.strip("\n").split("\n")}}


def status(*kode):
    daftar = ", ".join(str(k) for k in kode)
    return f'pm.test("status {daftar}", function () {{ pm.expect(pm.response.code).to.be.oneOf([{daftar}]); }});'


def req(nama, metode, path, kode, *, base="baseOn", cookie=None, body=None, tes="", header=None, prakode=""):
    headers = [{"key": "Cookie", "value": cookie}] if cookie else []
    headers += [{"key": k, "value": v} for k, v in (header or {}).items()]
    item = {"name": nama, "request": {"method": metode, "header": headers, "url": "{{" + base + "}}" + path},
            "event": [script(status(*kode) + "\n" + tes)]}
    if prakode:
        item["event"].append(pre(prakode))
    if body is not None:
        item["request"]["body"] = {"mode": "urlencoded",
                                   "urlencoded": [{"key": k, "value": v, "type": "text"} for k, v in body.items()]}
    return item


SET_COOKIE = r"""
function ambilCookie(nama) {
  const h = pm.response.headers.all().filter(x => x.key.toLowerCase() === "set-cookie").map(x => x.value);
  for (const v of h) { const m = v.match(new RegExp("^" + nama + "=([^;]*)")); if (m) return {nilai: m[1], mentah: v}; }
  return null;
}
"""

CSRF_DARI_FORM = SET_COOKIE + r"""
const c = ambilCookie("csrftoken");
const m = pm.response.text().match(/name="csrfmiddlewaretoken" value="([^"]+)"/);
pm.test("form memuat token CSRF", function () { pm.expect(m).to.not.be.null; pm.expect(c).to.not.be.null; });
pm.environment.set("{var}Csrf", m ? m[1] : "");
pm.environment.set("{var}CsrfCookie", c ? c.nilai : "");
"""

SESI_DARI_LOGIN = SET_COOKIE + r"""
const s = ambilCookie("sessionid");
pm.test("cookie sesi HttpOnly + SameSite=Lax", function () {
  pm.expect(s, "Set-Cookie sessionid").to.not.be.null;
  pm.expect(s.mentah).to.match(/HttpOnly/i);
  pm.expect(s.mentah).to.match(/SameSite=Lax/i);
});
pm.test("session fixation dicegah: kunci sesi baru", function () { pm.expect(s.nilai).to.not.eql("{fiks}"); });
pm.environment.set("{var}Sesi", s ? s.nilai : "");
const c2 = ambilCookie("csrftoken");
if (c2) { pm.environment.set("{var}CsrfCookie", c2.nilai); }
"""


def login(var, pintu, user_var, pass_var, *, ip, base="baseOn", fiks="sesi-fiksasi-palsu-0000000000"):
    url = "/pemeliharaan/masuk/" if pintu == "pemeliharaan" else "/{{prefix}}/masuk/"
    return [
        req(f"{var}: buka halaman masuk ({pintu})", "GET", url, (200,), base=base, tes=CSRF_DARI_FORM.replace("{var}", var)),
        req(f"{var}: masuk ({pintu}) dengan sesi fiksasi palsu", "POST", url, (302,), base=base,
            cookie="csrftoken={{" + var + "CsrfCookie}}; sessionid=" + fiks,
            header={"X-Real-IP": ip}, body={"csrfmiddlewaretoken": "{{" + var + "Csrf}}", "username": "{{" + user_var + "}}",
                                            "password": "{{" + pass_var + "}}"},
            tes=SESI_DARI_LOGIN.replace("{var}", var).replace("{fiks}", fiks)),
    ]


def sesi(var):
    return "sessionid={{" + var + "Sesi}}; csrftoken={{" + var + "CsrfCookie}}"


TANPA_SCRIPT_REFLEKSI = 'pm.test("input tidak direfleksikan mentah", function () { pm.expect(pm.response.text()).to.not.include("<script>alert(7)"); });'
JSON_GALAT = 'pm.test("galat JSON terkendali", function () { pm.expect(pm.response.json()).to.have.property("error"); });'
CABANG = "plkk_pemilik={{tokenA}}"
CABANG_B = "plkk_pemilik={{tokenB}}"


def folder_on_anonim():
    items = []
    for nama, metode, path in [
        ("dashboard", "GET", "/"), ("buat kredensial", "GET", "/kredensial/baru/"), ("detail RS", "GET", "/kredensial/{{kA}}/"),
        ("unduh dokumen privat", "GET", "/kredensial/{{kA}}/legalitas/dokumen/{{dokA}}/unduh/"),
        ("unduh export PDF", "GET", "/kredensial/{{kA}}/dokumen-akhir/v1/unduh/"),
        ("Pratama", "GET", "/kredensial/{{kA}}/pratama/"), ("PLKB", "GET", "/plkb/{{plkbA}}/hasil/"),
        ("API faskes", "GET", "/faskes/api/faskes/?wilayah={{wilayahA}}"), ("API kantor", "GET", "/faskes/api/kantor/?wilayah={{wilayahA}}"),
        ("submit tanpa CSRF", "POST", "/kredensial/baru/"), ("autosave identitas", "POST", "/kredensial/{{kA}}/identitas/"),
        ("upload dokumen", "POST", "/kredensial/{{kA}}/legalitas/dokumen/sip/upload/"),
        ("generate PDF", "POST", "/kredensial/{{kA}}/dokumen-akhir/generate/"), ("hapus draft", "POST", "/kredensial/{{kA}}/hapus/"),
        ("dashboard Monitoring", "GET", "/{{prefix}}/"), ("ekspor data Monitoring", "GET", "/{{prefix}}/ekspor/data/?job=x&bagian=1"),
        ("ZIP per Kanwil", "GET", "/{{prefix}}/download-semua-formulir/"),
        ("mulai ZIP per Kanwil", "POST", "/{{prefix}}/download-semua-formulir/mulai/"),
        ("Hapus Draft Monitoring", "POST", "/{{prefix}}/draft/KREDENSIAL/{{kA}}/hapus/"),
        ("admin Django", "GET", "/admin/"), ("login Google", "GET", "/akun/masuk/"), ("PUT", "PUT", "/"), ("DELETE", "DELETE", "/kredensial/{{kA}}/"),
        ("traversal static", "GET", "/static/../kredensial/{{kA}}/"), ("traversal ter-encode", "GET", "/static/..%2fkredensial/{{kA}}/"),
        ("method override", "GET", "/kredensial/{{kA}}/"),
    ]:
        header = {"X-HTTP-Method-Override": "GET", "X-Original-URL": "/sehat/"} if nama == "method override" else None
        items.append(req(f"anonim: {nama} -> 503", metode, path, (503,) if "traversal" not in nama else (503, 404), header=header))
        if metode == "GET" and "traversal" not in nama and nama != "method override":
            items.append(req(f"cookie cabang: {nama} -> 503", metode, path, (503,), cookie=CABANG))
    items.append(req("health check /sehat/ tanpa data", "GET", "/sehat/", (200,),
                     tes='pm.test("hanya status ok", function () { pm.expect(pm.response.json()).to.eql({status: "ok"}); });'))
    items.append(req("open redirect: next ke situs luar diabaikan", "GET", "/pemeliharaan/masuk/?next=https://penyerang.invalid/", (200,),
                     tes='pm.test("next luar tidak dibawa", function () { pm.expect(pm.response.text()).to.not.include("penyerang.invalid"); });'))
    items.append(req("halaman masuk pemeliharaan tidak membocorkan awalan Monitoring", "GET", "/pemeliharaan/masuk/", (200,),
                     tes='pm.test("awalan tidak tampil", function () { pm.expect(pm.response.text()).to.not.include(pm.environment.get("prefix")); });'))
    return {"name": "01 Pemeliharaan ON - anonim & cookie cabang (auth bypass, maintenance bypass)", "item": items}


def folder_on_admin():
    s = sesi("admin")
    csrf = "{{adminCsrfCookie}}"  # setelah login token CSRF diputar: pakai nilai cookie baru (Django menerima secret tanpa mask)
    items = login("admin", "pemeliharaan", "adminUser", "adminPass", ip="192.0.2.10")
    items += [
        req("admin: dashboard aplikasi", "GET", "/", (200,), cookie=s),
        req("admin: kredensial milik browser lain tetap 404 (kepemilikan berlaku)", "GET", "/kredensial/{{kA}}/", (404,), cookie=s),
        req("admin: dokumen milik browser lain 404", "GET", "/kredensial/{{kA}}/legalitas/dokumen/{{dokA}}/unduh/", (404,), cookie=s),
        req("admin: PLKB browser lain 404", "GET", "/plkb/{{plkbA}}/hasil/", (404,), cookie=s),
        req("admin: hapus pengajuan tetap ditolak (503)", "GET", "/kredensial/{{kA}}/hapus/", (503,), cookie=s),
        req("admin: login Google ditolak (503)", "GET", "/akun/masuk/", (503,), cookie=s),
        req("admin: Monitoring Nasional", "GET", "/{{prefix}}/", (200,), cookie=s),
        req("admin: halaman ZIP per Kanwil", "GET", "/{{prefix}}/download-semua-formulir/", (200,), cookie=s),
        req("admin: ekspor data job palsu -> 404 JSON", "GET", "/{{prefix}}/ekspor/data/?job=00000000-0000-0000-0000-000000000000&bagian=1",
            (404,), cookie=s),
        req("admin: Hapus Draft Monitoring POST diblokir pemeliharaan", "POST", "/{{prefix}}/draft/KREDENSIAL/{{kA}}/hapus/", (503,),
            cookie=s, body={"csrfmiddlewaretoken": csrf, "konfirmasi": "on"}),
        req("admin: POST tanpa token CSRF -> 403", "POST", "/kredensial/baru/", (403,), cookie=s, body={"periode": "2027"}),
        req("admin: POST token CSRF salah -> 403", "POST", "/kredensial/baru/", (403,), cookie=s,
            body={"csrfmiddlewaretoken": "a" * 64}),
        req("admin: metode TRACE -> 405", "TRACE", "/", (405,), cookie=s),
        req("admin: ID raksasa -> 404 (bukan 500)", "GET", "/kredensial/9999999999999999999999999/", (404,), cookie=s),
        req("admin: keluar (POST + CSRF)", "POST", "/pemeliharaan/keluar/", (302,), cookie=s, body={"csrfmiddlewaretoken": csrf}),
        req("admin: cookie sesi lama setelah keluar ditolak (hijack replay)", "GET", "/", (503,), cookie=s),
        req("sesi kedaluwarsa (batas diam) tidak memberi akses aplikasi", "GET", "/", (503,), cookie="sessionid={{sesiKedaluwarsa}}"),
    ]
    return {"name": "02 Pemeliharaan ON - plkkmonitor (sesi, CSRF, kepemilikan, rute terlarang)", "item": items}


def folder_on_lain():
    s = sesi("pemantau")
    items = login("pemantau", "monitoring", "pemantauUser", "pemantauPass", ip="192.0.2.20")
    items += [
        req("akun Monitoring non-allowlist: aplikasi 503", "GET", "/", (503,), cookie=s),
        req("akun Monitoring non-allowlist: Monitoring 503 saat pemeliharaan", "GET", "/{{prefix}}/", (503,), cookie=s),
        req("akun Monitoring non-allowlist: ekspor 503", "GET", "/{{prefix}}/ekspor/", (503,), cookie=s),
    ]
    items += [
        req("superuser tanpa izin eksplisit: halaman masuk", "GET", "/{{prefix}}/masuk/", (200,), tes=CSRF_DARI_FORM.replace("{var}", "super")),
        req("superuser tanpa izin eksplisit: masuk Monitoring DITOLAK", "POST", "/{{prefix}}/masuk/", (200,),
            cookie="csrftoken={{superCsrfCookie}}", header={"X-Real-IP": "192.0.2.30"},
            body={"csrfmiddlewaretoken": "{{superCsrf}}", "username": "{{superUser}}", "password": "{{superPass}}"},
            tes='pm.test("pesan generik", function () { pm.expect(pm.response.text()).to.include("Username atau password salah"); });'),
    ]
    # Brute force: 5 gagal / klien lalu 429 (sandi benar pun ditolak); 10 gagal / akun dari IP berbeda lalu 429.
    items.append(req("brute force: halaman masuk", "GET", "/{{prefix}}/masuk/", (200,), tes=CSRF_DARI_FORM.replace("{var}", "bf")))
    for i in range(1, 6):
        items.append(req(f"brute force klien: gagal ke-{i}", "POST", "/{{prefix}}/masuk/", (200,), cookie="csrftoken={{bfCsrfCookie}}",
                         header={"X-Real-IP": "198.51.100.250"},
                         body={"csrfmiddlewaretoken": "{{bfCsrf}}", "username": "{{korbanUser}}", "password": "salah-" + str(i)}))
    items.append(req("brute force klien: percobaan ke-6 -> 429", "POST", "/{{prefix}}/masuk/", (429,), cookie="csrftoken={{bfCsrfCookie}}",
                     header={"X-Real-IP": "198.51.100.250"},
                     body={"csrfmiddlewaretoken": "{{bfCsrf}}", "username": "pengguna-lain", "password": "apa-saja"}))
    for i in range(1, 6):
        items.append(req(f"brute force terdistribusi: gagal dari IP lain ke-{i}", "POST", "/{{prefix}}/masuk/", (200,),
                         cookie="csrftoken={{bfCsrfCookie}}", header={"X-Real-IP": f"203.0.113.{i}"},
                         body={"csrfmiddlewaretoken": "{{bfCsrf}}", "username": "{{korbanUser}}", "password": "salah-ip-" + str(i)}))
    items.append(req("brute force terdistribusi: SANDI BENAR dari IP baru -> 429 (akun terkunci)", "POST", "/{{prefix}}/masuk/", (429,),
                     cookie="csrftoken={{bfCsrfCookie}}", header={"X-Real-IP": "203.0.113.99"},
                     body={"csrfmiddlewaretoken": "{{bfCsrf}}", "username": "{{korbanUser}}", "password": "{{korbanPass}}"}))
    return {"name": "03 Pemeliharaan ON - akun lain, superuser, brute force", "item": items}


def folder_off_idor():
    b = "baseOff"
    items = login("pemilikA", "monitoring", "adminUser", "adminPass", ip="192.0.2.40", base=b)[:1]  # hanya ambil token CSRF form
    items += [
        req("browser A: detail miliknya", "GET", "/kredensial/{{kA}}/", (200,), base=b, cookie=CABANG),
        req("browser A: unduh dokumen miliknya", "GET", "/kredensial/{{kA}}/legalitas/dokumen/{{dokA}}/unduh/", (200,), base=b, cookie=CABANG,
            tes='pm.test("PDF privat no-store + nosniff", function () { pm.expect(pm.response.headers.get("Content-Type")).to.include("application/pdf"); pm.expect(pm.response.headers.get("Cache-Control")).to.include("no-store"); });'),
    ]
    for nama, metode, path in [
        ("detail RS browser B", "GET", "/kredensial/{{kB}}/"), ("identitas B", "GET", "/kredensial/{{kB}}/identitas/"),
        ("legalitas B", "GET", "/kredensial/{{kB}}/legalitas/"), ("SDM B", "GET", "/kredensial/{{kB}}/sdm/"),
        ("Sarpras B", "GET", "/kredensial/{{kB}}/sarana-prasarana/"), ("Aspek lain B", "GET", "/kredensial/{{kB}}/aspek-lainnya/"),
        ("review/skor B", "GET", "/kredensial/{{kB}}/review/"), ("Pratama B", "GET", "/kredensial/{{kB}}/pratama/hasil/"),
        ("dokumen B lewat URL B", "GET", "/kredensial/{{kB}}/legalitas/dokumen/{{dokB}}/unduh/"),
        ("dokumen B lewat URL kredensial A (tukar ID)", "GET", "/kredensial/{{kA}}/legalitas/dokumen/{{dokB}}/unduh/"),
        ("export PDF B", "GET", "/kredensial/{{kB}}/dokumen-akhir/v1/unduh/"), ("PDF bertanda tangan B", "GET", "/kredensial/{{kB}}/dokumen-akhir/v1/bertanda-tangan/r1/unduh/"),
        ("PLKB browser B", "GET", "/plkb/{{plkbB}}/hasil/"), ("PDF PLKB browser B", "GET", "/plkb/{{plkbB}}/pdf/"),
        ("kredensial lama tanpa pemilik", "GET", "/kredensial/{{kTanpaPemilik}}/"),
        ("ubah jawaban/identitas B (POST + CSRF)", "POST", "/kredensial/{{kB}}/identitas/"),
        ("upload ke B", "POST", "/kredensial/{{kB}}/legalitas/dokumen/sip/upload/"), ("generate PDF B", "POST", "/kredensial/{{kB}}/dokumen-akhir/generate/"),
        ("hapus pengajuan B", "POST", "/kredensial/{{kB}}/hapus/"), ("ubah PLKB B", "POST", "/plkb/{{plkbB}}/formulir/"),
    ]:
        body = {"csrfmiddlewaretoken": "{{pemilikACsrfCookie}}", "aksi": "simpan"} if metode == "POST" else None
        cookie = CABANG + ("; csrftoken={{pemilikACsrfCookie}}" if metode == "POST" else "")
        items.append(req(f"IDOR browser A -> {nama}: 404", metode, path, (404,), base=b, cookie=cookie, body=body))
    items.append(req("IDOR tanpa cookie pemilik -> 404", "GET", "/kredensial/{{kA}}/", (404,), base=b))
    items.append(req("cookie pemilik berformat salah -> 404", "GET", "/kredensial/{{kA}}/", (404,), base=b, cookie="plkk_pemilik=%27%20OR%201%3D1--"))
    items.append(req("browser B: miliknya sendiri tetap 200", "GET", "/kredensial/{{kB}}/", (200,), base=b, cookie=CABANG_B))
    return {"name": "04 Pemeliharaan OFF - IDOR/BOLA antar browser (RS, Pratama, PLKB, dokumen, export, hapus)", "item": items}


def folder_off_input():
    b = "baseOff"
    items = [
        req("SQLi di parameter wilayah -> 400", "GET", "/faskes/api/faskes/?wilayah=1%20OR%201=1", (400,), base=b, tes=JSON_GALAT),
        req("SQLi kutip -> 400", "GET", "/faskes/api/kantor/?wilayah=1%27--", (400,), base=b, tes=JSON_GALAT),
        req("wilayah raksasa -> 400", "GET", "/faskes/api/faskes/?wilayah=99999999999999999999999", (400,), base=b, tes=JSON_GALAT),
        req("kantor bukan angka -> 400", "GET", "/faskes/api/faskes/?wilayah={{wilayahA}}&kantor=abc", (400,), base=b, tes=JSON_GALAT),
        req("ID pengajuan bukan angka -> 404", "GET", "/kredensial/abc/", (404,), base=b, cookie=CABANG),
        req("ID pengajuan negatif -> 404", "GET", "/kredensial/-1/", (404,), base=b, cookie=CABANG),
        req("ID pengajuan raksasa -> 404 (dulu 500)", "GET", "/kredensial/9999999999999999999999999/", (404,), base=b, cookie=CABANG),
        req("UUID PLKB rusak -> 404", "GET", "/plkb/00000000-zzzz/hasil/", (404,), base=b, cookie=CABANG),
        req("XSS reflektif di query baca", "GET", "/kredensial/{{kA}}/legalitas/?baca=%3Cscript%3Ealert(7)%3C/script%3E", (200, 302), base=b,
            cookie=CABANG, tes=TANPA_SCRIPT_REFLEKSI),
        req("XSS reflektif di halaman 404", "GET", "/%3Cscript%3Ealert(7)%3C/script%3E/", (404,), base=b, tes=TANPA_SCRIPT_REFLEKSI),
        req("metode DELETE tanpa CSRF di detail -> 403/405", "DELETE", "/kredensial/{{kA}}/", (403, 405), base=b, cookie=CABANG),
        req("POST ke review (hanya GET) -> 405 / 403 CSRF", "POST", "/kredensial/{{kA}}/review/", (405, 403), base=b, cookie=CABANG),
        req("PUT ke unduh dokumen -> 405", "PUT", "/kredensial/{{kA}}/legalitas/dokumen/{{dokA}}/unduh/", (405, 403), base=b, cookie=CABANG),
        req("halaman tidak ada -> 404 tanpa detail debug", "GET", "/tidak-ada-sama-sekali/", (404,), base=b,
            tes='pm.test("tanpa daftar URLconf", function () { pm.expect(pm.response.text()).to.not.include("URLconf"); });'),
        req("CORS preflight dari origin luar tanpa ACAO", "OPTIONS", "/faskes/api/faskes/?wilayah=1", (200, 400, 405), base=b,
            header={"Origin": "https://penyerang.invalid", "Access-Control-Request-Method": "POST"}),
        req("Host header palsu -> 400", "GET", "/", (400,), base=b, header={"Host": "penyerang.invalid"}),
    ]
    return {"name": "05 Pemeliharaan OFF - validasi input, injeksi, metode, error, host header", "item": items}


def folder_off_monitoring():
    b = "baseOff"
    items = [req(f"Monitoring tanpa login: {n} -> 302 ke masuk", "GET", p, (302,), base=b,
                 tes='pm.test("dialihkan ke halaman masuk", function () { pm.expect(pm.response.headers.get("Location")).to.include("/masuk/"); });')
             for n, p in [("dashboard", "/{{prefix}}/"), ("Kanwil", "/{{prefix}}/kanwil/{{wilayahA}}/"),
                          ("ekspor", "/{{prefix}}/ekspor/"), ("ZIP per Kanwil", "/{{prefix}}/download-semua-formulir/"),
                          ("data ekspor", "/{{prefix}}/ekspor/data/?job=x&bagian=1"),
                          ("Hapus Draft", "/{{prefix}}/draft/KREDENSIAL/{{kA}}/hapus/")]]
    items.append(req("Monitoring: POST mulai ekspor tanpa CSRF -> 403", "POST", "/{{prefix}}/ekspor/mulai/", (403, 302), base=b))
    items.append(req("Monitoring: keluar via GET tidak diizinkan -> 405", "GET", "/{{prefix}}/keluar/", (405,), base=b))
    return {"name": "06 Pemeliharaan OFF - Monitoring Nasional tanpa login", "item": items}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    collection = {
        "info": {"name": "PLKK-Security", "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
                 "description": "Uji keamanan API/endpoint Kredensialing PLKK. HANYA untuk server lokal/uji terisolasi dengan data "
                                "sintetis (scripts/security/jalankan_postman.py). Jangan diarahkan ke Production."},
        "protocolProfileBehavior": {"disableCookies": True, "followRedirects": False},
        "event": [script(UMUM)],
        "item": [folder_on_anonim(), folder_on_admin(), folder_on_lain(), folder_off_idor(), folder_off_input(), folder_off_monitoring()],
    }
    kosong = ["kA", "kB", "kTanpaPemilik", "dokA", "dokB", "plkbA", "plkbB", "wilayahA", "tokenA", "tokenB", "adminUser", "adminPass",
              "pemantauUser", "pemantauPass", "superUser", "superPass", "korbanUser", "korbanPass", "sesiKedaluwarsa"]
    env = {"name": "PLKK-Test (lokal, data sintetis)", "values": [
        {"key": "baseOn", "value": "http://127.0.0.1:18081", "enabled": True},
        {"key": "baseOff", "value": "http://127.0.0.1:18082", "enabled": True},
        {"key": "prefix", "value": "bpjstkoklokem", "enabled": True},
        *[{"key": k, "value": "", "enabled": True, **({"type": "secret"} if "Pass" in k or k.startswith(("token", "sesi")) else {})}
          for k in kosong]]}
    (OUT / "PLKK-Security.postman_collection.json").write_text(json.dumps(collection, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (OUT / "PLKK-Test.postman_environment.json").write_text(json.dumps(env, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    jumlah = sum(len(f["item"]) for f in collection["item"])
    print(f"Collection: {jumlah} request dalam {len(collection['item'])} folder -> {OUT}")


if __name__ == "__main__":
    main()
