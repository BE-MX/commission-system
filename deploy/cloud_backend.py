"""Beijing code update. Shared schema is checked, never migrated on a second host."""

import json
from pathlib import Path
import re
import shlex
import subprocess
import sys

from static_sync import SSH_OPTIONS, remote_python

TARGET = "ubuntu@154.8.205.162"
REPOSITORY = "ssh://ubuntu@154.8.205.162/home/ubuntu/repo.git"


def invoke(request):
    result = remote_python(TARGET, Path(__file__).parent / "remote_backend.py", request,
                           timeout=60 if request['action'] == 'active-source' else 1200)
    # Remote output is operational status only; never dump environment or credentials.
    if result.returncode:
        raise RuntimeError(result.stderr[-4000:] + result.stdout[-2000:])
    return json.loads(result.stdout.splitlines()[-1])


def prepare(repo, revision, allow_pending=False, recover_149=False, recover_151=False, recover_168=False, *,
            expected_previous=None, resume=False):
    import os
    env = dict(os.environ, GIT_SSH_COMMAND=shlex.join(["ssh", *SSH_OPTIONS]))
    subprocess.run(["git", "push", REPOSITORY, revision + ":refs/heads/deploy/" + revision],
                   cwd=repo, env=env, check=True, timeout=300)
    request = {"action": "prepare", "revision": revision, "allow_pending": allow_pending}
    if expected_previous is not None:
        request['expected_previous'] = expected_previous
    if resume:
        request['resume'] = True
    if recover_149:
        request["recover_149"] = True
    if recover_151:
        request["recover_151"] = True
    if recover_168:
        request["recover_168"] = True
    result = invoke(request)
    print("  Beijing backend: " + json.dumps(result), flush=True)
    return result


def activate(revision):
    return invoke({"action": "activate", "revision": revision})


def active_source(*, resume_revision=None):
    request = {'action': 'active-source'}
    if resume_revision:
        request['resume_revision'] = resume_revision
    try:
        result = invoke(request)
    except IndexError as error:
        raise RuntimeError('Beijing did not return an active source receipt') from error
    if (not isinstance(result, dict) or result.get('status') != 'verified'
            or not isinstance(result.get('revision'), str) or not re.fullmatch(r'[0-9a-f]{40}', result['revision'])):
        raise RuntimeError('Beijing active source response is invalid')
    return result.get('revision')
