"""Regenerate docs/demo.svg from a live ``examples/dbt --summary`` run."""

from __future__ import annotations

from sfdb_lint.docs import write_demo_svg


def main() -> None:
    path = write_demo_svg()
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
