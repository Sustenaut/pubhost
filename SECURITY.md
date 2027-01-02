# Security

## Reporting a vulnerability

<!-- pubrules:begin report -->

Report it privately through GitHub: [report a vulnerability](https://github.com/Sustenaut/pubhost/security/advisories/new) (the repository's Security tab, "Report a vulnerability"). Please don't open a public issue for it.

Say which version is affected, how to reproduce it, and what an attacker could do.

<!-- pubrules:end report -->

## Supported versions

<!-- pubrules:begin versions -->

Releases are cut only from `main`, with pubrel. A fix is released as the next version of `pubhost`. Earlier versions get no separate fixes.

<!-- pubrules:end versions -->

## What pubhost protects against

Terraform runs only for commits on the default branch, and no Google key is stored:
each run gets its access from Google for that run. A pull request's own code never
runs with the account's rights. Removing a resource needs a label. The plan file
never leaves the runner. The Bitwarden program is checked against a pinned SHA-256.

All of this rests on two settings: the GitHub environment must take the default
branch alone, and Google must trust that environment alone. Otherwise a workflow on
any branch can get the same access.

- With `secrets: true`, the default, that environment stores `BWS_ACCESS_TOKEN` or
  `PUBSEC_VALUES`.
- The plan's text is in the run's log and summary, which everyone can read in a
  public repository.
- Terraform itself is installed without a pinned version. `deploy-static` runs
  wrangler by version, not by hash, with the Cloudflare token.
- Without `known-hosts`, `deploy-static` trusts whatever key the server offers.
- The label check catches mistakes. It doesn't stop a pull request written to get
  round it, and whoever can merge to the default branch can change the
  infrastructure.

## What is checked

<!-- pubrules:begin checks -->

| CI checks | Pull request | Merge queue | Push to `main` |
|---|---|---|---|
| The tests pass (`make functional`), and the files pubrules manages are current | yes | yes | yes |
| The Python advisories for the locked dependencies | yes | yes | yes |
| OSV-Scanner: known vulnerabilities in the locked dependencies | yes | yes | yes |
| GitHub's review of the dependencies a change adds | yes | yes | no |
| SonarQube Cloud's scan, which on `main` only reports | yes | no | yes |

CI may skip a check that already passed on the same files. CI may also skip checks for a change to only `audit/`, `docs/`, the changelog, change notes and a release's records and version lines, where no code names what changed.

`ci.yml` has these jobs too:

- `release`, on a pull request, runs `pubrel check`, which holds that a change to the code records what it changes and that a release is signed and has the version its changes require. On a push to `main` it tags the version that was released, which it has the right to do.

The other workflows:

- `hosting.yml` runs on a push to `main`, on a pull request and in the merge queue.
- `integrations.yml` runs on a pull request, in the merge queue and on a push to `main`.
- `wheel.yml` runs when a release is published and when a person starts it.

Only other workflows start `terraform.yml`.

<!-- pubrules:end checks -->

## How a release is made

<!-- pubrules:begin releases -->

`pubrel prepare` makes a release's signed record and a pull request that carries it. The release is tagged once that is merged into `main`.

The release's record is signed with a key release.json lists for `schryer`. release.json names no security check to run as the release is cut. CI audits the locked dependencies before that, on every pull request.

`wheel.yml` builds the wheel from the release's tag and attaches it to the release on GitHub. It uploads the same file to PyPI by trusted publishing, so no PyPI token is stored.

What each release's record holds is in [CHANGELOG.md](https://github.com/Sustenaut/pubhost/blob/main/CHANGELOG.md).

<!-- pubrules:end releases -->
