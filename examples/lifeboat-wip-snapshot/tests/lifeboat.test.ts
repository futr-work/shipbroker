import { describe, expect, test, beforeEach } from "bun:test";
import { mkdtempSync, writeFileSync, mkdirSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { sweep, SECRET } from "../src/lifeboat";

const sh = (cwd: string, ...args: string[]) => {
  const p = Bun.spawnSync(["git", ...args], { cwd, stdout: "pipe", stderr: "pipe" });
  if (p.exitCode !== 0) throw new Error(`git ${args.join(" ")}: ${p.stderr}`);
  return p.stdout.toString().trim();
};
const opts = { host: "trial-host", remote: "origin", date: "20261219" };

let remote: string, work: string;
beforeEach(() => {
  const root = mkdtempSync(join(tmpdir(), "lifeboat-trial-"));
  remote = join(root, "remote.git");
  work = join(root, "work");
  sh(root, "init", "-q", "--bare", remote);
  sh(root, "init", "-q", "-b", "main", work);
  sh(work, "config", "user.email", "t@t");
  sh(work, "config", "user.name", "t");
  writeFileSync(join(work, ".gitignore"), "node_modules/\n");
  writeFileSync(join(work, "app.ts"), "export const v = 1;\n");
  sh(work, "add", ".");
  sh(work, "commit", "-q", "-m", "init");
  sh(work, "remote", "add", "origin", remote);
  sh(work, "push", "-q", "origin", "main");
});

// Everything a user could lose or notice: HEAD, branch, index, stash, status, file bytes.
const fingerprint = (dir: string) => ({
  head: sh(dir, "rev-parse", "HEAD"),
  branch: sh(dir, "branch", "--show-current"),
  index: readFileSync(join(dir, ".git", "index")).toString("base64"),
  stash: sh(dir, "stash", "list"),
  status: sh(dir, "status", "--porcelain", "--untracked-files=all"),
});

describe("lifeboat sweep", () => {
  test("a clean, fully pushed checkout is skipped", () => {
    expect(sweep([work], opts).outcomes[0].status).toBe("clean");
  });

  test("snapshots uncommitted work without touching the checkout, and leaves secrets out", () => {
    writeFileSync(join(work, "app.ts"), "export const v = 2;\n");
    mkdirSync(join(work, "tools"));
    writeFileSync(join(work, "tools", "radar.ts"), "// unsaved tool\n");
    writeFileSync(join(work, ".env"), "API_KEY=do-not-ship\n");
    sh(work, "add", "app.ts"); // a partially staged index must survive untouched
    const before = fingerprint(work);

    const r = sweep([work], opts);
    const o = r.outcomes[0] as any;
    expect(o.status).toBe("snapshotted");
    expect(o.ref).toBe("refs/heads/wip/trial-host/work/20261219");
    expect(o.skipped_secrets).toEqual([".env"]);
    expect(fingerprint(work)).toEqual(before);

    const files = sh(remote, "ls-tree", "-r", "--name-only", o.ref).split("\n");
    expect(files).toContain("tools/radar.ts");
    expect(files).not.toContain(".env");
    expect(sh(remote, "show", `${o.ref}:app.ts`)).toBe("export const v = 2;");
  });

  test("a second run with no changes is a no-op", () => {
    writeFileSync(join(work, "notes.md"), "draft\n");
    expect((sweep([work], opts).outcomes[0] as any).status).toBe("snapshotted");
    expect((sweep([work], opts).outcomes[0] as any).status).toBe("unchanged");
  });

  test("unpushed commits on a never-pushed branch are rescued", () => {
    sh(work, "switch", "-q", "-c", "feature/never-pushed");
    writeFileSync(join(work, "feature.ts"), "export {};\n");
    sh(work, "add", ".");
    sh(work, "commit", "-q", "-m", "local only");
    const o = sweep([work], opts).outcomes[0] as any;
    expect(o.status).toBe("snapshotted");
    expect(o.unpushed).toBe(1);
    expect(o.commit).toBe(sh(work, "rev-parse", "HEAD"));
    expect(sh(remote, "rev-parse", o.ref)).toBe(o.commit);
  });

  test("a modified committed secret is pinned to its committed version", () => {
    writeFileSync(join(work, ".env.example"), "KEY=\n");
    sh(work, "add", ".");
    sh(work, "commit", "-q", "-m", "example env");
    sh(work, "push", "-q", "origin", "main");
    writeFileSync(join(work, ".env.example"), "KEY=real-value\n");
    writeFileSync(join(work, "ok.ts"), "1\n");
    const o = sweep([work], opts).outcomes[0] as any;
    expect(o.skipped_secrets).toEqual([".env.example"]);
    expect(sh(remote, "show", `${o.ref}:.env.example`)).toBe("KEY=");
  });

  test("dry run pushes nothing; missing remote and non-repos are reported, not fatal", () => {
    writeFileSync(join(work, "x.txt"), "x\n");
    const dry = sweep([work], { ...opts, dryRun: true });
    expect(dry.outcomes[0].status).toBe("would-snapshot");
    expect(sh(remote, "for-each-ref", "refs/heads/wip")).toBe("");
    const lonely = mkdtempSync(join(tmpdir(), "lifeboat-noremote-"));
    sh(lonely, "init", "-q");
    writeFileSync(join(lonely, "a"), "a\n");
    const r = sweep([lonely, tmpdir()], opts);
    expect(r.outcomes.map((o) => o.status)).toEqual(["no-remote", "not-a-repo"]);
    expect(r.totals.problems).toBe(2);
  });

  test("a staged rename counts once and the moved file is in the snapshot", () => {
    sh(work, "mv", "app.ts", "main.ts");
    const o = sweep([work], opts).outcomes[0] as any;
    expect(o.files).toBe(1);
    expect(sh(remote, "ls-tree", "-r", "--name-only", o.ref)).toContain("main.ts");
  });

  test("secret pattern", () => {
    for (const f of [".env", "app/.env.local", "server.pem", "id_ed25519", "gcp-credentials.json", "my_secret.txt"]) expect(SECRET.test(f)).toBe(true);
    for (const f of ["environment.ts", "src/keyboard.ts", "README.md"]) expect(SECRET.test(f)).toBe(false);
  });
});
