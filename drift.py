#!/usr/bin/env python3
"""
drift - find stale git branches and get AI-powered cleanup advice

scans a directory tree for git repos, surfaces branches that haven't
been touched in N days, then asks Claude to analyze each one and
suggest what to do with it based on the branch name, age, and state.
"""

import os
import sys
import json
import argparse
import subprocess
from pathlib import Path
from datetime import datetime, timezone
from dataclasses import dataclass
from typing import Optional

import anthropic


MAIN_BRANCHES = {"main", "master", "develop", "dev"}

ADVICE_PROMPT = """You are a senior engineer doing a git hygiene review.

Here are stale branches found across a developer's local repos:

{branches}

For each branch, suggest what to do with it. Use the branch name, age, and
ahead/behind status to infer what the work was and whether it's still relevant.

Return a JSON array — one entry per branch:
[
  {{
    "repo": "repo name",
    "branch": "branch name",
    "action": "delete | rebase-and-continue | open-pr | investigate",
    "confidence": "high | medium | low",
    "reason": "1-2 sentences explaining the recommendation",
    "risk": "none | low | medium — risk of losing work"
  }}
]

Action meanings:
- delete: safe to remove, work is done or abandoned
- rebase-and-continue: branch has unmerged work worth finishing
- open-pr: looks ready or close to ready, should be reviewed
- investigate: unclear from the name/state, needs human judgment

Return only valid JSON.
"""


@dataclass
class BranchInfo:
    repo: str
    repo_path: str
    branch: str
    last_commit: datetime
    ahead: int = 0
    behind: int = 0
    merged: bool = False

    @property
    def age_days(self):
        return (datetime.now(timezone.utc) - self.last_commit).days

    def age_label(self):
        d = self.age_days
        if d < 7:
            return f"{d}d"
        elif d < 30:
            return f"{d // 7}w"
        elif d < 365:
            return f"{d // 30}mo"
        else:
            return f"{d // 365}y"


def run(cmd, cwd=None):
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)
    return r.stdout.strip(), r.returncode


def find_git_repos(root: Path, max_depth=3):
    repos = []

    def walk(path, depth):
        if depth > max_depth:
            return
        try:
            for child in path.iterdir():
                if not child.is_dir():
                    continue
                if child.name == ".git":
                    repos.append(path)
                    return
                if child.name.startswith("."):
                    continue
                walk(child, depth + 1)
        except PermissionError:
            pass

    walk(root, 0)
    return repos


def get_default_branch(repo: Path) -> Optional[str]:
    for name in MAIN_BRANCHES:
        _, code = run(["git", "rev-parse", "--verify", name], cwd=repo)
        if code == 0:
            return name
    return None


def get_branches(repo: Path):
    out, code = run(["git", "branch", "--format=%(refname:short)"], cwd=repo)
    return [b.strip() for b in out.splitlines() if b.strip()] if code == 0 else []


def get_last_commit_time(repo: Path, branch: str) -> Optional[datetime]:
    out, code = run(["git", "log", "-1", "--format=%cI", branch], cwd=repo)
    if code != 0 or not out:
        return None
    try:
        return datetime.fromisoformat(out)
    except ValueError:
        return None


def get_ahead_behind(repo: Path, branch: str, base: str):
    out, code = run(
        ["git", "rev-list", "--left-right", "--count", f"{base}...{branch}"],
        cwd=repo
    )
    if code != 0 or not out:
        return 0, 0
    parts = out.split()
    if len(parts) != 2:
        return 0, 0
    try:
        behind, ahead = int(parts[0]), int(parts[1])
        return ahead, behind
    except ValueError:
        return 0, 0


def is_merged(repo: Path, branch: str, base: str):
    out, _ = run(
        ["git", "branch", "--merged", base, "--format=%(refname:short)"],
        cwd=repo
    )
    return branch in [b.strip() for b in out.splitlines()]


def scan_repo(repo: Path, stale_days: int):
    branches = get_branches(repo)
    default = get_default_branch(repo)
    results = []

    for branch in branches:
        if branch in MAIN_BRANCHES:
            continue
        last = get_last_commit_time(repo, branch)
        if last is None:
            continue

        info = BranchInfo(
            repo=repo.name,
            repo_path=str(repo),
            branch=branch,
            last_commit=last,
        )

        if info.age_days < stale_days:
            continue

        if default:
            info.ahead, info.behind = get_ahead_behind(repo, branch, default)
            info.merged = is_merged(repo, branch, default)

        results.append(info)

    return results


