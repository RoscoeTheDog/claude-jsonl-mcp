# [TEMPLATE:FILE id=01KR6N6EWBA0M47P1Z6PSGXKSG]
"""Domain-specific installer customizations.

This is the ADOPTER FILE — the only file in the installer package that
domain projects should modify. Everything else (__init__.py, _core.py,
_steps.py, _service_tools.py, _log_viewer.py) is template infrastructure
and can be updated from upstream without merge conflicts.

On upstream template updates, copy all files in scripts/installer/ EXCEPT
this one. This file carries domain-specific logic that must not be
overwritten.

Common customization points:
- Custom post-install validation (verify domain config invariants)
- Domain-specific configuration defaults
- Adopter-defined helper functions used by the install pipeline
- Future: hooks into the interactive menu (v1.47.0+)

Import template infrastructure from the package's private modules:

    from installer._core import (
        APP_NAME, DEFAULT_PORT, PACKAGE_NAME,
        print_ok, print_warn, print_error, print_info,
        get_paths, _find_config_file, _read_port_from_config,
    )
"""
from __future__ import annotations

# [TEMPLATE:ANCHOR id=installer_domain]
# ADOPTER: add domain-specific installer functions below this marker.
# This file is adopter-owned — template updates will never overwrite it.
# Example:
#
# from installer._core import print_ok, print_warn, get_paths
#
# def verify_domain_config() -> bool:
#     """Adopter: verify domain-specific post-install invariants."""
#     paths = get_paths()
#     config_file = paths.config_dir / f"{APP_NAME}.config.json"
#     if not config_file.exists():
#         print_warn(f"Domain config not found at {config_file}")
#         return False
#     print_ok("Domain config verified")
#     return True
