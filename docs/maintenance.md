# Maintenance of home-asistant-daikin_madoka

## Check upstream at the beginning of each work session

1. Inspect `git status -sb` and `git remote -v`. The fork is
   `https://github.com/OMendozaG/home-asistant-daikin_madoka.git`.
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
  contains manifest.json at root. Keep the release and issue links on the fork.
  No catalog submissions or upstream PRs before real hardware tests and
  explicit approval. Avoid publishing personal settings, BLE captures or MACs.

## Last verified upstream review

2027-01-01 15:04 UTC. Stable integration `v3.16.3` at `2c27f90`
(GitHub releases API, gh unavailable). Upstream CI, Validate and ESPHome
passed. Merged PRs #193 and #201 affect separate ESPHome firmware. Open
documentation PR #202 and pymadoka status ring PR #29 do not affect mode
or fan selection. All heads unchanged. No backports selected. Keep the
climate argument change in #199 separate for HA 2027.1. Test pending mode
and fan selections and both timestamps on hardware in both connection modes.
Keep branch installs working
without `zip_release` in hacs.json. When only pre-releases exist, Marketplace
can select main and would request a nonexistent release asset for that branch.

| Head | Commit | Decision |
| --- | --- | --- |
| main | 3eca5a0 | #193 and #201 change ESPHome request handling and link cleanup. Excluded. |
| docs/display-levels | fae9211 | #202 documents display levels, ESPHome deployment and pairing. Review separately. |
| debug/esphome-getfunction-probe | 031dbe4 | Diagnostic GET probes for #175, extra firmware traffic. Excluded. |
| debug/esphome-setpoint-args | 31b588f | Verbose firmware reply logging for #175. Excluded. |
| fix/contended-proxy-reroute | 327f292 | Handles multiple controllers losing a shared proxy, also touches private routing counters and disconnect callbacks. Revisit after upstream review. Timeout accounting is already present on main. |

pymadoka-ng 0.7.1 is the latest published dependency. Library main
`15af839` already contains fix/connection-teardown (`0d07ac8`),
fix/stale-partial-response (`9910521`) and fix/cli-and-ci-hygiene
(`dfb4423`). Library heads unchanged, CI green. The installed 0.7.1
wheel still cancels background disconnects during cleanup and distinguishes
unreachable devices from pairing failure reasons. Keep the read-only drain
and pairing guards pending a tested release with 1012ce9. No second fork.
