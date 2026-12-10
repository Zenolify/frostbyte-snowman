import json
import re
import subprocess
import time
from uuid import uuid4


REPORT_NAME = re.compile(r'recovery-[0-9a-f]{32}\.json')
REPORT_LIFETIME = 15 * 60
MAX_REPORTS = 5


def top_cpu_processes():
    try:
        output = subprocess.run(
            ['ps', '-eo', 'pcpu=,comm=', '--sort=-pcpu'],
            capture_output=True, text=True, errors='replace', check=True, timeout=2,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    processes = []
    for line in output.splitlines()[:5]:
        fields = line.split(maxsplit=1)
        if len(fields) == 2 and re.fullmatch(r'[0-9]+(?:\.[0-9]+)?', fields[0]):
            name = re.sub(r'[^a-zA-Z0-9._-]', '_', fields[1])[:32]
            processes.append({'name': name, 'averageCpuPercent': float(fields[0])})
    return processes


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

    def count_expired(self):
        cutoff = time.time() - REPORT_LIFETIME
        return sum(metadata.st_mtime <= cutoff for _, metadata in self.reports())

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
