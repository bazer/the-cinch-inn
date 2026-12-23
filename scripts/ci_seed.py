"""Find a release seed from a successful push to main, even after cache eviction."""

from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile


def seed_name(workspace):
    # The binary embeds its installation path. Rust and Cargo are only
    # bootstrap dependencies. A runner update need not rebuild the seed.
    recipe = (workspace / "scripts/toolchain.sh").read_bytes()
    key = hashlib.sha256(os.fsencode(workspace) + b"\0" + recipe).hexdigest()
    return f"cinch-release-seed-v1-ubuntu24-x64-{key}"


def api(endpoint):
    repo = os.environ["GITHUB_REPOSITORY"]
    return ["gh", "api", f"repos/{repo}/actions/{endpoint}"]


def metadata(endpoint):
    return json.loads(subprocess.check_output(api(endpoint), timeout=20))


def find_seed(name, repository_id):
    # A matching name alone could also select an artifact from a pull request.
    for item in metadata(f"artifacts?name={name}&per_page=100")["artifacts"]:
        ref = item["workflow_run"]
        if (item["expired"] or item["name"] != name or not ref or ref["head_branch"] != "main"
                or ref["repository_id"] != repository_id or ref["head_repository_id"] != repository_id):
            continue
        run = metadata(f"runs/{ref['id']}")
        if (run["path"] == ".github/workflows/linux.yml" and run["event"] == "push"
                and run["head_branch"] == "main" and run["head_sha"] == ref["head_sha"]
                and run["conclusion"] == "success"):
            return item
    return None


def restore(item, destination):
    with tempfile.TemporaryFile(dir=destination.parent) as archive:
        subprocess.run(api(f"artifacts/{item['id']}/zip"), stdout=archive, check=True, timeout=90)
        archive.seek(0)
        if item["digest"] != "sha256:" + hashlib.file_digest(archive, "sha256").hexdigest():
            raise ValueError("Prebuilt seed archive digest mismatch")
        with zipfile.ZipFile(archive) as package, package.open("cinch-seed.tar") as source:
            with destination.open("xb") as target:
                shutil.copyfileobj(source, target)


def main():
    name = seed_name(Path.cwd())
    try:
        item = find_seed(name, int(os.environ["GITHUB_REPOSITORY_ID"]))
        if item and os.environ["TOOLS_HIT"] != "true":
            restore(item, Path(os.environ["RUNNER_TEMP"]) / "cinch-seed.tar")
            print(f"Verified {name} from run {item['workflow_run']['id']}")
    except subprocess.SubprocessError:
        # A GitHub outage can still leave the source build available.
        print("::warning::Seed artifact unavailable. Use the normal toolchain setup.")
        return
    if not item or datetime.fromisoformat(item["expires_at"]) < datetime.now(timezone.utc) + timedelta(days=14):
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            print(f"publish={name}", file=out)


if __name__ == "__main__":
    main()
