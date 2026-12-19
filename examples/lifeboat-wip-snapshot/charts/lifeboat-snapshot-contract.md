# Lifeboat snapshot contract

Lifeboat makes sure unsaved work in a Git checkout also exists on the remote. It is the opposite of a cleanup ship: it only ever adds `wip/` refs.

## What a sweep does

For each listed checkout:

1. **Clean and fully pushed:** skip it.
2. **Otherwise:** build a snapshot commit with a temporary index. The parent is `HEAD`, and the tree is every tracked and untracked file that `.gitignore` allows. Then push it to `refs/heads/wip/<host>/<checkout>/<yyyymmdd>`. If only commits are unpushed, the snapshot is `HEAD` itself.
3. **Write a receipt line:** the status, ref, commit, file count, unpushed count, and any secret files that were left out.

## What it never does

- Change the working tree, the real index, the stash, `HEAD` or the current branch. Sea trials check all five, byte for byte.
- Push local changes to secret-looking files (`.env*`, keys, certificates, credentials). New ones are left out, and committed ones are pinned to their committed version.
- Delete anything, force-push outside `wip/`, merge or open pull requests.

## Contract with the Dredger

`dredger-harbor-hygiene` prunes worktrees and branches. It must not remove one unless a Lifeboat receipt shows a snapshot newer than that checkout's last change.

## Running it

```sh
bun src/lifeboat.ts --list checkouts.txt --receipt lifeboat-receipt.json
bun src/lifeboat.ts --dry-run ~/code/my-repo
```

The command exits non-zero when any checkout could not be snapshotted: no remote, not a repository, or a push error. Those are the ones that need a person.
