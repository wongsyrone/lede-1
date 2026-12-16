#!/usr/bin/env python3
"""Publishable assets and confirmed nightly retirement, scoped to one target."""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from urllib.parse import quote

from build_state_cache import artifacts, digest, output, report, write_json

IMAGES = (".bin", ".img.gz", ".tar", ".tar.gz")
PREVIOUS = Path(".ci-release/previous.json")


def already_published(target, artifact):
    # A rerun of a sibling build can reschedule the entire publish matrix.
    for attempt in range(int(os.environ.get("GITHUB_RUN_ATTEMPT", "1")) - 1, 0, -1):
        run_id = os.environ["GITHUB_RUN_ID"]
        path = f"actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100"
        for job in json.loads(api(path))["jobs"]:
            if job["name"] != f"Publish ({target})" or not job.get("started_at"):
                continue
            if job["started_at"] < artifact["created_at"]:
                return False
            if job["conclusion"] == "success" and any(
                    s["name"] == "Publish GitHub Release" and s["conclusion"] == "success"
                    for s in job["steps"]):
                return True
    return False


def select(target):
    matches = [entry for entry in artifacts()
               if entry["name"] == "firmware-" + target and not entry["expired"]]
    if len(matches) > 1:
        raise ValueError("Ambiguous firmware artifacts")
    if matches and already_published(target, matches[0]):
        report(f"Skipping previously published artifact for `{target}`.")
        output("artifact_id", "")
        return
    output("artifact_id", matches[0]["id"] if matches else "")
    if not matches:
        report(f"No successful firmware artifact for `{target}`; previous release assets retained.")


def api(path, method="GET"):
    return subprocess.check_output([
        "gh", "api", "--method", method, "-H", "Accept: application/vnd.github+json",
        f"repos/{os.environ['GITHUB_REPOSITORY']}/{path}",
    ])


def get_release(tag):
    try:
        return json.loads(api("releases/tags/" + quote(tag, safe="")))
    except subprocess.CalledProcessError as error:
        # gh's JSON error response distinguishes a missing release from API outages.
        if json.loads(error.output).get("status") != "404":
            raise
        return None


def assets(release_id):
    result, page = [], 1
    while True:
        batch = json.loads(api(f"releases/{release_id}/assets?per_page=100&page={page}"))
        result.extend(batch)
        if len(batch) < 100:
            return result
        page += 1


def checksum_names(text):
    names = set()
    for line in text.splitlines():
        match = re.fullmatch(r"[0-9a-f]{64} [ *]([A-Za-z0-9_][A-Za-z0-9_.+-]*)", line)
        if not match:
            raise ValueError("Invalid release checksum index")
        names.add(match[1])
    return names


def package(target):
    roots = [path for path in Path("bin/targets").glob("*/*") if path.is_dir()]
    if len(roots) != 1:
        raise ValueError(f"Expected one firmware output directory, found {len(roots)}")
    files = {p.name: p for p in roots[0].iterdir()
             if p.is_file() and (p.name.endswith(IMAGES + (".json",))
                                 or "manifest" in p.name or "buildinfo" in p.name)}
    if not any(name.endswith(IMAGES) for name in files):
        raise ValueError("No firmware images to publish")
    files[target + ".diffconfig"] = Path(target + ".diffconfig")
    files["nikki-rules.buildinfo"] = Path("package/external/nikki-profile-default/rules.mk")
    directory = Path("release_assets", target)
    directory.mkdir(parents=True)
    for name, path in files.items():
        if path.is_symlink() or not path.is_file() or not re.fullmatch(
                r"[A-Za-z0-9_][A-Za-z0-9_.+-]*", name):
            raise ValueError(f"Unexpected release asset: {path}")
        shutil.copyfile(path, directory / (target + "--" + name))
    checksum = directory / f"sha256sums-{target}.txt"
    checksum.write_text("".join(
        f"{digest(path)}  {path.name}\n" for path in sorted(directory.iterdir())))


def prepare(target, tag):
    release = get_release(tag)
    write_json(PREVIOUS, {
        "target": target, "tag": tag, "release_id": release["id"] if release else None,
    })
    report(f"Recorded previous release ownership for `{target}`.")


def retire(target, tag, directory):
    previous = json.loads(PREVIOUS.read_text())
    release = get_release(tag)
    if (previous["target"] != target or previous["tag"] != tag or release is None or
            previous["release_id"] not in (None, release["id"])):
        raise ValueError("Release retirement identity differs")
    entries = assets(release["id"])
    current = {path.name: path for path in directory.iterdir() if path.is_file()}
    checksum = f"sha256sums-{target}.txt"
    if (not any(name.endswith(IMAGES) for name in current) or
            checksum not in current or
            checksum_names(current[checksum].read_text()) != current.keys() - {checksum} or
            any(name != checksum and name.split("--", 1)[0] != target for name in current)):
        raise ValueError("Release retirement received an invalid target payload")
    for name, path in current.items():
        visible = [entry for entry in entries if entry["name"] == name]
        if (len(visible) != 1 or visible[0].get("state") != "uploaded" or
                visible[0]["size"] != path.stat().st_size or
                visible[0].get("digest") != "sha256:" + digest(path)):
            raise ValueError(f"New release asset not confirmed: {name}; previous assets retained")
    for entry in entries:
        name = entry["name"]
        if name not in current and name.startswith(target + "--"):
            api(f"releases/assets/{entry['id']}", "DELETE")
            report(f"Retired previous nightly asset: `{name}`")
    report(f"Confirmed latest nightly assets for `{target}`; other targets retained.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=("select", "package", "prepare", "retire"))
    parser.add_argument("--target", required=True)
    parser.add_argument("--tag", default="nightly")
    args = parser.parse_args()
    # The separator cannot occur inside a target, so prefix ownership is unambiguous.
    if not re.fullmatch(r"[A-Za-z0-9_]+(?:[.-][A-Za-z0-9_]+)*", args.target):
        raise ValueError("Invalid release target")
    if args.operation == "select":
        select(args.target)
    elif args.operation == "package":
        package(args.target)
    elif args.operation == "prepare":
        prepare(args.target, args.tag)
    else:
        retire(args.target, args.tag, Path("release_assets", args.target))


if __name__ == "__main__":
    main()
