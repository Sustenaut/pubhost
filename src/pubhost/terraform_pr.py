"""A pull request's Terraform files, checked against the stack's ownership file.

    pubhost terraform moves BASE HEAD --ownership FILE --repository OWNER/REPO [--move NAME]
    pubhost terraform release BASE HEAD --ownership FILE --move NAME --target DIR

Both read the files of two git revisions, never a plan, so they need no
credentials and no state and run on a pull request's code safely. They stop
the pull request before it merges; terraform.yml's checks of the real plan
(`pubhost terraform imports` and `ownership`) still decide after the merge,
and see what files cannot: a changed for_each or count.

`moves`: what the change touches, read from the files whose `.tf` text
changed, is held to the ownership file as `ownership` holds a plan:

- a `resource "T" "N"` block added, removed or changed counts as touching
  every instance of T.N (T.N and T.N["..."]);
- an `import` block's `to`, a `removed` block's `from` and a `moved` block's
  `from` and `to` count as touching those addresses;
- a `removed` block is a release, which only the move under --move may make
  for what it lists as moving;
- an address in such a block that cannot be read stops the check.

`release`: the move's own pull request that forgets what it moves. Each
`removed` block it adds must be for an address the move lists (a whole
resource, as Terraform's removed block names one, stands for each instance of
it the move lists, and must stand for one at least), every address the move
lists must be removed, and the target stack's files at the commit
its environment terraform last deployed (DIR, which the workflow fetches)
must import each of the move's `to` addresses with the entry's `id` (the
resource's id, as the source plan's JSON has it in `before.id`). So the
source forgets nothing the target has not taken over, and never a resource
the target imported something else in place of.

Only the standard library is used, so an action can run this file directly.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path, PurePosixPath

try:
    from . import terraform_deletes as tfd
    from . import terraform_moves as tfm
except ImportError:  # run as a file, beside them
    import terraform_deletes as tfd  # type: ignore[no-redef]
    import terraform_moves as tfm  # type: ignore[no-redef]

RESOURCE = re.compile(r'^[ \t]*resource[ \t]+"([^"]+)"[ \t]+"([^"]+)"[ \t]*\{', re.MULTILINE)
BLOCK = re.compile(r"^[ \t]*(import|removed|moved)[ \t]*\{", re.MULTILINE)
ATTRIBUTE = re.compile(r"^[ \t]*(to|from|id)[ \t]*=([^\n]*)", re.MULTILINE)
KEY = r'\[(?:"[^"\\]*"|[0-9]+)\]'
NAME = r"[A-Za-z_][A-Za-z0-9_-]*"
ADDRESS = re.compile(rf"(?:module\.{NAME}(?:{KEY})?\.)*{NAME}\.{NAME}(?:{KEY})?")


def body_end(text: str, start: int) -> int:
    """The index just past the brace that closes the block opened at `start`,
    skipping quoted strings (code() has already dropped comments)."""
    depth = 0
    index = start
    while index < len(text):
        char = text[index]
        if char == '"':
            index = tfd.string_end(text, index) + 1
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index + 1
        index += 1
    return len(text)


def resources(text: str) -> dict[str, str]:
    """Each resource block's address and its text."""
    text = tfd.code(text)
    found = {}
    for match in RESOURCE.finditer(text):
        end = body_end(text, match.end() - 1)
        found[f"{match.group(1)}.{match.group(2)}"] = text[match.start():end]
    return found


def blocks(text: str) -> list[tuple[str, dict[str, str], bool]]:
    """Each import, removed and moved block: its kind, its to/from/id values
    as written, and, for removed, whether it keeps the resource."""
    text = tfd.code(text)
    found = []
    for match in BLOCK.finditer(text):
        body = text[match.end():body_end(text, match.end() - 1)]
        values = {name: value.strip() for name, value in ATTRIBUTE.findall(body)}
        found.append((match.group(1), values, bool(tfd.KEEPS.search(body))))
    return found


