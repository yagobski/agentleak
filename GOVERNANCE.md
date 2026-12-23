# Governance

This document says who decides what in AgentLeak, how a decision is made, and
how someone else can come to share that responsibility.

## Where the project stands

AgentLeak has **one maintainer today**: Faouzi El Yagoubi
([@yagobski](https://github.com/yagobski)). The maintainer reviews and merges pull
requests, cuts releases and answers security reports. Nobody else has merge or
release rights.

That is a risk for anyone who depends on the project, and it is stated here
instead of being left for you to find. **A second maintainer is being sought.**
The path is described under "Becoming a maintainer". Until there are two:

- every release is built and published by a workflow in this repository
  (`.github/workflows/release.yml`), not from a personal machine, so the
  process is written down and can be taken over;
- the scoring function, the report format and the public API are covered by
  the tests described in [docs/stability.md](docs/stability.md), so a change to
  them is visible in a pull request whoever writes it;
- the code is under the MIT licence. If the project stopped, anyone could fork
  it and continue.

## Roles

| Role | Who | Can do |
| --- | --- | --- |
| **User** | Anyone who runs AgentLeak | Open issues and discussions, report wrong scores, report vulnerabilities privately |
| **Contributor** | Anyone with a merged pull request | The above, and is credited in the release notes |
| **Reviewer** | Contributors invited by a maintainer | Triage and label issues, review pull requests. A reviewer's approval is taken into account but does not merge |
| **Maintainer** | Listed above | Merge pull requests, cut releases, handle security reports, invite reviewers |

There are no reviewers yet. The role exists so that the step from contributor
to maintainer is not a single jump.

## How decisions are made

**Ordinary changes** (a bug fix, a detector, an adapter, documentation) are
decided in the pull request. A maintainer merges when the checks pass and the
review questions are answered. A maintainer's own changes also go through a
pull request with passing checks. While there is one maintainer, those pull
requests are merged without a second approval; that ends when there are two.

**Changes to a frozen surface** follow [docs/stability.md](docs/stability.md):
the report format, the score, the public Python API, CLI flags and exit codes.
In addition to the rules there:

- the change is proposed in an issue that explains what breaks and for whom;
- the issue stays open for comments for at least 14 days before the change is
  merged, except for a security fix;
- the decision and its reason are written in the issue before it is closed.

**Changes to scoring or to the level taxonomy** also need a written
justification that refers to the legal or published basis for the level, and
the list of bundled scenarios whose score moves.

**Disagreement.** Anyone can object in the issue or the pull request, with
reasons. The maintainers try to reach agreement. If they cannot, the
maintainers decide by majority; with one maintainer, that person decides, and records
the objection and the reason for the decision in the thread.

**This document** changes by pull request, open for comments for 14 days.

## Releases

- Only maintainers can push a release tag. The tag starts the release
  workflow, which builds, verifies and publishes to PyPI through a trusted
  publisher; no personal API token is involved. The steps are in
  [docs/releasing.md](docs/releasing.md).
- A release that changes a frozen surface or a score says so in its changelog
  entry, as [docs/stability.md](docs/stability.md) requires.
- A new maintainer receives release rights at the same time as merge rights.
  There is no separate release role.

## Becoming a maintainer

There is no fixed quota; the list below is what the current maintainer looks
for, so that you can see where you stand.

1. Several merged pull requests over three months or more, at least one of
   them in detection, scoring or an adapter, with tests in both directions (a
   leak that is caught and clean text that is left alone).
2. Useful reviews of other people's pull requests or issue triage, as a
   reviewer.
3. Evidence of the project's working rules in your contributions: synthetic
   data only, every published number backed by a command that reproduces it,
   no claim beyond what was measured.
4. Two-factor authentication on your GitHub account, and agreement to handle
   security reports privately as [SECURITY.md](SECURITY.md) describes.

A maintainer proposes the nomination in an issue. It is accepted if no
maintainer objects within 14 days. The new maintainer is added to this file.

If you want to work toward this, say so in a discussion or in your pull
request. The starting points are in
[docs/good-first-issues.md](docs/good-first-issues.md) and
[CONTRIBUTING.md](CONTRIBUTING.md).

A maintainer who has been inactive for twelve months, or who asks to step
down, moves to an "emeritus" list in this file and loses merge and release
rights. They can return by the same nomination process.

## The open-source engine and the hosted service

The current maintainer also operates AgentLeak Cloud, the hosted service at
www.agentleak.org, which is built on this engine with add-ons that are not
open source. To keep the two apart:

- everything needed to capture traces, detect, score, gate CI and write
  reports is in this repository under the MIT licence, and runs locally with
  no account and no network call;
- the engine does not depend on the hosted service. Add-ons attach through
  the extension hooks documented in [docs/extensions.md](docs/extensions.md);
  the published wheel contains none;
- a contribution is never refused, and a feature is never removed from this
  repository, for the reason that the hosted service sells something similar.
  If you think that happened, say so in the pull request or the issue; the
  answer will be given there in public.

## Security

Vulnerabilities are reported privately, as [SECURITY.md](SECURITY.md)
describes. Maintainers handle them. The fix, the affected versions and the
credit are published in the release notes.

## Code of conduct

[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) applies to every project space.
Maintainers enforce it.
