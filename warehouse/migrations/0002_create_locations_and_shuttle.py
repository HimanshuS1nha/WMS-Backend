"""Create the fixed 5x5 grid (A1 is the transfer point) and the single shuttle.

The grid never changes, so it belongs in a migration rather than in seed data. The
shuttle is created here too so a freshly migrated database can load and unload.
"""

from django.db import migrations

COLUMNS = "ABCDE"
ROWS = range(1, 6)
TRANSFER_CODE = "A1"
SHUTTLE_ID = "SH-01"


def create(apps, schema_editor):
    Location = apps.get_model("warehouse", "Location")
    Shuttle = apps.get_model("warehouse", "Shuttle")
    for column in COLUMNS:
        for row in ROWS:
            code = f"{column}{row}"
            Location.objects.get_or_create(
                code=code,
                defaults={
                    "column": column,
                    "row": row,
                    "kind": "transfer" if code == TRANSFER_CODE else "storage",
                },
            )
    Shuttle.objects.get_or_create(
        identifier=SHUTTLE_ID, defaults={"status": "idle", "battery_percent": 87}
    )


def remove(apps, schema_editor):
    apps.get_model("warehouse", "Shuttle").objects.filter(
        identifier=SHUTTLE_ID
    ).delete()
    apps.get_model("warehouse", "Location").objects.all().delete()


class Migration(migrations.Migration):
    dependencies = [("warehouse", "0001_initial")]

    operations = [migrations.RunPython(create, remove)]