def get_ai_advice(client: anthropic.Anthropic, stale: list[BranchInfo]) -> list[dict]:
    print(f"\n[drift] asking Claude for cleanup advice on {len(stale)} branch(es)...", flush=True)

    branch_data = [
        {
            "repo": b.repo,
            "branch": b.branch,
            "age": b.age_label(),
            "age_days": b.age_days,
            "ahead_of_default": b.ahead,
            "behind_default": b.behind,
            "already_merged": b.merged,
        }
        for b in stale
    ]

    message = client.messages.create(
        model="claude-opus-4-5",
        max_tokens=2000,
        messages=[{
            "role": "user",
            "content": ADVICE_PROMPT.format(branches=json.dumps(branch_data, indent=2))
        }]
    )

    raw = message.content[0].text.strip()
    if raw.startswith("```"):
        raw = raw.split("```")[1]
        if raw.startswith("json"):
            raw = raw[4:]

    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return []


def print_results(stale: list[BranchInfo], advice: list[dict]):
    if not stale:
        print("\n  no stale branches found.")
        return

    # index advice by repo+branch
    advice_map = {(a.get("repo", ""), a.get("branch", "")): a for a in advice}

    col_repo = max(len(b.repo) for b in stale)
    col_branch = max(len(b.branch) for b in stale)

    print(f"\n  {'REPO':<{col_repo}}  {'BRANCH':<{col_branch}}  {'AGE':<5}  {'↑':<4}  {'↓':<4}  ACTION")
    print(f"  {'-'*col_repo}  {'-'*col_branch}  {'-'*5}  {'-'*4}  {'-'*4}  ------")

    for b in sorted(stale, key=lambda x: (-x.age_days, x.repo)):
        a = advice_map.get((b.repo, b.branch), {})
        action = a.get("action", "investigate")
        risk = a.get("risk", "")
        risk_flag = f" ⚠ {risk} risk" if risk and risk != "none" else ""

        print(
            f"  {b.repo:<{col_repo}}  {b.branch:<{col_branch}}  "
            f"{b.age_label():<5}  {b.ahead:<4}  {b.behind:<4}  "
            f"{action}{risk_flag}"
        )

    print()

    # print reasoning grouped by action
    by_action = {}
    for a in advice:
        by_action.setdefault(a.get("action", "investigate"), []).append(a)

    for action in ["delete", "open-pr", "rebase-and-continue", "investigate"]:
        items = by_action.get(action, [])
        if not items:
            continue
        labels = {
            "delete": "Safe to delete",
            "open-pr": "Should become a PR",
            "rebase-and-continue": "Worth continuing",
            "investigate": "Needs your judgment",
        }
        print(f"  {labels[action]}:")
        for item in items:
            print(f"    {item['repo']}/{item['branch']}")
            print(f"    → {item.get('reason', '')}")
        print()

    # print delete commands for safe ones
    deletable = [a for a in advice if a.get("action") == "delete" and a.get("risk") == "none"]
    if deletable:
        print("  to clean up the safe deletes:")
        by_repo = {}
        for a in deletable:
            by_repo.setdefault(a["repo"], []).append(a["branch"])
        # find full paths
        path_map = {b.repo: b.repo_path for b in stale}
        for repo, branches in by_repo.items():
            print(f"  # {path_map.get(repo, repo)}")
            for br in branches:
                print(f"  git branch -d {br}")
        print()


def main():
    parser = argparse.ArgumentParser(
        description="drift - stale branch scanner with AI cleanup advice"
    )
    parser.add_argument("root", nargs="?", default=".", help="root directory to scan")
    parser.add_argument("--days", type=int, default=14, help="flag branches older than N days (default: 14)")
    parser.add_argument("--depth", type=int, default=3, help="directory search depth (default: 3)")
    parser.add_argument("--no-ai", action="store_true", help="skip AI advice, just show the table")
    args = parser.parse_args()

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key and not args.no_ai:
        print("[drift] ANTHROPIC_API_KEY not set — use --no-ai to run without it")
        sys.exit(1)

    root = Path(args.root).expanduser().resolve()
    if not root.is_dir():
        print(f"[drift] {root} is not a directory")
        sys.exit(1)

    print(f"[drift] scanning {root} (depth={args.depth})...")
    repos = find_git_repos(root, max_depth=args.depth)

    if not repos:
        print("[drift] no git repos found")
        sys.exit(0)

    print(f"[drift] found {len(repos)} repo(s), checking for branches older than {args.days} days...")

    all_stale = []
    for repo in repos:
        stale = scan_repo(repo, args.days)
        all_stale.extend(stale)

    if not all_stale:
        print("[drift] no stale branches found.")
        sys.exit(0)

    print(f"[drift] {len(all_stale)} stale branch(es) found")

    advice = []
    if not args.no_ai:
        client = anthropic.Anthropic(api_key=api_key)
        advice = get_ai_advice(client, all_stale)

    print_results(all_stale, advice)


if __name__ == "__main__":
    main()
