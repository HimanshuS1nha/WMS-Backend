from django.core.management.base import BaseCommand

from warehouse.seed import seed_demo


def print_report(command, report):
    if report.shuttle_created:
        command.stdout.write("Created shuttle SH-01.")
    for line in report.users:
        command.stdout.write(line[0].upper() + line[1:] + ".")
    for warning in report.warnings:
        command.stderr.write(command.style.WARNING(f"Warning: {warning}"))
    command.stdout.write(f"History: {report.history}.")


class Command(BaseCommand):
    help = (
        "Create the shuttle, the EVAL_* demo users and 7 days of warehouse history. "
        "Safe to run repeatedly: history is only written when there are no pallets, "
        "and no other user is touched."
    )

    def handle(self, *args, **options):
        report = seed_demo()
        print_report(self, report)
        self.stdout.write(self.style.SUCCESS("seed_demo done."))
