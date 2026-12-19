#!/usr/bin/env bun
// Lifeboat: nightly, non-destructive snapshot of unsaved Git work.
//
// For each checkout, pushes uncommitted changes (tracked + untracked, honouring .gitignore)
// and unpushed commits to refs/heads/wip/<host>/<checkout>/<yyyymmdd>. It builds the
// snapshot with a temporary index and commit-tree, so the working tree, real index, stash
// and current branch are never touched. Secret-looking files are left out and reported.
//
// Usage: bun src/lifeboat.ts [--host NAME] [--remote origin] [--dry-run] [--receipt FILE] <checkout>...
//        bun src/lifeboat.ts --list checkouts.txt

import { mkdtempSync, rmSync, writeFileSync, readFileSync } from "node:fs";
import { tmpdir, hostname } from "node:os";
import { basename, join, resolve } from "node:path";
import { parseArgs } from "node:util";

export const SECRET = /(^|\/)(\.env(\..*)?|.*\.pem|.*\.p12|.*\.key|id_(rsa|ed25519|ecdsa)(\.pub)?|.*credentials.*\.json|.*secret.*)$/i;

export type Outcome =
  | { checkout: string; status: "clean" }
  | { checkout: string; status: "not-a-repo" | "no-remote" | "error"; detail: string }
  | {
      checkout: string;
      status: "snapshotted" | "unchanged" | "would-snapshot";
      ref: string;
      commit: string;
      files: number;
      unpushed: number;
      skipped_secrets: string[];
    };

function git(cwd: string, args: string[], env: Record<string, string> = {}, raw = false) {
  const p = Bun.spawnSync(["git", ...args], { cwd, env: { ...process.env, ...env }, stdout: "pipe", stderr: "pipe" });
  const out = p.stdout.toString();
  // Porcelain output starts with a status column that may be a space; never trim it.
  return { ok: p.exitCode === 0, out: raw ? out : out.trim(), err: p.stderr.toString().trim() };
}

const slug = (s: string) => s.replace(/[^A-Za-z0-9._-]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 80) || "checkout";
const EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904";

