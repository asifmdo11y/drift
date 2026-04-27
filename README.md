# drift

Scans your local git repos for stale branches, then uses Claude to tell you what to do with each one.

It's not just a list — Claude reads the branch names, ages, and ahead/behind status to infer what the work was and whether it's still relevant.

```
$ python drift.py ~/code --days 21

[drift] scanning /Users/asif/code (depth=3)...
[drift] found 9 repo(s), checking for branches older than 21 days...
[drift] 7 stale branch(es) found

[drift] asking Claude for cleanup advice on 7 branch(es)...

  REPO          BRANCH                     AGE    ↑     ↓     ACTION
  ------------  -------------------------  -----  ----  ----  ----------------------
  api-service   fix/null-check-auth        3mo    0     34    delete
  api-service   feature/oauth-rework       5mo    12    89    investigate  ⚠ medium risk
  api-service   experiment/graphql         6mo    0     0     delete
  frontend      chore/upgrade-react-18     45d    3     8     rebase-and-continue
  frontend      feat/new-dashboard         32d    18    4     open-pr
  billing       fix/stripe-webhook-retry   3w     2     1     open-pr
  billing       wip/subscription-tiers     2mo    6     41    investigate  ⚠ medium risk

  Safe to delete:
    api-service/fix/null-check-auth
    → 0 unmerged commits and 3 months old — this fix likely landed via another branch or was abandoned
    api-service/experiment/graphql
    → No unique commits, nothing ahead of main — safe to remove

  Should become a PR:
    frontend/feat/new-dashboard
    → 18 commits ahead of main with a feature name suggests this is ready or close to ready
    billing/fix/stripe-webhook-retry
    → A focused fix branch that's only slightly behind main — worth reviewing

  Worth continuing:
    frontend/chore/upgrade-react-18
    → 45 days old but only 3 commits ahead — rebase onto main and finish the upgrade

  Needs your judgment:
    api-service/feature/oauth-rework
    → 12 unmerged commits is significant work but 89 behind main — may have conflicts
    billing/wip/subscription-tiers
    → WIP prefix and 2 months old could mean in-progress or abandoned

  to clean up the safe deletes:
  # /Users/asif/code/api-service
  git branch -d fix/null-check-auth
  git branch -d experiment/graphql
```

## setup

```bash
git clone https://github.com/asifmdo11y/drift
cd drift
pip install -r requirements.txt
export ANTHROPIC_API_KEY=sk-ant-...
python drift.py ~/code
```

## usage

```bash
python drift.py                        # scan current directory
python drift.py ~/code                 # scan a specific root
python drift.py ~/code --days 7        # flag branches older than a week
python drift.py ~/code --depth 4       # search deeper
python drift.py ~/code --no-ai         # just show the table, no Claude
```

## how it works

1. walks the directory tree looking for `.git` folders
2. lists non-default branches in each repo
3. checks last commit date, ahead/behind vs default branch, and merge status
4. sends all stale branches to Claude with the branch metadata
5. Claude infers intent from branch names + state and suggests: `delete`, `open-pr`, `rebase-and-continue`, or `investigate`
6. prints delete commands for branches marked safe to remove

## requirements

- Python 3.10+
- git
- `ANTHROPIC_API_KEY` environment variable (or use `--no-ai` for just the table)