def address(value: str, kind: str) -> str:
    """An address as a block writes it, which must be one: anything else, a
    for_each in an import block included, stops the check (fail closed)."""
    if not ADDRESS.fullmatch(value):
        tfm.fail(f"cannot read the {kind} block's address {value!r}: write it as a literal address")
    return value


def overlaps(prefix: str, entry: tfm.Entry) -> bool:
    """Whether an entry's pattern can name an instance of the resource `prefix`
    (T.N, T.N[...]): conservatively, when the literal start of either is a
    start of the other."""
    literal = entry.address.split("*", 1)[0]
    if "*" not in entry.address:
        return literal == prefix or literal.startswith(prefix + "[")
    return literal.startswith(prefix) or prefix.startswith(literal)


def problems(touched: list[tuple[str, str, bool]], owners: list[tfm.Entry],
             repository: str, move: str | None) -> list[str]:
    found = []
    for what, name, whole in touched:
        matches = [e for e in owners if overlaps(name, e)] if whole else \
            [e for e in [tfm.owner_of(name, owners)] if e]
        for entry in matches:
            if entry.state == "owned" and entry.owner == repository:
                continue
            if entry.state == "owned":
                found.append(f"{what}: {entry.owner} owns {entry.address}")
            elif entry.state == "moved":
                found.append(f"{what}: {entry.address} has moved to {entry.owner}")
            elif entry.move != move:
                found.append(f"{what}: {entry.address} is moving to {entry.owner} by the move "
                             f"{entry.move}, and only that move's pull requests may change it")
    return list(dict.fromkeys(found))


def changed_directories(base: str, head: str) -> list[str]:
    changed = tfd.git("diff", "--no-renames", "--name-only", base, head, "--", "*.tf").splitlines()
    return sorted({str(PurePosixPath(path).parent) for path in changed})


def touched(base: str, head: str) -> tuple[list[tuple[str, str, bool]], list[str]]:
    """What the change touches, as (description, address, whole resource), and
    the addresses its removed blocks forget."""
    base, head = tfd.commit(base), tfd.commit(head)
    wanted = set(changed_directories(base, head))
    before, after = tfd.directories(base, wanted), tfd.directories(head, wanted)
    found: list[tuple[str, str, bool]] = []
    forgets: list[str] = []
    for directory in sorted(wanted):
        old, new = resources(before.get(directory, "")), resources(after.get(directory, ""))
        for name in sorted(set(old) | set(new)):
            if old.get(name) != new.get(name):
                what = "adds" if name not in old else "removes" if name not in new else "changes"
                found.append((f"{directory}/: {what} resource {name}", name, True))
        old_blocks = blocks(before.get(directory, ""))
        for kind, values, keeps in blocks(after.get(directory, "")):
            if (kind, values, keeps) in old_blocks:
                continue
            for attribute in ("to", "from"):
                if attribute in values:
                    name = address(values[attribute], kind)
                    found.append((f"{directory}/: {kind} {attribute} {name}", name, False))
                    if kind == "removed" and keeps:
                        forgets.append(name)
    return found, forgets


def incomplete(item: dict) -> bool:
    """A moving entry the release could not check: its address a pattern, or no `to` or `id`."""
    return (not isinstance(item.get("to"), str) or not item["to"] or not isinstance(item.get("id"), str)
            or not item["id"] or "*" in item["address"])


