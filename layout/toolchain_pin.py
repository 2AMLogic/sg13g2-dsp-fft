# SPDX-License-Identifier: Apache-2.0
"""Check the capabilities used by the SG13G2 runners."""

import json
import re
import subprocess
from pathlib import Path


def check_klt():
    pin = json.loads(Path(__file__).with_name("toolchain.json").read_text())
    help_text = subprocess.check_output(["klt", "--help"], text=True)
    for command in pin["klt_required_commands"]:
        if not re.search(rf"^    {re.escape(command)}\s", help_text, re.MULTILINE):
            raise SystemExit(f"klt lacks {command}; install {pin['klt_install']}")
    return pin["klt_last_verified_commit"]
