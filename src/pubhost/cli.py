"""pubhost's command line, built with pubcli: `pubhost --help` lists the commands a person or an LLM
runs, and `pubhost --describe` every command, with what it takes and is for. None writes anything.

Each runs in the repository's root, where pubrules.json is. The Terraform modules, terraform.yml and
the actions are used from the repository by commit (README). They don't use this file: where they
check something, they run terraform_moves.py, terraform_pr.py, terraform_deletes.py or site.py with
nothing installed, so pubcli is imported here only and those four stay on the standard library.
"""

from __future__ import annotations

import functools
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pubcli import BadData, Command, ConfigError, Context, NoInput, Program, Unavailable, UsageError

from . import __version__, terraform_moves
from .terraform_moves import Refused, confined

# Who a command is for (pubcli's RULES.md, CLI-02).
ANYONE, MACHINE = ("person", "llm"), ("machine",)
KINDS = {"usage": UsageError, "missing": NoInput, "data": BadData, "config": ConfigError, "unavailable": Unavailable}
# `terraform show -json` writes a plan's sensitive values in plain text, so nobody is invited to make one.
PLAN = "PLAN holds every sensitive value of the plan in plain text: make it in CI, where terraform.yml runs this, not on a laptop"

program = Program(
    "pubhost", __version__, summary="A repository's hosting: its zones, its site and its Terraform files, checked.",
    examples=["pubhost dns check example.eu", "pubhost site check _site --url https://example.eu"],
    docs="https://github.com/Sustenaut/pubhost#readme", issues="https://github.com/Sustenaut/pubhost/issues")


def command(path: str, **kw: Any) -> Callable[[Callable[[Context], int]], Command]:
    """`program.command`, whose handler's refusals end with pubcli's exit code for their kind."""
    made = program.command(path, **kw)

    def take(handler: Callable[[Context], int]) -> Command:
        @functools.wraps(handler)
        def run(ctx: Context) -> int:
            try:
                return handler(ctx)
            except Refused as refused:
                raise KINDS[refused.kind](refused.said) from None
        return made(run)
    return take


def revisions(made: Command) -> None:
    made.operand("base", metavar="BASE", help="the revision the change starts from")
    made.operand("head", metavar="HEAD", help="the revision with the change")


def plan(made: Command) -> None:
    made.operand("plan", metavar="PLAN", help="terraform show -json's output for the saved plan")


def owners(made: Command, *, repository: bool, move: bool) -> None:
    made.option("--ownership", metavar="FILE", required=True, help="the stack's ownership file")
    if repository:
        made.option("--repository", metavar="OWNER/REPO", required=True, help="the stack's repository")
    made.option("--move", metavar="NAME", required=move, help="the move this change belongs to (label terraform-move:NAME)")


program.group("dns", help="A zone in pubrules.json's hosting block.")


@command("dns check", audience=ANYONE, examples=["pubhost dns check example.eu --record www/A"],
         help="Check that every nameserver of a zone gives the same answers and, with dnssec, validates alone against "
              "the pinned keys. It only asks. With no network here no nameserver answers, which reads as a broken zone: "
              "check the connection before you report one.")
def dns_check(ctx: Context) -> int:
    from .dns import check  # noqa: PLC0415
    return check(Path.cwd(), ctx.args.zone, ctx.args.record)


dns_check.operand("zone", metavar="ZONE", help="a zone in pubrules.json's hosting block, such as example.eu")
dns_check.option("--record", metavar="NAME/TYPE", action="append", default=[],
                 help="another rrset to compare, such as www/A; repeat it")


program.group("site", help="A public site's built pages.")


@command("site check", audience=ANYONE, examples=["pubhost site check _site --url https://example.eu"],
         help="Check that every built page names itself and has an Open Graph card with a large enough image, and that "
              "robots.txt lets preview bots in. It reads the directory, never the network.")
def site_check(ctx: Context) -> int:
    from .site import run  # noqa: PLC0415
    return run(Path.cwd(), confined(ctx.args.dir, "the site directory"), ctx.args.url)


site_check.operand("dir", metavar="DIR", help="the built site, such as _site")
site_check.option("--url", metavar="URL", help="the site's https:// address, to find og:image files in DIR")


program.group("terraform", help="A change to Terraform files, or the plan it makes.")


@command("terraform deletes", audience=ANYONE, examples=["pubhost terraform deletes origin/main HEAD"],
         help="Fail if a change deletes a resource or module block and the pull request has no label allowing it. It "
              "reads two revisions' files, so it needs no credentials and cannot see what only a plan shows.")
def deletes(ctx: Context) -> int:
    from .terraform_deletes import run  # noqa: PLC0415
    return run(ctx.args.base, ctx.args.head, ctx.args.labelled, ctx.args.label)


revisions(deletes)
deletes.option("--labelled", action="store_true", help="the pull request has the label")
deletes.option("--label", metavar="NAME", default="terraform-destroy",
               help="its name, for the messages (default: terraform-destroy)")


@command("terraform moves", audience=ANYONE,
         examples=["pubhost terraform moves origin/main HEAD --ownership infra/ownership.json --repository Example/infra"],
         help="Fail if a change's files touch what the ownership file gives to another repository or to a move.")
def moves(ctx: Context) -> int:
    from . import terraform_pr  # noqa: PLC0415
    a = ctx.args
    return terraform_pr.moves(a.base, a.head, confined(a.ownership, "the ownership file"), a.repository, a.move)


revisions(moves)
owners(moves, repository=True, move=False)


@command("terraform release", audience=MACHINE,
         examples=["pubhost terraform release BASE HEAD --ownership infra/ownership.json --move NAME --target target/infra"],
         help="Fail if a move's release forgets what the target's deployed files do not import.")
def release(ctx: Context) -> int:
    from . import terraform_pr  # noqa: PLC0415
    a = ctx.args
    return terraform_pr.release(a.base, a.head, confined(a.ownership, "the ownership file"), a.move,
                                confined(a.target, "the target's files"))


revisions(release)
owners(release, repository=False, move=True)
release.option("--target", metavar="DIR", required=True,
               help="the target stack's Terraform files at the commit it last deployed")


@command("terraform imports", audience=MACHINE, examples=["pubhost terraform imports plan.json"],
         help=f"Fail if a plan that imports changes anything else. {PLAN}.")
def imports(ctx: Context) -> int:
    return terraform_moves.imports(Path(ctx.args.plan))


plan(imports)


@command("terraform ownership", audience=MACHINE,
         examples=["pubhost terraform ownership plan.json --ownership infra/ownership.json --repository Example/infra"],
         help=f"Fail if a plan changes what the ownership file gives to another repository or to a move. {PLAN}.")
def ownership(ctx: Context) -> int:
    a = ctx.args
    return terraform_moves.ownership(Path(a.plan), Path(a.ownership), a.repository, a.move)


plan(ownership)
owners(ownership, repository=True, move=False)


def main(argv: list[str] | None = None) -> int:
    return program.run(argv)


if __name__ == "__main__":
    sys.exit(main())
