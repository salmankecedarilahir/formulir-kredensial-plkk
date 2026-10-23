import os
import json
import time
from django.conf import settings
from config.testrunner import RunnerTestMandiri


class LocalTestRunner(RunnerTestMandiri):
    def run_suite(self, suite, **kwargs):
        start = time.monotonic()
        result = super().run_suite(suite, **kwargs)
        print("PR25_TEST_RESULT=" + json.dumps(dict(
            total=result.testsRun, passed=result.testsRun-len(result.failures)-len(result.errors)-len(result.skipped),
            failures=len(result.failures), errors=len(result.errors), skipped=len(result.skipped),
            seconds=round(time.monotonic()-start, 3))), flush=True)
        return result

    def setup_test_environment(self, **kwargs):
        super().setup_test_environment(**kwargs)
        settings.KLASIFIKASI_FASKES_AKTIF = False
        settings.FORMULIR_PRATAMA_AKTIF = False
        settings.OCR_DINONAKTIFKAN = False
        # Existing configuration tests spawn interpreters to inspect base settings. They must not
        # inherit the demo-only module without its marker, or inherit demo OCR overrides.
        # The current process retains its already-loaded isolated settings and in-memory test DB.
        os.environ.update(DJANGO_SETTINGS_MODULE="config.settings", PYTHON_DOTENV_DISABLED="1",
                          PYTHONDONTWRITEBYTECODE="1", DB_ENGINE="sqlite",
                          DB_NAME=str(settings.PRATAMA_LOCAL_DIRECTORY / "subprocess-tests.sqlite3"),
                          DOKUMEN_STORAGE="filesystem")
