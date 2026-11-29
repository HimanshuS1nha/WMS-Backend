from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from warehouse.seed import reset_demo

from .seed_demo import print_report


class Command(BaseCommand):
    help = (
        "Delete every pallet and movement, reset the shuttle and seed again. "
        "Local SQLite only: needs --yes and --sqlite-path matching SQLITE_PATH."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--yes", action="store_true", help="Confirm that warehouse data is wiped."
        )
        parser.add_argument(
            "--sqlite-path",
            help="Path of the SQLite file to reset. Must match SQLITE_PATH.",
        )

    def handle(self, *args, **options):
        if connection.vendor != "sqlite":
            raise CommandError(
                f"Refusing to reset a {connection.vendor} database. "
                "reset_demo only runs against local SQLite."
            )
        if not options["yes"]:
            raise CommandError("Refusing to wipe warehouse data without --yes.")
        if not options["sqlite_path"]:
            raise CommandError(
                f"Pass --sqlite-path {settings.SQLITE_PATH} to confirm the database."
            )
        given = Path(options["sqlite_path"]).expanduser().resolve()
        if given != Path(settings.SQLITE_PATH):
            raise CommandError(
                f"--sqlite-path {given} does not match SQLITE_PATH "
                f"{settings.SQLITE_PATH}. Nothing was changed."
            )

        report = reset_demo()
        self.stdout.write(f"Wiped pallets and movements in {settings.SQLITE_PATH}.")
        print_report(self, report)
        self.stdout.write(self.style.SUCCESS("reset_demo done."))
