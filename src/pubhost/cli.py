"""pubhost: a repository's hosting, checked live.

    pubhost dns check ZONE [--record NAME/TYPE...]
    pubhost site check DIR [--url URL]
    pubhost terraform deletes BASE HEAD [--labelled]
    pubhost terraform imports PLAN
    pubhost terraform ownership PLAN --ownership FILE --repository OWNER/REPO [--move NAME]
    pubhost terraform moves BASE HEAD --ownership FILE --repository OWNER/REPO [--move NAME]
    pubhost terraform release BASE HEAD --ownership FILE --move NAME --target DIR

Each runs in the repository's root, where pubrules.json is. The Terraform
modules, terraform.yml and the deploy-static and docker-build actions are
used from the repository by commit (README).
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

from . import __version__


def parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pubhost", description=__doc__.split("\n")[0])
    parser.add_argument("--version", action="version", version=f"pubhost {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("dns", help="check a zone in pubrules.json's hosting block, live")
    dns = p.add_subparsers(dest="dns_command", required=True)
    p = dns.add_parser("check", help="every nameserver gives the same answers and, with dnssec, "
                                     "validates alone against the pinned keys")
    p.add_argument("zone", help="a zone in pubrules.json's hosting block, such as example.eu")
    p.add_argument("--record", action="append", default=[], metavar="NAME/TYPE",
                   help="another rrset to compare, such as www/A; repeat it")
    p = commands.add_parser("terraform", help="read a change to Terraform files")
    terraform = p.add_subparsers(dest="terraform_command", required=True)
    p = terraform.add_parser("deletes", help="fail if a change deletes a resource or module block "
                                             "and the pull request has no label allowing it")
    p.add_argument("base", help="the revision the change starts from")
    p.add_argument("head", help="the revision with the change")
    p.add_argument("--labelled", action="store_true", help="the pull request has the label")
    p.add_argument("--label", default="terraform-destroy", help="its name, for the messages")
    p = terraform.add_parser("imports", help="fail if a plan that imports changes anything else")
    p.add_argument("plan", type=Path, help="terraform show -json's output for the saved plan")
    p = terraform.add_parser("ownership", help="fail if a plan changes what the ownership file "
                                               "gives to another repository or to a move")
    p.add_argument("plan", type=Path, help="terraform show -json's output for the saved plan")
    p.add_argument("--ownership", type=Path, required=True, help="the stack's ownership file")
    p.add_argument("--repository", required=True, help="the stack's repository, OWNER/REPO")
    p.add_argument("--move", help="the move this change belongs to (label terraform-move:NAME)")
    p = terraform.add_parser("moves", help="fail if a pull request's files touch what the ownership "
                                           "file gives to another repository or to a move")
    p.add_argument("base", help="the revision the change starts from")
    p.add_argument("head", help="the revision with the change")
    p.add_argument("--ownership", type=Path, required=True, help="the stack's ownership file")
    p.add_argument("--repository", required=True, help="the stack's repository, OWNER/REPO")
    p.add_argument("--move", help="the move this change belongs to (label terraform-move:NAME)")
    p = terraform.add_parser("release", help="fail if a move's release forgets what the target's "
                                             "deployed files do not import")
    p.add_argument("base", help="the revision the change starts from")
    p.add_argument("head", help="the revision with the change")
    p.add_argument("--ownership", type=Path, required=True, help="the stack's ownership file")
    p.add_argument("--move", required=True, help="the move (label terraform-move:NAME)")
    p.add_argument("--target", type=Path, required=True,
                   help="the target stack's Terraform files at the commit it last deployed")
    p = commands.add_parser("site", help="check a public site's built pages")
    site = p.add_subparsers(dest="site_command", required=True)
    p = site.add_parser("check", help="every page names itself, has an Open Graph card with a "
                                      "large enough image, and robots.txt lets preview bots in")
    p.add_argument("dir", type=Path, help="the built site, such as _site")
    p.add_argument("--url", help="the site's https:// address, to find og:image files in DIR")
    return parser


# A copy of pubrules' paths.confined (pubrules 0.34.0): a path given on the
# command line lies in the working directory or a temporary directory.
def confined(path: Path | str, what: str) -> Path:
    bases = [Path.cwd(), Path(tempfile.gettempdir())]
    if os.environ.get("RUNNER_TEMP"):
        bases.append(Path(os.environ["RUNNER_TEMP"]))
    resolved = Path(path).resolve()
    if any(resolved.is_relative_to(base.resolve()) for base in bases):
        return resolved
    sys.exit(f"pubhost: {what} ({path}) must be in the working directory or a temporary directory")


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    root = Path.cwd()
    if args.command == "dns":
        from .dns import check  # noqa: PLC0415
        return check(root, args.zone, args.record)
    if args.command == "terraform" and args.terraform_command == "deletes":
        from .terraform_deletes import run as deletes  # noqa: PLC0415
        return deletes(args.base, args.head, args.labelled, args.label)
    if args.command == "terraform" and args.terraform_command in ("moves", "release"):
        from . import terraform_pr  # noqa: PLC0415
        ownership = confined(args.ownership, "the ownership file")
        if args.terraform_command == "moves":
            return terraform_pr.moves(args.base, args.head, ownership, args.repository, args.move)
        return terraform_pr.release(args.base, args.head, ownership, args.move,
                                    confined(args.target, "the target's files"))
    if args.command == "terraform":
        from . import terraform_moves as moves  # noqa: PLC0415
        plan = confined(args.plan, "the plan")
        if args.terraform_command == "imports":
            return moves.imports(plan)
        return moves.ownership(plan, confined(args.ownership, "the ownership file"), args.repository, args.move)
    from .site import run as site  # noqa: PLC0415
    return site(root, confined(args.dir, "the site directory"), args.url)


if __name__ == "__main__":
    sys.exit(main())