export function snapshot(checkout: string, opts: { host: string; remote: string; date: string; dryRun?: boolean }): Outcome {
  const dir = resolve(checkout);
  if (!git(dir, ["rev-parse", "--is-inside-work-tree"]).ok) return { checkout: dir, status: "not-a-repo", detail: "not a git work tree" };
  const remoteUrl = git(dir, ["remote", "get-url", opts.remote]);
  const head = git(dir, ["rev-parse", "--verify", "-q", "HEAD"]);
  const headSha = head.ok ? head.out : null;

  const porcelain = git(dir, ["status", "--porcelain", "-z", "--untracked-files=all"], {}, true).out;
  // -z entries are "XY path"; a rename or copy is followed by an extra entry holding the old path.
  const changed: string[] = [];
  const entries = porcelain.split("\0");
  for (let i = 0; i < entries.length; i++) {
    const e = entries[i];
    if (e.length < 4) continue;
    changed.push(e.slice(3));
    if (e[0] === "R" || e[0] === "C") i++;
  }
  const unpushed = headSha ? Number(git(dir, ["rev-list", "--count", "HEAD", "--not", "--remotes"]).out || "0") : 0;
  if (!changed.length && !unpushed) return { checkout: dir, status: "clean" };
  if (!remoteUrl.ok) return { checkout: dir, status: "no-remote", detail: `remote '${opts.remote}' not configured` };

  const top = git(dir, ["rev-parse", "--show-toplevel"]).out;
  const tmp = mkdtempSync(join(tmpdir(), "lifeboat-"));
  const env = { GIT_INDEX_FILE: join(tmp, "index") };
  try {
    const seed = git(dir, ["read-tree", headSha ?? EMPTY_TREE], env);
    if (!seed.ok) return { checkout: dir, status: "error", detail: seed.err };
    const add = git(top, ["add", "-A", "--", "."], env);
    if (!add.ok) return { checkout: dir, status: "error", detail: add.err };
    const staged = git(top, ["ls-files", "-z"], env).out.split("\0").filter(Boolean);
    // Never ship local changes to secret-looking files: new ones are dropped, committed ones
    // are pinned to their HEAD version (already on the remote).
    const committed = new Set(headSha ? git(top, ["ls-tree", "-r", "-z", "--name-only", headSha]).out.split("\0") : []);
    const changedSet = new Set(changed);
    const skipped = staged.filter((f) => SECRET.test(f) && (changedSet.has(f) || !committed.has(f)));
    for (const f of skipped)
      committed.has(f) ? git(top, ["reset", "-q", headSha!, "--", f], env) : git(top, ["rm", "--cached", "-q", "--", f], env);
    const tree = git(dir, ["write-tree"], env).out;

    const ref = `refs/heads/wip/${slug(opts.host)}/${slug(basename(top))}/${opts.date}`;
    const headTree = headSha ? git(dir, ["rev-parse", `${headSha}^{tree}`]).out : EMPTY_TREE;
    // Nothing uncommitted (after excluding secrets): the snapshot is HEAD itself.
    const commit =
      tree === headTree && headSha
        ? headSha
        : git(dir, ["commit-tree", tree, ...(headSha ? ["-p", headSha] : []), "-m", `lifeboat: snapshot of ${top} on ${opts.host} (${opts.date})`], {
            ...env,
            GIT_AUTHOR_NAME: "Lifeboat",
            GIT_AUTHOR_EMAIL: "lifeboat@futr.work",
            GIT_COMMITTER_NAME: "Lifeboat",
            GIT_COMMITTER_EMAIL: "lifeboat@futr.work",
          }).out;
    if (!/^[0-9a-f]{40}$/.test(commit)) return { checkout: dir, status: "error", detail: "commit-tree failed" };

    const base = { checkout: dir, ref, commit, files: changed.length - skipped.length, unpushed, skipped_secrets: skipped };
    const existing = git(dir, ["ls-remote", opts.remote, ref]).out.split(/\s+/)[0];
    if (existing) {
      const existingTree = git(dir, ["rev-parse", "-q", "--verify", `${existing}^{tree}`]);
      if (existing === commit || (existingTree.ok && existingTree.out === tree)) return { ...base, status: "unchanged" };
    }
    if (opts.dryRun) return { ...base, status: "would-snapshot" };
    // A new snapshot on the same day replaces that day's wip ref. Only wip/ refs are ever force-updated.
    const push = git(dir, ["push", "-q", "--no-verify", "--force", opts.remote, `${commit}:${ref}`]);
    if (!push.ok) return { checkout: dir, status: "error", detail: push.err.split("\n").slice(-1)[0] };
    return { ...base, status: "snapshotted" };
  } finally {
    rmSync(tmp, { recursive: true, force: true });
  }
}

export function sweep(checkouts: string[], opts: { host: string; remote: string; date?: string; dryRun?: boolean }) {
  const date = opts.date ?? new Date().toISOString().slice(0, 10).replaceAll("-", "");
  const outcomes = checkouts.map((c) => {
    try {
      return snapshot(c, { ...opts, date });
    } catch (e) {
      return { checkout: c, status: "error", detail: String(e) } as Outcome;
    }
  });
  const count = (s: string) => outcomes.filter((o) => o.status === s).length;
  return {
    schema: "lifeboat.receipt.v1",
    host: opts.host,
    date,
    dry_run: !!opts.dryRun,
    totals: {
      checkouts: outcomes.length,
      snapshotted: count("snapshotted") + count("would-snapshot"),
      unchanged: count("unchanged"),
      clean: count("clean"),
      problems: count("error") + count("no-remote") + count("not-a-repo"),
    },
    outcomes,
  };
}

if (import.meta.main) {
  const { values, positionals } = parseArgs({
    args: Bun.argv.slice(2),
    allowPositionals: true,
    options: {
      host: { type: "string", default: hostname().split(".")[0] },
      remote: { type: "string", default: "origin" },
      list: { type: "string" },
      receipt: { type: "string" },
      "dry-run": { type: "boolean", default: false },
    },
  });
  const listed = values.list ? readFileSync(values.list, "utf8").split("\n").map((l) => l.trim()).filter((l) => l && !l.startsWith("#")) : [];
  const receipt = sweep([...listed, ...positionals], { host: values.host!, remote: values.remote!, dryRun: values["dry-run"] });
  const text = JSON.stringify(receipt, null, 2);
  if (values.receipt) writeFileSync(values.receipt, text + "\n");
  console.log(text);
  process.exit(receipt.totals.problems ? 1 : 0);
}
