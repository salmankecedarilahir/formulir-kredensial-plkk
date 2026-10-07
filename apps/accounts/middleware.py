from django.contrib.auth import logout
from django.contrib.auth.middleware import LoginRequiredMiddleware


class AdminRequiredMiddleware(LoginRequiredMiddleware):
    """Semua halaman wajib login sebagai admin (is_staff).

    Pengecualian hanya untuk view yang ditandai `@login_not_required`
    (mis. halaman login). User non-admin yang masih punya sesi (mis. hak
    adminnya dicabut) di-logout lalu diarahkan ke halaman login.
    """

    def process_view(self, request, view_func, view_args, view_kwargs):
        if not getattr(view_func, "login_required", True):
            return None

        user = request.user
        if user.is_authenticated and user.is_staff:
            return None

        if user.is_authenticated:
            logout(request)
        return self.handle_no_permission(request, view_func)
