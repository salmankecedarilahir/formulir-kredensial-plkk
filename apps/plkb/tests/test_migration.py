import hashlib
import json

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from apps.faskes.models import Faskes, KantorCabang, Wilayah
from apps.kredensial.models import Kredensial


class AdditiveMigrationTests(TransactionTestCase):
    def test_initial_migration_does_not_change_existing_rows_or_columns(self):
        executor = MigrationExecutor(connection)
        leaves = executor.loader.graph.leaf_nodes()
        try:
            executor.migrate([("plkb", None)])
            wilayah = Wilayah.objects.create(nama="KANWIL HISTORIS SINTETIS")
            kantor = KantorCabang.objects.create(wilayah=wilayah, nama="KANTOR HISTORIS SINTETIS")
            faskes = Faskes.objects.create(wilayah=wilayah, kantor=kantor, kode_faskes="HIST-SINTETIS", nama_faskes="RS Historis Sintetis")
            Kredensial.objects.create(faskes=faskes, periode=2025)

            def snapshot():
                rows = {}
                with connection.cursor() as cursor:
                    tables = connection.introspection.table_names(cursor)
                    for table in tables:
                        if table in {"django_migrations", "plkb_kredensialplkb"}:
                            continue
                        columns = [c.name for c in connection.introspection.get_table_description(cursor, table)]
                        cursor.execute(f"SELECT * FROM {connection.ops.quote_name(table)}")
                        values = sorted(json.dumps(row, default=str) for row in cursor.fetchall())
                        rows[table] = (columns, hashlib.sha256("\n".join(values).encode()).hexdigest())
                return rows

            before = snapshot()
            executor = MigrationExecutor(connection)
            executor.migrate([("plkb", "0001_initial")])
            self.assertEqual(snapshot(), before)
            self.assertIn("plkb_kredensialplkb", connection.introspection.table_names())
            self.assertEqual((Faskes.objects.count(), Kredensial.objects.count()), (1, 1))
        finally:
            MigrationExecutor(connection).migrate(leaves)
