"""Steps for pubhost's command line: what --describe says, and the four files the workflow and the
actions run with nothing installed."""

from __future__ import annotations

import argparse
import importlib
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from pubtest.core import Result
from pytest_bdd import given, parsers, scenarios, then, when

from pubhost.cli import program

scenarios("command-line.feature")

SOURCE = Path(__file__).resolve().parents[2] / "src"


def described(commands):
    """Each command `--describe` names, those in a group included."""
    for one in commands:
        yield from described(one["commands"]) if one["commands"] else [one]


@then("the commands are:")
def the_commands(result, datatable):
    have = [[c["path"], c["writes"] or "no", ", ".join(c["for"])] for c in described(json.loads(result.stdout)["commands"])]
    assert sorted(have) == datatable[1:], have


@given(parsers.parse('the directory "{name}" is removed'))
def removed(pubtest_ctx, name):
    shutil.rmtree(pubtest_ctx.directory / name)


@when(parsers.parse('a Python with no packages runs "{file}" with "{words}"'), target_fixture="result")
def no_packages(pubtest_ctx, file, words):
    """As terraform.yml and the actions do. -S leaves out every installed package, this checkout
    too; check-site.sh gives Python the source by PYTHONPATH, which -E would ignore."""
    if file.startswith("-m "):
        argv, env = [sys.executable, "-S", "-P", *file.split()], {**os.environ, "PYTHONPATH": str(SOURCE)}
    else:
        argv, env = [sys.executable, "-S", "-E", str(SOURCE / "pubhost" / file)], None
    argv += shlex.split(words)
    done = subprocess.run(argv, cwd=pubtest_ctx.directory, env=env, capture_output=True, text=True, timeout=60, check=False)
    pubtest_ctx.acting()
    return pubtest_ctx.ran(Result(code=done.returncode, stdout=done.stdout, stderr=done.stderr, argv=argv))


def takes(parser):
    """A parser's operands and options; an option with whether it is required."""
    found = set()
    for action in parser._actions:
        if not isinstance(action, argparse._HelpAction):
            found.add((", ".join(action.option_strings) or action.dest, action.required))
    return found


@when(parsers.parse("I compare the command line of {module} with what pubhost describes"), target_fixture="compared")
def compare(monkeypatch, module):
    """The file's own parser, caught as its main() is about to read the command line."""
    class Caught(Exception):
        pass

    def caught(parser, _argv=None):
        raise Caught(parser)
    monkeypatch.setattr(argparse.ArgumentParser, "parse_args", caught)
    with pytest.raises(Caught) as stop:
        importlib.import_module(f"pubhost.{module}").main([])
    parser = stop.value.args[0]
    groups = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    return ({f"{parser.prog.removeprefix('pubhost ')} {name}": takes(p) for name, p in groups[0].choices.items()}
            if groups else {parser.prog.removeprefix("pubhost "): takes(parser)})


@then(parsers.parse('"{commands}" take the same operands and options in both'))
def same(compared, commands):
    common = {flag for option in program.describe()["options"] for flag in option["flags"]}
    theirs = {}
    for c in described(program.describe()["commands"]):
        theirs[c["path"]] = ({(o["name"], not o.get("optional", False)) for o in c["operands"]}
                             | {(", ".join(o["flags"]), o.get("required", False)) for o in c["options"]
                                if not common & set(o["flags"])})
    assert sorted(compared) == commands.split(", ")
    assert compared == {path: theirs[path] for path in compared}
