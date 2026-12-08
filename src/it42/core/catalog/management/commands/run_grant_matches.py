"""Process durable, applicant-scoped grant recommendation requests."""

import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from it42.common.heartbeat import beat
from it42.core.catalog.matching import run_next


class Command(BaseCommand):
    help = "Process Core grant matching requests"

    def handle(self, *args: object, **options: object) -> None:
        while True:
            close_old_connections()
            beat("match")
            if not run_next():
                time.sleep(1)
