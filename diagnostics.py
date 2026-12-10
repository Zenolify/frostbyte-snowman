import json
import re
import time
from uuid import uuid4


REPORT_NAME = re.compile(r'recovery-[0-9a-f]{32}\.json')
REPORT_LIFETIME = 15 * 60
MAX_REPORTS = 5


class ReportCache:
    def __init__(self, path):
        self.path = path

    def reports(self):
        if self.path.is_symlink() or not self.path.is_dir():
            return []
        reports = []
        for path in self.path.iterdir():
            if REPORT_NAME.fullmatch(path.name) and not path.is_symlink() and path.is_file():
                try:
                    reports.append((path, path.stat()))
                except FileNotFoundError:
                    continue
        return sorted(reports, key=lambda entry: entry[1].st_mtime, reverse=True)

    def purge_expired(self):
        cutoff = time.time() - REPORT_LIFETIME
        removed = 0
        for path, metadata in self.reports():
            if metadata.st_mtime <= cutoff:
                try:
                    path.unlink()
                    removed += 1
                except FileNotFoundError:
                    continue
        return removed

    def save(self, report):
        if self.path.is_symlink():
            return False
        self.path.mkdir(exist_ok=True)
        self.purge_expired()
        if len(self.reports()) >= MAX_REPORTS:
            return False
        path = self.path / f'recovery-{uuid4().hex}.json'
        with path.open('x', encoding='utf-8') as output:
            json.dump(report, output)
        return True

    def latest(self):
        cutoff = time.time() - REPORT_LIFETIME
        for path, metadata in self.reports():
            if metadata.st_mtime < cutoff:
                break
            try:
                return json.loads(path.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
        return None
