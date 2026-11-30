"""Steps for terraform.yml's tf_vars: its input, and its step's script run as the runner
runs it, with bash, writing to a GITHUB_ENV file in the scratch directory."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import yaml
from pubtest.core import Result
from pytest_bdd import parsers, scenarios, then, when

scenarios("terraform_workflow.feature")

WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "terraform.yml"
STEP = "Give Terraform the repository variables tf_vars names"


def workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def step(name: str = STEP) -> dict:
    (found,) = [s for s in workflow()["jobs"]["terraform"]["steps"] if s.get("name") == name]
    return found


def calls(data: dict) -> dict:
    # PyYAML reads the key `on` as True.
    return (data.get("on") or data.get(True))["workflow_call"]


@when(parsers.parse('the workflow\'s input "{name}" is read'))
def input_read(pubtest_ctx, name):
    pubtest_ctx.attempt(lambda: calls(workflow())["inputs"][name])


@when("the tf_vars step's condition is read")
def condition_read(pubtest_ctx):
    pubtest_ctx.attempt(lambda: step()["if"])


@when(parsers.parse('the tf_vars step runs with tf_vars "{names}" and the variables:'))
def step_runs(pubtest_ctx, names, docstring):
    env_file = Path(pubtest_ctx.directory) / "github_env"
    env_file.write_text("")
    pubtest_ctx.env_file = env_file
    env = {**os.environ, "NAMES": names, "VARS": json.dumps(json.loads(docstring)), "GITHUB_ENV": str(env_file)}
    done = subprocess.run(["bash", "-e", "-c", step()["run"]], env=env, capture_output=True, text=True,
                          cwd=pubtest_ctx.directory, check=False)
    pubtest_ctx.ran(Result(value=None, code=done.returncode, stdout=done.stdout, stderr=done.stderr,
                           argv=["bash", STEP]))


def environment(pubtest_ctx) -> dict[str, str]:
    """GITHUB_ENV as the runner reads it: NAME=value lines, and NAME<<DELIMITER blocks."""
    lines, out = pubtest_ctx.env_file.read_text().split("\n"), {}
    i = 0
    while i < len(lines):
        line = lines[i]
        if "<<" in line:
            name, delimiter = line.split("<<", 1)
            end = lines.index(delimiter, i + 1)
            out[name] = "\n".join(lines[i + 1:end])
            i = end + 1
        elif "=" in line:
            name, value = line.split("=", 1)
            out[name] = value
            i += 1
        else:
            i += 1
    return out


@then(parsers.parse('Terraform gets "{name}" as:'))
def gets_block(pubtest_ctx, name, docstring):
    assert environment(pubtest_ctx).get(name) == docstring, environment(pubtest_ctx)


@then(parsers.parse('Terraform gets "{name}" as "{value}"'))
def gets(pubtest_ctx, name, value):
    assert environment(pubtest_ctx).get(name) == value, environment(pubtest_ctx)


@then(parsers.parse('Terraform gets no "{name}"'))
def gets_no(pubtest_ctx, name):
    assert name not in environment(pubtest_ctx), environment(pubtest_ctx)


MASK = "Mask each value of PUBSEC_VALUES"


@when("the mask step runs with the values:")
def mask_runs(pubtest_ctx, docstring):
    env = {**os.environ, "PUBSEC_VALUES": docstring}
    done = subprocess.run(["bash", "-e", "-c", step(MASK)["run"]], env=env, capture_output=True, text=True,
                          cwd=pubtest_ctx.directory, check=False)
    pubtest_ctx.ran(Result(value=None, code=done.returncode, stdout=done.stdout, stderr=done.stderr,
                           argv=["bash", MASK]))


@then("it prints exactly:")
def prints_exactly(result, docstring):
    assert (result.stdout + result.stderr).strip() == docstring


def read_inputs(pubtest_ctx, token: bool, values: bool) -> tuple[int, str, str]:
    root = Path(pubtest_ctx.directory)
    (root / "infra").mkdir(exist_ok=True)
    (root / "pubsec").write_text("#!/bin/sh\n")
    (root / "pubsec").chmod(0o755)
    out = root / "github_env"
    out.write_text("")
    env = {**os.environ, "DIR": "infra", "SECRETS": "true", "HAS_TOKEN": str(token).lower(),
           "HAS_VALUES": str(values).lower(), "TF": str(root / "tf"), "GITHUB_ENV": str(out)}
    done = subprocess.run(["bash", "-e", "-c", step("Read the inputs")["run"]], env=env, capture_output=True, text=True,
                          cwd=root, check=False)
    return done.returncode, done.stdout, out.read_text()


@when("the inputs are read with a token, with values, with both and with neither", target_fixture="read")
def inputs_read(pubtest_ctx):
    return {(t, v): read_inputs(pubtest_ctx, t, v) for t in (True, False) for v in (True, False)}


@when("the workflow's steps are read", target_fixture="steps")
def steps_read():
    return workflow()["jobs"]["terraform"]["steps"]


@then(parsers.re(r'with (?P<has>a token and values|only values|only a token) the source is "(?P<source>\w+)"'))
def source_is(read, has, source):
    code, said, written = read["token" in has, "values" in has]
    assert code == 0, said
    assert f"SOURCE={source}\n" in written
    assert "TF=" in written


@then("with neither the run fails, naming both secrets")
def neither(read):
    code, said, _ = read[False, False]
    assert code == 1
    assert "PUBSEC_VALUES or BWS_ACCESS_TOKEN" in said


@then("every step that runs Terraform takes both secrets, and the token only without PUBSEC_VALUES")
def both_secrets(steps):
    runs = [s for s in steps if '"$TF" ' in str(s.get("run")) and s["name"] != "Read the inputs"]
    assert len(runs) == 4, [s["name"] for s in runs]
    for s in runs:
        assert s["env"]["BWS_ACCESS_TOKEN"] == "${{ inputs.secrets && !secrets.PUBSEC_VALUES && secrets.BWS_ACCESS_TOKEN || '' }}"
        assert s["env"]["PUBSEC_VALUES"] == "${{ inputs.secrets && secrets.PUBSEC_VALUES || '' }}"


@then(parsers.parse('bws is installed only when the source is "{source}"'))
def bws_installed(steps, source):
    (install,) = [s for s in steps if s.get("name") == "Install bws"]
    assert install["if"] == f"inputs.secrets && env.SOURCE == '{source}'"
