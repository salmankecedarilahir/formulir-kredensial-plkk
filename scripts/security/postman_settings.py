"""Settings server uji keamanan lokal (Postman/Newman, Burp Suite). HANYA untuk localhost dengan data SINTETIS.

Mewarisi config.settings apa adanya (flag dibaca dari environment oleh runner), hanya mengalihkan MEDIA_ROOT ke folder sementara
agar dokumen sintetis tidak tercampur dengan storage/ lokal pemilik. Tidak pernah dipakai di Vercel/VPS.
"""

import os
from pathlib import Path

from config.settings import *  # noqa: F401,F403

MEDIA_ROOT = Path(os.environ["PLKK_UJI_MEDIA_ROOT"])  # noqa: F405 - wajib diisi runner
