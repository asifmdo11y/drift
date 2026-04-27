# drift

Scan a directory tree, find all your git repos, and surface branches that have been sitting untouched for too long.

```
$ python drift.py ~/code --days 30

[drift] scanning /Users/asif/code for git repos (depth=3)...
[drift] found 12 repo(s), checking branches older than 30 days...

  api-service: 3 stale branch(es)
  frontend: 1 stale branch(es)

  REPO         BRANCH                AGE     AHEAD   BEHIND   STATUS
  -----------  --------------------  ------  ------  -------  ----------
  api-service  feature/oauth-rework  3mo     0       47       stale
  api-service  fix/rate-limit-edge   45d     2       12       stale
  api-service  experiment/graphql    6mo     0       0        merged
  frontend     chore/upgrade-deps    32d     0       8        stale

  1 branch(es) already merged into default — safe to delete

  to delete merged branches:

  # /Users/asif/code/api-service
  git branch -d experiment/graphql
```

I kept accumulating branches and forgetting about them. This tells me what I can clean up.

## usage

```bash
python drift.py                    # scan current directory
python drift.py ~/code             # scan a specific root
python drift.py ~/code --days 7    # flag branches older than a week
python drift.py ~/code --depth 4   # search deeper (default: 3)
python drift.py ~/code --include-merged  # show merged branches too
```

## install

```bash
git clone https://github.com/asifmdo11y/drift
cd drift
python drift.py ~/code
```

No dependencies, just Python 3.10+ and git.

## how it works

1. walks the directory tree looking for `.git` folders
2. for each repo, lists all non-default branches
3. checks the last commit date on each branch
4. computes ahead/behind relative to the default branch (main/master/develop)
5. checks if the branch has already been merged
6. prints a table sorted by age

---

authored by asif
