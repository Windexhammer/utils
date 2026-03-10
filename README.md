# utils

Small, menu-driven command line utilities for quick helper tasks.

## Goals

- A single entry point (`main.py`) that shows a prompt and runs commands.
- Commands live in modules; `main.py` only loads them and auto-discovers new ones.
- Keep each utility small and focused.

## Usage

Run the menu:

```bash
python main.py
```

Follow the prompts to choose a command.

## Adding a new command

1. Create a new module in [commands/](commands/).
2. Implement `build_parser()` and `run(args)` in that module.
3. Use `argparse` to define inputs so it works both in the menu and standalone.

Example:

```python
from argparse import ArgumentParser, Namespace


def build_parser() -> ArgumentParser:
    parser = ArgumentParser(prog="show-date", description="Print the current date")
    return parser


def run(args: Namespace) -> None:
    print("TODO: implement")


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    run(args)


if __name__ == "__main__":
    main()
```

## Notes

- Use numeric keys for quick selection.
- The menu prints `argparse` help before asking for arguments.
