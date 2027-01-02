"""Builds the script the sandbox runs, from this package's sandbox modules and shared helpers.

The sandbox may run an image without this version of Heym, so the source travels with the call, as
for ``load_url``. The modules are registered as a small package there, so their relative imports
work the same in the sandbox and in tests.
"""

from __future__ import annotations

import inspect
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.services import ssrf_guard
from app.services.playwright_code_generator import (
    STEALTH_INIT_SCRIPT,
    _apply_stealth_user_agent_override,
    _stealth_chromium_launch_kwargs,
    _stealth_user_agent,
)

# In import order: each may import the ones before it.
SANDBOX_MODULES = ("egress", "page_scripts", "page_find", "site_tools", "driver")
_PACKAGE = "heym_browser"

# Reads the script from the first line of stdin and leaves the rest of stdin to it.
BOOTSTRAP = (
    "import json,sys;"
    "exec(compile(json.loads(sys.stdin.readline()),'heym_browser','exec'),{'__name__':'__main__'})"
)


@lru_cache(maxsize=1)
def driver_script() -> str:
    """The whole sandbox script; it reads its configuration from the next line of stdin."""
    here = Path(__file__).parent
    modules = {name: (here / f"{name}.py").read_text(encoding="utf-8") for name in SANDBOX_MODULES}
    address_rules = "\n\n".join(
        [
            "import ipaddress",
            *(
                f"{name} = ipaddress.ip_network({str(getattr(ssrf_guard, name))!r})"
                for name in (
                    "_NAT64_WELL_KNOWN_PREFIX",
                    "_NAT64_LOCAL_USE_PREFIX",
                    "_IPV4_COMPATIBLE_PREFIX",
                )
            ),
            inspect.getsource(ssrf_guard._embedded_ipv4),
            inspect.getsource(ssrf_guard._is_public_address),
        ]
    )
    stealth = "\n\n".join(
        [
            f"STEALTH_INIT_SCRIPT = {STEALTH_INIT_SCRIPT!r}",
            *(
                inspect.getsource(helper)
                for helper in (
                    _stealth_user_agent,
                    _stealth_chromium_launch_kwargs,
                    _apply_stealth_user_agent_override,
                )
            ),
        ]
    )
    return f"""import asyncio
import json
import sys
import types

{address_rules}

{stealth}

package = types.ModuleType({_PACKAGE!r})
package.__path__ = []
sys.modules[{_PACKAGE!r}] = package
for name, source in json.loads({json.dumps(modules)!r}).items():
    module = types.ModuleType({_PACKAGE!r} + "." + name)
    module.__package__ = {_PACKAGE!r}
    sys.modules[module.__name__] = module
    exec(compile(source, name + ".py", "exec"), module.__dict__)

driver = sys.modules[{_PACKAGE!r} + ".driver"]
toolkit = driver.Toolkit(
    is_public=_is_public_address,
    launch_kwargs=_stealth_chromium_launch_kwargs,
    user_agent=_stealth_user_agent,
    apply_user_agent=_apply_stealth_user_agent_override,
    init_script=STEALTH_INIT_SCRIPT,
)
asyncio.run(driver.serve(toolkit, json.loads(sys.stdin.readline())))
"""


def opening_lines(config: dict[str, Any]) -> bytes:
    """What to write to stdin first: the script, then its configuration."""
    return f"{json.dumps(driver_script())}\n{json.dumps(config)}\n".encode()
