"""Who may change what in a Terraform plan, read from its JSON.

    pubhost terraform imports PLAN
    pubhost terraform ownership PLAN --ownership FILE --repository OWNER/REPO [--move NAME]

PLAN is `terraform show -json`'s output for a saved plan. Both read only that
file (and the ownership file), so they need no credentials and no state.

`imports`: a plan that imports anything does nothing else. Each import must
plan no change to what it imports, and every other resource must be
unchanged, so a stack that takes resources over from another (a move) adopts
exactly what is there, and a move never rides along with other work.

`ownership`: a stack's ownership file says which resource addresses belong to
whom, in order, the first match deciding:

    {"version": 1,
     "owners": [
       {"address": "example_alert.uptime[\\"auth\\"]",
        "owner": "Example/auth", "state": "moving", "move": "sla-auth"},
       {"address": "example_*", "owner": "Example/infra", "state": "owned"}]}

An address is matched whole; `*` stands for any run of characters, an
instance's key ["..."] included, and nothing else is special. A state is `owned` (by `owner`), `moving` (to `owner`, by the
named move) or `moved` (gone to `owner`, kept so that nobody adds it back).
An address no entry matches is the stack's own. The check fails a plan that:

- changes an address another repository owns;
- changes an address that is moving, unless --move names that move (the
  merged pull request's label terraform-move:NAME);
- changes an address that has moved;
- forgets an address (a `removed` block) that no move under --move releases.

A change is anything but a plain no-op: a create, update, delete, replace,
forget, import or move (an address's previous address is checked as well).

Only the standard library is used, so terraform.yml can run this file directly.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn

STATES = ("owned", "moving", "moved")
REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
MOVE = re.compile(r"[a-z0-9][a-z0-9-]*")


class Refused(SystemExit):
    """What ends a check before it has an answer. A file run on its own prints it and ends with 1;
    cli.py takes `said` and `kind` and ends with pubcli's exit code for that kind: "usage" (the
    command line), "missing" (an input that isn't there), "data" (an input that isn't what it
    should be), "config" (pubrules.json) or "unavailable" (a program or service it needs)."""

    def __init__(self, said: str, kind: str) -> None:
        super().__init__(f"pubhost: {said}")
        self.said = said
        self.kind = kind


def fail(message: str, kind: str = "data") -> NoReturn:
    raise Refused(message, kind)


def confined(path: Path | str, what: str) -> Path:
    """A path given on the command line, which must lie in the working
    directory or a temporary directory (the runner's included); anything else
    stops the check. A copy of pubrules' paths.confined (pubrules 0.34.0), so that
    this file runs alone."""
    bases = [Path.cwd(), Path(tempfile.gettempdir())]
    if os.environ.get("RUNNER_TEMP"):
        bases.append(Path(os.environ["RUNNER_TEMP"]))
    resolved = Path(path).resolve()
    if any(resolved.is_relative_to(base.resolve()) for base in bases):
        return resolved
    fail(f"{what} ({path}) must be in the working directory or a temporary directory", "usage")


def read_json(path: Path, what: str) -> dict:
    path = confined(path, what)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        fail(f"{what} {path}: {error.strerror}", "missing")
    except ValueError as error:
        fail(f"{what} {path}: {error}")
    if not isinstance(data, dict):
        fail(f"{what} {path}: not a JSON object")
    return data


@dataclass(frozen=True)
class Change:
    address: str
    previous: str | None
    actions: tuple[str, ...]
    importing: bool
    id: str | None

    @property
    def changes(self) -> bool:
        return self.importing or self.previous is not None or self.actions not in (("no-op",), ("read",))

    @property
    def addresses(self) -> list[str]:
        return [self.address] + ([self.previous] if self.previous else [])

    def describe(self) -> str:
        what = "import" if self.importing and self.actions == ("no-op",) else ", ".join(self.actions)
        if self.importing and self.actions != ("no-op",):
            what = f"import and {what}"
        if self.previous:
            what = f"{what}, moved from {self.previous}"
        return f"{self.address} ({what})"


def changes(plan: dict) -> list[Change]:
    found = []
    items = plan.get("resource_changes") or []
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        fail("the plan is not `terraform show -json`'s output: its resource_changes is no list of changes")
    for item in items:
        change = item.get("change") or {}
        before = change.get("before") if isinstance(change.get("before"), dict) else {}
        found.append(Change(
            address=item.get("address", ""),
            previous=item.get("previous_address"),
            actions=tuple(change.get("actions") or ()),
            importing=bool(change.get("importing")),
            id=before.get("id"),
        ))
    return found


def imports(plan_path: Path) -> int:
    found = changes(read_json(plan_path, "the plan"))
    taken = [c for c in found if c.importing]
    if not taken:
        print("This plan imports nothing.")
        return 0
    others = [c for c in found if c.changes and not (c.importing and c.actions == ("no-op",))]
    for change in taken:
        print(f"imports {change.address}")
    if not others:
        print(f"This plan imports {len(taken)} and changes nothing else.")
        return 0
    for change in others:
        print(f"also changes {change.describe()}", file=sys.stderr)
    print("pubhost: a plan that imports must change nothing else: each import must match what is "
          "there, and other work goes in a pull request of its own.", file=sys.stderr)
    return 1


@dataclass(frozen=True)
class Entry:
    pattern: re.Pattern[str]
    address: str
    owner: str
    state: str
    move: str | None


def entries(path: Path) -> list[Entry]:
    data = read_json(path, "the ownership file")
    if data.get("version") != 1:
        fail(f"the ownership file {path}: version must be 1")
    found = []
    for index, item in enumerate(data.get("owners") or []):
        where = f"the ownership file {path}, owners[{index}]"
        if not isinstance(item, dict):
            fail(f"{where}: not an object")
        address, owner, state, move = (item.get(k) for k in ("address", "owner", "state", "move"))
        if not isinstance(address, str) or not address:
            fail(f"{where}: address must be a resource address")
        if not isinstance(owner, str) or not REPOSITORY.fullmatch(owner):
            fail(f"{where}: owner must be OWNER/REPO")
        if state not in STATES:
            fail(f"{where}: state must be one of {', '.join(STATES)}")
        if state == "moving" and not (isinstance(move, str) and MOVE.fullmatch(move)):
            fail(f"{where}: a moving address names its move, in lower case and hyphens")
        pattern = re.compile(".*".join(re.escape(part) for part in address.split("*")))
        found.append(Entry(pattern, address, owner, state, move if state == "moving" else None))
    return found


def owner_of(address: str, owners: list[Entry]) -> Entry | None:
    return next((e for e in owners if e.pattern.fullmatch(address)), None)


def problems(change: Change, owners: list[Entry], repository: str, move: str | None) -> list[str]:
    found = []
    for address in change.addresses:
        entry = owner_of(address, owners)
        if entry is None or entry.state == "owned" and entry.owner == repository:
            continue
        if entry.state == "owned":
            found.append(f"{change.describe()}: {entry.owner} owns {entry.address}")
        elif entry.state == "moved":
            found.append(f"{change.describe()}: {entry.address} has moved to {entry.owner}")
        elif entry.move != move:
            found.append(f"{change.describe()}: {entry.address} is moving to {entry.owner} by the move "
                         f"{entry.move}, and only that move's pull requests may change it")
    if "forget" in change.actions:
        entry = owner_of(change.address, owners)
        if entry is None or entry.state != "moving" or entry.move != move:
            found.append(f"{change.describe()}: only a move releases an address, and no move under "
                         f"{move or 'this change'} lists it as moving")
    return list(dict.fromkeys(found))


def ownership(plan_path: Path, ownership_path: Path, repository: str, move: str | None) -> int:
    if not REPOSITORY.fullmatch(repository):
        fail(f"--repository {repository!r} is not OWNER/REPO", "usage")
    if move is not None and not MOVE.fullmatch(move):
        fail(f"--move {move!r} is not a move's name", "usage")
    owners = entries(ownership_path)
    found = [p for c in changes(read_json(plan_path, "the plan")) if c.changes
             for p in problems(c, owners, repository, move)]
    if not found:
        print(f"Every change in this plan is {repository}'s to make"
              + (f", under the move {move}." if move else "."))
        return 0
    for problem in found:
        print(problem, file=sys.stderr)
    print("pubhost: this plan changes what the ownership file gives to others: nothing is applied.",
          file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pubhost terraform", description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("imports", help="a plan that imports changes nothing else")
    p.add_argument("plan", type=Path)
    p = commands.add_parser("ownership", help="a plan changes only what its stack owns")
    p.add_argument("plan", type=Path)
    p.add_argument("--ownership", type=Path, required=True)
    p.add_argument("--repository", required=True)
    p.add_argument("--move")
    args = parser.parse_args(argv)
    if args.command == "imports":
        return imports(args.plan)
    return ownership(args.plan, args.ownership, args.repository, args.move)


if __name__ == "__main__":
    sys.exit(main())
