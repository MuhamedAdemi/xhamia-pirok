"""Skedarët statikë (CSS/JS) me version në adresë (?v=...), që shfletuesi të mos mbajë stilin e vjetër pas një ngritjeje."""
import os

from django.contrib.staticfiles import finders
from django.contrib.staticfiles.storage import StaticFilesStorage


class StatikMeVersion(StaticFilesStorage):
    def url(self, name):
        adresa = super().url(name)
        if not name or not name.endswith(('.css', '.js')):
            return adresa
        shtegu = None
        try:
            if self.exists(name):
                shtegu = self.path(name)          # në server: staticfiles/ pas collectstatic
        except Exception:
            shtegu = None
        if shtegu is None:
            shtegu = finders.find(name)            # në zhvillim: static/
        try:
            return f'{adresa}?v={int(os.path.getmtime(shtegu))}' if shtegu else adresa
        except OSError:
            return adresa
