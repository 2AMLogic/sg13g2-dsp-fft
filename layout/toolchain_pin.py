# SPDX-License-Identifier: Apache-2.0
"""Check the capabilities used by the SG13G2 runners."""

import json
import subprocess
from pathlib import Path


def check_klt():
    pin = json.loads(Path(__file__).with_name("toolchain.json").read_text())
    cmd = ["klt", "version", "--format", "json"]
    for command in pin["klt_required_commands"]:
        cmd.extend(["--require", command])
    expected = pin["klt_last_verified_commit"]
    try:
        version = json.loads(subprocess.check_output(cmd, text=True))
    except (OSError, subprocess.CalledProcessError, ValueError) as error:
        raise SystemExit(f"klt capability check failed; install {pin['klt_install']}") from error
    if version["git_commit"] != expected or version["dirty"]:
        raise SystemExit(f"wrong klt build; install {pin['klt_install']}")
    return expected
