"""Pindai SELURUH riwayat Git (semua ref, setiap blob yang pernah ada) untuk secret. Dipakai lokal dan CI (.github/workflows/security.yml).

    python scripts/security/scan_git_history.py [repo] [--index]  # exit 1 bila ada temuan

Tidak pernah mencetak nilai secret: hanya jenis pola, sidik SHA-256 12 hex nilai, commit blob (pendek), dan path.
Pola berkeyakinan tinggi (token Blob/GitHub/Google/AWS, sandi Neon `npg_`, private key) dipindai di SEMUA berkas termasuk test.
Pola generik (assignment sandi/secret, URL PostgreSQL bersandi) dilewati untuk berkas test dan nilai placeholder dokumentasi.
Juga gagal bila berkas bernama sensitif (.env, *.sqlite3, *.dump, *.pem, *.key, *.xlsx, *.csv) pernah ter-commit.
"""

import argparse
import hashlib
import re
import subprocess
import sys
from collections import defaultdict

TINGGI = {
    "vercel_blob_token": re.compile(rb"vercel_blob_rw_[A-Za-z0-9]{8,}_[A-Za-z0-9_-]{16,}"),
    "neon_password_npg": re.compile(rb"npg_[A-Za-z0-9]{10,}"),
    "google_client_secret": re.compile(rb"GOCSPX-[A-Za-z0-9_-]{20,}"),
    "github_token": re.compile(rb"(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}"),
    "aws_access_key": re.compile(rb"AKIA[0-9A-Z]{16}"),
    "private_key": re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----"),
    "slack_webhook": re.compile(rb"https://hooks\.slack\.com/services/[A-Za-z0-9/]+"),
}
GENERIK = {
    "postgres_url_dengan_sandi": re.compile(rb"postgres(?:ql)?://[^\s:/@'\"]+:([^\s@'\"]{6,})@[^\s'\"]+"),
    "django_secret_assign": re.compile(rb"(?:DJANGO_SECRET_KEY|SECRET_KEY)[ \t]*[=:][ \t]*['\"]?([^\s'\"#]{20,})"),
    "hapus_pin_assign": re.compile(rb"HAPUS_DRAFT_SECRET[ \t]*[=:][ \t]*['\"]?([0-9]{10})\b"),
    "password_assign": re.compile(rb"(?i)\b(?:password|passwd|sandi|PGPASSWORD|POSTGRES_PASSWORD)[ \t]*[=:][ \t]*['\"]([^'\"\s]{8,})['\"]"),
}
PLACEHOLDER = re.compile(rb"(?i)(ganti|contoh|example|dummy|placeholder|changeme|xxxx|your[-_]|isi[-_]|dev-only|ci-only|synthetic|"
                         rb"sintetis|fiktif|uji|palsu|fake|0012345678|\$\{|<|\{\{|^PASSWORD$|^PA$|insecure)")
BERKAS_TEST = re.compile(r"(^|/)(tests?/|test_[^/]*\.py$|tests\.py$|conftest\.py$)")
BERKAS_SENSITIF = re.compile(r"(?i)(^|/)(\.env(\.(?!example$)[^/]*)?|[^/]*\.(sqlite3?|db|dump|pem|key|xlsx|xls|csv|p12|pfx))$")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("repo", nargs="?", default=".")
    parser.add_argument("--index", action="store_true", help="sertakan snapshot Git index yang akan di-commit")
    args = parser.parse_args()

    def git(*perintah, masukan=None):
        return subprocess.run(["git", "-C", args.repo, *perintah], input=masukan, capture_output=True, check=True).stdout

    blobs = defaultdict(set)
    for line in git("rev-list", "--all", "--objects").decode("utf-8", "replace").splitlines():
        sha, _, path = line.partition(" ")
        if path:
            blobs[sha].add(path)
    if args.index:
        for entri in git("ls-files", "--stage", "-z").decode("utf-8", "replace").split("\0"):
            if entri:
                meta, path = entri.split("\t", 1)
                _, sha, _ = meta.split()
                blobs[sha].add(path)
    info = {}
    for row in git("cat-file", "--batch-check", masukan="\n".join(blobs).encode()).decode().splitlines():
        sha, tipe, ukuran = row.split()
        info[sha] = (tipe, int(ukuran))
    temuan, sensitif, dipindai = defaultdict(list), set(), 0
    with subprocess.Popen(["git", "-C", args.repo, "cat-file", "--batch"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE) as batch:
        for sha, paths in blobs.items():
            tipe, ukuran = info[sha]
            if tipe != "blob":
                continue
            sensitif |= {p for p in paths if BERKAS_SENSITIF.search(p)}
            if ukuran > 20 * 1024 * 1024:
                continue
            batch.stdin.write(sha.encode("ascii") + b"\n")
            batch.stdin.flush()
            if batch.stdout.readline().split() != [sha.encode("ascii"), b"blob", str(ukuran).encode("ascii")]:
                raise RuntimeError("Metadata cat-file tidak cocok dengan objek Git.")
            data = batch.stdout.read(ukuran)
            if len(data) != ukuran or batch.stdout.read(1) != b"\n":
                raise RuntimeError("Data objek Git tidak lengkap.")
            dipindai += 1
            hanya_test = all(BERKAS_TEST.search(p) for p in paths)
            for pola in (TINGGI, {} if hanya_test else GENERIK):
                for nama, rx in pola.items():
                    for m in rx.finditer(data):
                        nilai = m.group(1) if m.groups() else m.group(0)
                        if pola is GENERIK and PLACEHOLDER.search(nilai):
                            continue
                        temuan[(nama, hashlib.sha256(nilai).hexdigest()[:12])].append((sha[:10], sorted(paths)[0]))
        batch.stdin.close()
        if batch.wait():
            raise RuntimeError("git cat-file gagal.")
    print(f"commit: {len(git('rev-list', '--all').split())}, blob dipindai: {dipindai}")
    print(f"berkas bernama sensitif di riwayat: {sorted(sensitif) or 'TIDAK ADA'}")
    for (nama, sidik), lokasi in sorted(temuan.items()):
        print(f"TEMUAN [{nama}] sidik={sidik} di {len(lokasi)} blob, contoh: {lokasi[:3]}")
    if not temuan:
        print("TEMUAN SECRET: TIDAK ADA")
    return 1 if (temuan or sensitif) else 0


if __name__ == "__main__":
    sys.exit(main())
