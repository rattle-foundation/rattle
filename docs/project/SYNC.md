# Taking changes from Open Rattle

This project began as a copy of [Open Rattle](https://github.com/openrattleorg/rattle), and the history is shared. We take over their good changes from time to time. This is a working note for whoever does the merge.

## Why a plain merge does not work

We moved the notes from the root into `docs/project`, and dropped parts of their setup (the web page, the merge bot, the CI slot budget, the stats and Cloudflare files). Every later change of theirs to a moved file meets a rename, and every change to a dropped file meets a deletion. A plain `git merge` turns each of those into a conflict.

## What the tool does

`tools/sync/sync.py` applies the moves in `tools/sync/moves.json` to two trees, the last commit that both histories share and their new `main`, and then merges those two together with ours. That is a three-way merge of trees that all lie in our layout, so only real differences conflict. It makes a merge commit with your `HEAD` and their commit as parents, on a new branch, and changes nothing in your checkout.

```
git fetch https://github.com/openrattleorg/rattle.git main
python3 tools/sync/sync.py FETCH_HEAD --dry     # what would happen
python3 tools/sync/sync.py FETCH_HEAD           # make the branch sync-<their commit>
```

Before it merges, it lists:

- **Not taken:** files they changed that we dropped or rewrote (`CONTRIBUTING.yaml` and `GOVERNANCE.yaml` became `CONTRIBUTING.md` and `GOVERNANCE.md`). Read their change and carry over by hand what we want.
- **New on their side, taken:** workflows and scripts that are new there. Read them before you push: they may need a bot or a budget that we do not have.

Exit status is 0 when it merged cleanly and 1 on conflicts. In that case the branch holds the conflict markers, and you finish by hand: `git switch sync-<commit>`, fix, commit. Then run `python3 tools/check.py` and open a pull request as for any change.

## When we move something else

Add the new place to `tools/sync/moves.json` in the same pull request: `moves` for a file or folder note that changed its path, `drop_prefixes` and `drop_files` for what we removed, `ours` for a file we rewrote under another name. `.github/scripts/test_sync.py` checks that the table agrees with the tree.
