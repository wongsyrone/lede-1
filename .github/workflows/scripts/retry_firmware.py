"""Retry only network failures from the completed firmware run."""
import json
import os
from pathlib import Path
import re
import subprocess
import time

from build_state_cache import api

PERMANENT = re.compile(
    r"resource not accessible|permission denied|authentication failed|bad credentials|"
    r"hash (?:sum )?mismatch|checksum mismatch|wrong hash|NO_PUBKEY|"
    r"unable to locate package|has no installation candidate|"
    r"hunk #\d+ failed|patch failed|\.([ch]|cpp):\d+(:\d+)?: (fatal )?error:", re.I)
NETWORK = re.compile(
    r"connection (?:was )?(?:reset|timed out)|could not resolve host|"
    r"temporary failure (?:in name resolution|resolving)|TLS (?:connection was|handshake failed)|"
    r"SSL_ERROR_SYSCALL|unexpected eof while reading|curl: \((?:6|7|18|28|35|52|56)\)|"
    r"(?:HTTP(?:/\S+)?|status(?: code)?|returned error|error response)[: ]+(?:429|50[234])\b|"
    r"429 too many requests|50[234] (?:bad gateway|service unavailable|gateway time)", re.I)
FORBIDDEN = re.compile(
    r"failed to fetch https?://[^\n]+ 403\b|403\s+Forbidden \[IP:|"
    r"curl: \(22\)[^\n]*\b403\b|ERROR 403: Forbidden|requested URL returned error: 403", re.I)


def transient(log):
    if PERMANENT.search(log):
        return False
    return bool(NETWORK.search(log)) or any(
        FORBIDDEN.search(line) and "api.github.com" not in line.lower()
        for line in log.splitlines())


def jobs(run_id, attempt):
    page = 1
    while True:
        batch = api(f"runs/{run_id}/attempts/{attempt}/jobs?per_page=100&page={page}")["jobs"]
        yield from batch
        if len(batch) < 100:
            break
        page += 1


def retry(run):
    attempt, run_id = run["run_attempt"], run["id"]
    if run["conclusion"] != "failure" or attempt not in (1, 2):
        return
    failed = [j for j in jobs(run_id, attempt) if j["conclusion"] == "failure"]
    retryable = []
    for job in failed:
        # Only inspect failed steps. Never echo the log or execute content from the failed run.
        log = subprocess.check_output([
            "gh", "run", "view", "--attempt", str(attempt),
            "--job", str(job["id"]), "--log-failed", "--repo", os.environ["GITHUB_REPOSITORY"],
        ], timeout=120).decode(errors="replace")
        if transient(log):
            retryable.append(job["id"])
    if not retryable:
        print("No retryable job failures.")
        return
    # GitHub accepts one rerun request at a time. Never include unrelated failures.
    endpoint = (f"runs/{run_id}/rerun-failed-jobs" if len(retryable) == len(failed) > 1
                else f"jobs/{retryable[0]}/rerun")
    delay = 60 if attempt == 1 else 180
    print(f"Scheduling {endpoint} after {delay}s", flush=True)
    time.sleep(delay)
    current = api(f"runs/{run_id}")
    latest = api(f"workflows/{run['workflow_id']}/runs?per_page=1")["workflow_runs"]
    if (current["run_attempt"] != attempt or current["status"] != "completed"
            or current["conclusion"] != "failure" or not latest or latest[0]["id"] != run_id):
        print("Run superseded or already retried.")
        return
    api(endpoint, "POST")
    print(f"Submitted {endpoint} for run {run_id}.")


if __name__ == "__main__":
    retry(json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())["workflow_run"])
