"""Push local question records to main, where GitHub Actions builds Pages."""

import argparse
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


BANK = Path(__file__).resolve().parents[1] / "question_bank.json"


def merge_records(remote, local):
    for bank in (remote, local):
        if bank.get("version") != 1 or not isinstance(bank.get("questions"), dict):
            raise ValueError("Unsupported question bank format")

    for key, question in local["questions"].items():
        entry = remote["questions"].setdefault(key, {
            "question": question["question"], "attempts": [],
        })
        attempts = {attempt["id"]: attempt for attempt in entry["attempts"]}
        for attempt in question["attempts"]:
            existing = attempts.get(attempt["id"])
            if existing is None or (existing.get("correct") is None
                                    and attempt.get("correct") is not None):
                attempts[attempt["id"]] = attempt
        entry["attempts"] = sorted(attempts.values(), key=lambda item: item["submitted_at"])


def git(directory, *args, check=True):
    return subprocess.run(["git", *args], cwd=directory, check=check)


def publish(remote_url):
    local = json.loads(BANK.read_text(encoding="utf-8"))
    # Use a separate checkout so the working tree and its Git index are untouched.
    for _ in range(3):
        with TemporaryDirectory(prefix="eason-bank-") as directory:
            git(directory, "clone", "--depth", "1", "--branch", "main", remote_url, ".")
            path = Path(directory) / BANK.name
            remote = json.loads(path.read_text(encoding="utf-8"))
            before = json.dumps(remote, ensure_ascii=False)
            merge_records(remote, local)
            if before == json.dumps(remote, ensure_ascii=False):
                print("GitHub already has the question bank records.")
                return
            path.write_text(json.dumps(remote, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8")
            git(directory, "add", "--", BANK.name)
            git(directory, "-c", "user.name=Eason Forum Daily",
                "-c", "user.email=eason-forum-daily@users.noreply.github.com",
                "commit", "-m", "Update question bank from local daily missions")
            if git(directory, "push", "origin", "HEAD:refs/heads/main", check=False).returncode == 0:
                return
    raise SystemExit("Question bank push failed after three attempts.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("remote")
    publish(parser.parse_args().remote)