def moves(base: str, head: str, ownership_path: Path, repository: str, move: str | None) -> int:
    if not tfm.REPOSITORY.fullmatch(repository):
        tfm.fail(f"--repository {repository!r} is not OWNER/REPO", "usage")
    if move is not None and not tfm.MOVE.fullmatch(move):
        tfm.fail(f"--move {move!r} is not a move's name", "usage")
    owners = tfm.entries(ownership_path)
    found, forgets = touched(base, head)
    issues = problems(found, owners, repository, move)
    # A move's start lists each address with what the release will check, so a move never
    # starts that no release could finish.
    data = tfm.read_json(ownership_path, "the ownership file")
    issues += [f"the ownership file lists {item['address']} as moving by {item.get('move')} without a "
               f"literal address, its `to` in the target stack and the resource's `id`"
               for item in data.get("owners") or []
               if isinstance(item, dict) and item.get("state") == "moving" and incomplete(item)]
    for name in forgets:
        if "[" in name:
            entry = tfm.owner_of(name, owners)
            released = entry is not None and entry.state == "moving" and entry.move == move
        else:
            # Terraform's removed block names a whole resource (no instance key), which forgets
            # every instance: each entry that can name one must be this move's, or a pattern of
            # the stack's own (whose instances terraform.yml's ownership gate holds at apply).
            # A literal instance the stack keeps would be forgotten, so it refuses here.
            covering = [e for e in owners if overlaps(name, e)
                        and not (e.state == "owned" and e.owner == repository and "*" in e.address)]
            released = bool(covering) and all(e.state == "moving" and e.move == move for e in covering)
        if not released:
            issues.append(f"removed from {name}: only a move releases an address, and no move under "
                          f"{move or 'this change'} lists it as moving")
    if not issues:
        print(f"This change touches only what is {repository}'s"
              + (f", or the move {move}'s." if move else "."))
        return 0
    for issue in issues:
        print(issue, file=sys.stderr)
    print("pubhost: this change touches what the ownership file gives to others.", file=sys.stderr)
    return 1


def release(base: str, head: str, ownership_path: Path, move: str, target: Path) -> int:
    if not tfm.MOVE.fullmatch(move):
        tfm.fail(f"--move {move!r} is not a move's name", "usage")
    data = tfm.read_json(ownership_path, "the ownership file")
    listed = [item for item in data.get("owners") or []
              if isinstance(item, dict) and item.get("state") == "moving" and item.get("move") == move]
    if not listed:
        tfm.fail(f"the ownership file lists nothing as moving by the move {move}")
    if any(incomplete(item) for item in listed):
        tfm.fail(f"each address the move {move} lists is literal and names its `to` in the target stack "
                 f"and the resource's `id`")
    sources = {item["address"] for item in listed}
    wanted = {(address(item["to"], "move's to"), item["id"]) for item in listed}
    _, written = touched(base, head)
    # A removed block names a whole resource, as Terraform requires, or one instance: a whole
    # resource forgets every instance of it the move lists, and must forget at least one.
    forgets, issues = [], []
    for name in written:
        covered = [s for s in sorted(sources) if s == name or s.startswith(name + "[")]
        if covered:
            forgets += covered
        else:
            forgets.append(name)
    target = tfm.confined(target, "the target's files")
    if not target.is_dir():
        tfm.fail(f"the target's files ({target}) are not a directory", "missing")
    imported = set()
    for path in sorted(target.rglob("*.tf")):
        for kind, values, _ in blocks(path.read_text(encoding="utf-8")):
            if kind == "import" and "to" in values:
                imported.add((address(values["to"], kind), values.get("id", "").strip('"')))
    issues += [f"removes {name}, which the move {move} does not list" for name in sorted(set(forgets) - sources)]
    issues += [f"does not remove {name}, which the move {move} lists" for name in sorted(sources - set(forgets))]
    issues += [f"the target's deployed files do not import {name} as {id_}" for name, id_ in sorted(wanted - imported)]
    if not issues:
        print(f"The move {move} releases {len(sources)}, and the target's deployed commit imports each.")
        return 0
    for issue in issues:
        print(issue, file=sys.stderr)
    print("pubhost: this release does not match what the target has taken over: nothing may be forgotten yet.",
          file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pubhost terraform", description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("moves", "release"):
        p = commands.add_parser(name)
        p.add_argument("base")
        p.add_argument("head")
        p.add_argument("--ownership", type=Path, required=True)
        p.add_argument("--move", required=name == "release")
        if name == "moves":
            p.add_argument("--repository", required=True)
        else:
            p.add_argument("--target", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "moves":
        return moves(args.base, args.head, args.ownership, args.repository, args.move)
    return release(args.base, args.head, args.ownership, args.move, args.target)


if __name__ == "__main__":
    sys.exit(main())
