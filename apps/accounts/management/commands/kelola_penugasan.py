"""Kelola penugasan RBAC Kanwil/Kantor Cabang (apps.accounts.cakupan). Dijalankan PEMILIK; tidak ada UI.

    manage.py kelola_penugasan --daftar
    manage.py kelola_penugasan --tetapkan <username> --peran KC --kantor <id_kantor> [--catatan "..."]
    manage.py kelola_penugasan --tetapkan <username> --peran KANWIL --kanwil <id_wilayah>
    manage.py kelola_penugasan --tetapkan <username> --peran PUSAT
    manage.py kelola_penugasan --cabut <username>

Tidak membuat akun, tidak mengubah sandi/izin Django. Akun SSO dibuat otomatis saat login Google pertama (username = email).
"""

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.models import PenugasanAkses
from apps.faskes.models import KantorCabang, Wilayah


class Command(BaseCommand):
    help = "Tetapkan/cabut/daftar penugasan akses Kanwil/Kantor Cabang (RBAC)."

    def add_arguments(self, parser):
        aksi = parser.add_mutually_exclusive_group(required=True)
        aksi.add_argument("--daftar", action="store_true")
        aksi.add_argument("--tetapkan", metavar="USERNAME")
        aksi.add_argument("--cabut", metavar="USERNAME")
        parser.add_argument("--peran", choices=PenugasanAkses.Peran.values)
        parser.add_argument("--kantor", type=int)
        parser.add_argument("--kanwil", type=int)
        parser.add_argument("--catatan", default="")

    def _user(self, username):
        User = get_user_model()
        user = User.objects.filter(**{User.USERNAME_FIELD: username}).first()
        if user is None:
            raise CommandError("Akun tidak ditemukan (akun SSO dibuat saat login Google pertama).")
        return user

    def handle(self, *args, **o):
        if o["daftar"]:
            for p in PenugasanAkses.objects.select_related("user", "wilayah", "kantor").order_by("peran", "user__username"):
                self.stdout.write(f"{p.user.get_username()}\t{p.peran}\t{p.wilayah or '-'}\t{p.kantor or '-'}\t"
                                  f"{'aktif' if p.aktif else 'NONAKTIF'}")
            return
        if o["cabut"]:
            n = PenugasanAkses.objects.filter(user=self._user(o["cabut"])).update(aktif=False)
            self.stdout.write(self.style.SUCCESS(f"Penugasan dinonaktifkan ({n})."))
            return
        user, peran = self._user(o["tetapkan"]), o["peran"]
        if not peran:
            raise CommandError("--peran wajib untuk --tetapkan.")
        wilayah = kantor = None
        if peran == "KC":
            if not o["kantor"]:
                raise CommandError("Peran KC wajib --kantor.")
            kantor = KantorCabang.objects.filter(pk=o["kantor"]).select_related("wilayah").first()
            if kantor is None:
                raise CommandError("Kantor Cabang tidak ditemukan.")
            wilayah = kantor.wilayah
        elif peran == "KANWIL":
            wilayah = Wilayah.objects.pilihan().filter(pk=o["kanwil"]).first() if o["kanwil"] else None
            if wilayah is None:
                raise CommandError("Peran KANWIL wajib --kanwil dengan ID Kanwil nyata.")
        elif o["kantor"] or o["kanwil"]:
            raise CommandError("Peran PUSAT tidak memakai --kantor/--kanwil.")
        with transaction.atomic():
            p, _ = PenugasanAkses.objects.select_for_update().get_or_create(user=user, defaults={"peran": peran,
                                                                                                  "wilayah": wilayah,
                                                                                                  "kantor": kantor})
            p.peran, p.wilayah, p.kantor, p.aktif, p.catatan = peran, wilayah, kantor, True, o["catatan"][:200]
            try:
                p.full_clean(exclude=["user"])
            except ValidationError as exc:
                raise CommandError(" ".join(exc.messages)) from None
            p.save()
        self.stdout.write(self.style.SUCCESS(f"Penugasan {peran} untuk {user.get_username()} disimpan."))
