# Stage 0.2 — Task 0.2-02: Worktree Backup Verification Report

**Scope label:** box copy, not laptop. This backup protects the **box extract only**. The laptop worktree is **NOT backed up by this step**: classification **BLOCKED (laptop offline)**. A laptop-side backup is still required (see the prompt in §6).
**Authorised by:** owner message t301u (Task 0.2-02). This is the only write outside the reports directory. No git command that writes was run; no stage, commit or push.
**Time:** backup directory timestamp `20261204T071636Z` (UTC) = 2026-12-04 12:46 IST.

## 1. Result
| Item | Value | Class |
|---|---|---|
| Backup path | `/workspace/adr-backups-box/20261204T071636Z-integration-worktree/` (new; `mkdir` without `-p` on the leaf, so it fails if it exists. Nothing overwritten) | VERIFIED |
| Source | `/workspace/adr-scope-audit/.worktrees/adr-completion-integration/` (590 files: tracked + untracked + git-ignored, incl. its `.git` file) + `.git/worktrees/adr-completion-integration/` (6 files: HEAD, ORIG_HEAD, commondir, gitdir, index, logs) + `.git/refs/heads/adr-completion-integration` (1 file) | VERIFIED |
| Files backed up | **597** | VERIFIED |
| Copy method | `cp -a` (preserves mtimes, modes) into `tree/` | VERIFIED |
| Manifest | `SHA256SUMS.source.txt`, 597 lines, computed from the **source**; manifest SHA-256 = `a19203a42ab4ba460f0d80a6c477af0cb7094f383941ddc8e6443c67cbfd9da3` | VERIFIED |
| Copy verify | `sha256sum -c` of the manifest inside `tree/`: **597/597 OK, 0 mismatch** | VERIFIED |
| Metadata verify | type + path + mtime + mode for 668 entries (597 files + 71 dirs): **identical** source vs `tree/` | VERIFIED |
| Archive | `integration-worktree.tar.gz` (4,993,072 bytes), SHA-256 `6e6e4d6f3aa9ff2a815b9e71186fd0fc00b969af1a247260821e03e068fe8106` (in `SHA256SUMS.tarball.txt`) | VERIFIED |
| Archive verify | extracted to `extract-verify/`; `sha256sum -c`: **597/597 OK, 0 mismatch**; paths + mtimes identical (1 s resolution). Extracted file modes show 644 (umask on extraction, non-root). The archive itself stores the original modes (`tar -tvzf`); use `tar -xpzf` to restore them | VERIFIED |
| Source unchanged | file-list snapshot (path, size, mtime) of the whole `/workspace/adr-scope-audit`: 5,787 files, SHA-256 `d543856106127ddac096ee7efca42bafc818aecf8f590db395d8737c7cf34d47` before and after the backup; `cmp` identical | VERIFIED |

## 2. What the backup contains
- All 40 modified tracked files and the 77 untracked files identified in Stage 0, incl. `src/deep_research/tenancy/` (10 files), `alembic/versions/0003–0006`, native provider gateways, 16 new test files, `docs/project/P0-2_WORKING_NOTES.md`.
- Git-ignored local content in the worktree (e.g. `data/vector_store/research_memory.json`, `data/benchmarks/`).
- The worktree's git metadata (index, HEAD, logs), so the uncommitted state could be re-attached on a machine with the main repository.

## 3. What it does NOT contain
- The main repository object store (`.git/objects`). The base commit `e6d78cc` lives in the main repo. A restore needs that repo (laptop or the box extract).
- The other 8 worktrees (out of scope of 0.2-02).
- **The laptop copy.** Box-copy vs laptop differences remain **UNRESOLVED**.

## 4. Restore procedure (documentation only; not executed)
1. `tar -xpzf integration-worktree.tar.gz -C <NEW empty dir>`.
2. `cd <dir> && sha256sum -c SHA256SUMS.source.txt` (expect 597 OK).
3. Copy files back only with explicit owner approval. Never over a newer working tree without a diff review.

## 5. Findings
| ID | Severity | Finding | Class |
|---|---|---|---|
| BK-01 | INFO | Box backup complete and verified (597/597, twice: copy and tar) | VERIFIED |
| BK-02 | HIGH | The laptop worktree (the authoritative one) has no verified backup recorded anywhere | BLOCKED (laptop offline) |
| BK-03 | LOW | The worktree `.git` file points to a Windows path. A box restore cannot run git inside it without `git worktree repair`, which needs owner approval | VERIFIED |

## 6. Laptop-side backup: ready-to-paste prompt (OpenCode / Hermes)
```text
TASK: Laptop backup of the ADR integration worktree. READ-ONLY on the repository.
ROOT (verify first, STOP if different): C:\Users\leela\Desktop\My Projects\agentic-deep-research
SOURCE 1: <ROOT>\.worktrees\adr-completion-integration   (everything: tracked, untracked, ignored, the .git file)
SOURCE 2: <ROOT>\.git\worktrees\adr-completion-integration
SOURCE 3: <ROOT>\.git\refs\heads\adr-completion-integration (if it exists; else note "packed ref")
DESTINATION: a NEW folder OUTSIDE the repository and OUTSIDE OneDrive and OUTSIDE any existing "adr-backups" folder:
  C:\Users\leela\ADR-BACKUPS-LAPTOP\<UTC yyyyMMddTHHmmssZ>-integration-worktreeRULES:
- If the destination folder already exists: STOP. Never overwrite, never merge into an existing backup.
- Do NOT run any git command that writes (no add/commit/stash/reset/clean/checkout/switch/worktree repair/prune/gc). Read-only git (status --porcelain, rev-parse, log -1) is allowed.
- Do not delete, move or edit anything in the repository. Do not print .env contents or any secret.
STEPS:
1. Record: git -C <SOURCE 1> rev-parse HEAD; git -C <SOURCE 1> branch --show-current; git -C <SOURCE 1> status --porcelain | Measure-Object -Line  (expect HEAD e6d78ccef7bed3eb82fdb277bebb6c7c7f47edb6, branch adr-completion-integration, ~86 entries; report the actual numbers).
2. Create the NEW destination folder (fail if it exists): New-Item -ItemType Directory -Path <DEST> -ErrorAction Stop
3. Copy preserving timestamps: robocopy "<SOURCE 1>" "<DEST>\tree\.worktrees\adr-completion-integration" /E /COPY:DAT /DCOPY:DAT /R:1 /W:1 /XJ ; same for SOURCE 2 into <DEST>\tree\.git\worktrees\adr-completion-integration ; copy SOURCE 3 file if present.
4. Manifest from the SOURCE: Get-ChildItem -Recurse -File on each source, Get-FileHash -Algorithm SHA256, write "<hash>  <relative path>" lines to <DEST>\SHA256SUMS.source.txt (UTF-8, no BOM).
5. Verify: recompute SHA-256 for every file in <DEST>\tree and compare with the manifest. Report: file count source, file count backup, matches, mismatches (list any).
6. Archive: Compress-Archive or tar -czf <DEST>\integration-worktree.tar.gz -C <DEST>\tree . ; record its SHA-256; extract to <DEST>\extract-verify and repeat the step-5 comparison.
7. Re-run step 1 and confirm the status count and HEAD are unchanged.
REPORT: destination path, counts, manifest SHA-256, archive SHA-256, mismatches (must be 0), HEAD/branch/status before and after. STOP after the report.
```
