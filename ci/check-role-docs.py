# Copyright (c) 2026, Sean McAvoy
# GNU General Public License v3.0+ (see LICENSES/GPL-3.0-or-later.txt or https://www.gnu.org/licenses/gpl-3.0.txt)
# SPDX-License-Identifier: GPL-3.0-or-later

"""Check that every variable of the role defaults is in the argument specification and in the role README, and no other one."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROLE = Path(__file__).resolve().parent.parent / "roles" / "microcloud"
# The defaults of these variables read the facts. Ansible checks the argument specification before the role gathers the
# facts, so they cannot be options there. The description of the specification names them.
FROM_FACTS = {"microcloud_name", "microcloud_address", "microcloud_admin_interface"}


def names(path: Path, pattern: str) -> set[str]:
    return set(re.findall(pattern, path.read_text(), flags=re.MULTILINE))


def main() -> int:
    defaults = names(ROLE / "defaults" / "main.yml", r"^(microcloud_[a-z0-9_]+):")
    # The options of the entry point "main" are the keys with six spaces of indent.
    specs = names(ROLE / "meta" / "argument_specs.yml", r"^ {6}(microcloud_[a-z0-9_]+):")
    readme = names(ROLE / "README.md", r"^\| `(microcloud_[a-z0-9_]+)` \|")
    bad = 0
    for label, found in (("meta/argument_specs.yml", specs | FROM_FACTS), ("README.md", readme)):
        for name in sorted(defaults - found):
            print(f"{name} is in defaults/main.yml and not in {label}")
            bad = 1
    spec_text = (ROLE / "meta" / "argument_specs.yml").read_text()
    for name in sorted(FROM_FACTS):
        if name in specs or f"V({name})" not in spec_text:
            print(f"{name} must be in the description of meta/argument_specs.yml and not in its options")
            bad = 1
    # A variable without a default is fine in the documents, when the role reads it.
    tasks = "".join(path.read_text() for path in sorted(ROLE.glob("t*/*")))
    for label, found in (("meta/argument_specs.yml", specs), ("README.md", readme)):
        for name in sorted(found - defaults):
            if name not in tasks:
                print(f"{name} is in {label}, and the role does not use it")
                bad = 1
    print(f"{len(defaults)} variables in defaults/main.yml, {len(specs)} in meta/argument_specs.yml, {len(readme)} in README.md")
    return bad


if __name__ == "__main__":
    sys.exit(main())
