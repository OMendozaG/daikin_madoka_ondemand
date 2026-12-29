# Daikin Madoka On-Demand maintenance

## Check upstream at the beginning of each work session

1. Inspect `git status -sb` and `git remote -v`. The fork is
   `https://github.com/OMendozaG/daikin_madoka_ondemand.git` (origin).
   In a fresh clone run `git remote add upstream https://github.com/dasimon135/daikin_madoka.git`
   and `git remote set-url --push upstream DISABLED`.
2. Run `git fetch --prune --tags upstream`, `git ls-remote --heads upstream`,
   `gh release view -R dasimon135/daikin_madoka` and
   `git log --oneline HEAD..upstream/main`. Compare the previous heads below
   with the new ones. For **every** branch, including new or rewritten ones,
   inspect `git log --oneline upstream/main..upstream/<branch>` and
   `git diff --stat upstream/main...upstream/<branch>`. Read relevant patches,
   CI results and open PR discussions before recommending a backport.
3. **Update the dated record below after each check**, even if nothing changed.
   Use actual UTC time, latest stable tag, main SHA, all other heads, findings,
   decisions and outstanding work. If offline, keep the last verified record
   and separately note the failed attempt. Never claim a check based on old refs.
4. Check PyPI for pymadoka-ng and review dasimon135/pymadoka main and branches.
   Verify cancellation, pairing policy and typed errors against the pinned wheel.
   Remove the read-only orphan-task workaround only after testing a release
   that includes pymadoka commit `1012ce9`.
5. Integrate changes on a temporary branch from the fork's current main.
   Prefer merging reviewed stable tags to keep shared ancestry. Use
   `git cherry-pick -x` for isolated fixes only. Avoid GitHub's discard/sync
   shortcut, force pushes and copying entire files over the fork. Never merge
   probes or experimental routing changes solely because a branch exists.

## Invariants and release checks

- Keep the MIT license, credits, domain, MAC identifiers, legacy entries,
  on-demand default (300 s), explicit persistent settings, opt-in energy and existing pairing budgets. Preserve
  local adapter and ESPHome proxy support. The separate ESPHome firmware
  is outside the on-demand implementation.
- All short sessions go through `session.py`. Never publish an ACK as state,
  clear keys, open unattended pairing windows or replay failed commands.
- Use Python 3.14 on Linux. Install `requirements-test.txt`, `ruff==0.16.0`
  and mypy. Run `ruff check .`, `python -m mypy`, `python -m compileall -q custom_components tests`
  and `python -m pytest tests -q --cov=custom_components/daikin_madoka`.
  Check CI, Hassfest and Marketplace validation. Test hardware separately
  following README. Keep simulated and physical evidence distinct.
- For previews use a PEP 440 beta manifest version and matching GitHub
  pre-release tag with a leading v. Verify the downloadable daikin_madoka.zip
  contains manifest.json at root. Keep the release and issue links on origin.
  No catalog submissions or upstream PRs before real hardware tests and
  explicit approval. Avoid publishing personal settings, BLE captures or MACs.

## Last verified upstream review

2026-12-29 03:49 UTC. Stable integration `v3.16.2` at `6da13a1`
(GitHub releases API, gh unavailable). No integration or library head
changes since 02:17 UTC. Upstream main and #199 passed CI and Validate.
Fork `8a45227` passed local tests, Hassfest and Marketplace extraction.
No GitHub Actions runs reported for that SHA. No backports for this feature.
Keep branch installs working
without `zip_release` in hacs.json. When only pre-releases exist, Marketplace
can select main and would request a nonexistent release asset for that branch.

| Head | Commit | Decision |
| --- | --- | --- |
| main | 74959d4 | #198 updates Marketplace wording. Fork already documents Marketplace. #193 is separate firmware work. |
| debug/esphome-getfunction-probe | 031dbe4 | Diagnostic GET probes for #175, extra firmware traffic. Excluded. |
| debug/esphome-setpoint-args | 31b588f | Verbose firmware reply logging for #175. Excluded. |
| fix/climate-deprecated-constants | 9a3be7b | #199 defines three climate service argument keys locally. Revisit after review for HA 2027.1 compatibility. |
| fix/contended-proxy-reroute | 327f292 | Handles multiple controllers losing a shared proxy, also touches private routing counters and disconnect callbacks. Revisit after upstream review. Timeout accounting is already present on main. |

pymadoka-ng 0.7.1 is the latest published dependency. Library main
`15af839` already contains fix/connection-teardown (`0d07ac8`),
fix/stale-partial-response (`9910521`) and fix/cli-and-ci-hygiene
(`dfb4423`). Library heads unchanged, CI green. The installed 0.7.1
wheel still cancels background disconnects during cleanup and distinguishes
unreachable devices from pairing failure reasons. Keep the read-only drain
and pairing guards pending a tested release with 1012ce9. No second fork.
