#!/usr/bin/env python3
"""
drift - find stale git branches across all your local repos
"""

import subprocess
import sys
import argparse
from pathlib import Path
from datetime import datetime, timezone
from dataclasses import dataclass, field
from typing import Optional


# branches we usually don't want to flag as stale
MAIN_BRANCHES = {"main", "master", "develop", "dev"}


@dataclass
class BranchInfo:
    repo: str
    branch: str
    last_commit: datetime
    ahead: int = 0
    behind: int = 0
    merged: bool = False

    @property
    def age_days(self):
        now = datetime.now(timezone.utc)
        return (now - self.last_commit).days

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


def run(cmd, cwd=None, check=False):
    result = subprocess.run(
        cmd, capture_output=True, text=True, cwd=cwd, check=check
    )
    return result.stdout.strip(), result.returncode


def find_git_repos(root: Path, max_depth=3) -> list[Path]:
    """Walk root looking for .git directories up to max_depth."""
    repos = []

    def walk(path, depth):
        if depth > max_depth:
            return
        try:
            for child in path.iterdir():
                if not child.is_dir():
                    continue
                if child.name.startswith(".") and child.name != ".git":
                    continue
                if child.name == ".git":
                    repos.append(path)
                    return  # don't recurse into a git repo
                walk(child, depth + 1)
        except PermissionError:
            pass

    walk(root, 0)
    return repos


def get_branches(repo: Path) -> list[str]:
    out, code = run(["git", "branch", "--format=%(refname:short)"], cwd=repo)
    if code != 0:
        return []
    return [b.strip() for b in out.splitlines() if b.strip()]


def get_default_branch(repo: Path) -> Optional[str]:
    # try to figure out what the main branch is
    for name in MAIN_BRANCHES:
        out, code = run(["git", "rev-parse", "--verify", name], cwd=repo)
        if code == 0:
            return name
    return None


def get_last_commit_time(repo: Path, branch: str) -> Optional[datetime]:
    out, code = run(
        ["git", "log", "-1", "--format=%cI", branch], cwd=repo
    )
    if code != 0 or not out:
        return None
    try:
        return datetime.fromisoformat(out)
    except ValueError:
        return None


def get_ahead_behind(repo: Path, branch: str, base: str) -> tuple[int, int]:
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


def is_merged(repo: Path, branch: str, base: str) -> bool:
    out, _ = run(
        ["git", "branch", "--merged", base, "--format=%(refname:short)"],
        cwd=repo
    )
    merged = [b.strip() for b in out.splitlines()]
    return branch in merged


def scan_repo(repo: Path, stale_days: int, skip_merged: bool) -> list[BranchInfo]:
    branches = get_branches(repo)
    if not branches:
        return []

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
            branch=branch,
            last_commit=last,
        )

        if info.age_days < stale_days:
            continue

        if default:
            info.ahead, info.behind = get_ahead_behind(repo, branch, default)
            info.merged = is_merged(repo, branch, default)

        if skip_merged and info.merged:
            continue

        results.append(info)

    return results


def print_table(all_stale: list[BranchInfo], show_merged: bool):
    if not all_stale:
        print("  no stale branches found — nice.")
        return

    col_repo = max(len(b.repo) for b in all_stale)
    col_branch = max(len(b.branch) for b in all_stale)

    header = f"  {'REPO':<{col_repo}}  {'BRANCH':<{col_branch}}  {'AGE':<6}  {'AHEAD':<6}  {'BEHIND':<7}  STATUS"
    print(header)
    print(f"  {'-'*col_repo}  {'-'*col_branch}  {'-'*6}  {'-'*6}  {'-'*7}  {'-'*10}")

    for b in sorted(all_stale, key=lambda x: (-x.age_days, x.repo)):
        status = "merged" if b.merged else ("gone" if b.behind > 50 else "stale")
        line = (
            f"  {b.repo:<{col_repo}}  "
            f"{b.branch:<{col_branch}}  "
            f"{b.age_label():<6}  "
            f"{b.ahead:<6}  "
            f"{b.behind:<7}  "
            f"{status}"
        )
        print(line)

    print()
    merged_count = sum(1 for b in all_stale if b.merged)
    if merged_count:
        print(f"  {merged_count} branch(es) already merged into default — safe to delete")
    print()


def print_cleanup_commands(all_stale: list[BranchInfo], repos_scanned: dict):
    merged = [b for b in all_stale if b.merged]
    if not merged:
        return

    print("  to delete merged branches:")
    print()
    # group by repo
    by_repo: dict[str, list[BranchInfo]] = {}
    for b in merged:
        by_repo.setdefault(b.repo, []).append(b)

    for repo_name, branches in by_repo.items():
        repo_path = repos_scanned.get(repo_name, repo_name)
        print(f"  # {repo_path}")
        for b in branches:
            print(f"  git branch -d {b.branch}")
        print()


def main():
    parser = argparse.ArgumentParser(
        description="drift - find stale git branches across your local repos"
    )
    parser.add_argument(
        "root",
        nargs="?",
        default=".",
        help="root directory to scan (default: current directory)"
    )
    parser.add_argument(
        "--days",
        type=int,
        default=14,
        help="flag branches older than N days (default: 14)"
    )
    parser.add_argument(
        "--depth",
        type=int,
        default=3,
        help="how deep to search for repos (default: 3)"
    )
    parser.add_argument(
        "--include-merged",
        action="store_true",
        help="include branches already merged into default"
    )
    args = parser.parse_args()

    root = Path(args.root).expanduser().resolve()
    if not root.is_dir():
        print(f"drift: {root} is not a directory")
        sys.exit(1)

    print(f"\n[drift] scanning {root} for git repos (depth={args.depth})...")
    repos = find_git_repos(root, max_depth=args.depth)

    if not repos:
        print("[drift] no git repos found")
        sys.exit(0)

    print(f"[drift] found {len(repos)} repo(s), checking branches older than {args.days} days...\n")

    all_stale = []
    repos_by_name = {}

    for repo in repos:
        stale = scan_repo(repo, stale_days=args.days, skip_merged=not args.include_merged)
        all_stale.extend(stale)
        repos_by_name[repo.name] = str(repo)
        if stale:
            # just a progress indicator
            sys.stdout.write(f"  {repo.name}: {len(stale)} stale branch(es)\n")

    print()
    print_table(all_stale, show_merged=args.include_merged)
    print_cleanup_commands(all_stale, repos_by_name)


if __name__ == "__main__":
    main()
