from __future__ import annotations

import shlex
from argparse import ArgumentParser, Namespace
from importlib import import_module
from pkgutil import iter_modules
from typing import Dict, Protocol, runtime_checkable, TypedDict

import commands as commands_pkg


@runtime_checkable
class CommandModule(Protocol):
    __name__: str
    def build_parser(self) -> ArgumentParser: ...

    def run(self, args: Namespace) -> None: ...

class CommandEntry(TypedDict):
    module: CommandModule
    name: str
    description: str


def _discover_command_modules() -> list[CommandModule]:
    errors: list[str] = []
    modules: list[CommandModule] = []

    for module_info in iter_modules(commands_pkg.__path__, f"{commands_pkg.__name__}."):
        module = import_module(module_info.name)

        build_parser = getattr(module, "build_parser", None)
        run = getattr(module, "run", None)

        if not callable(build_parser):
            errors.append(f"{module_info.name}: missing build_parser()")
            continue
        if not callable(run):
            errors.append(f"{module_info.name}: missing run()")
            continue

        modules.append(module)

    if errors:
        error_text = "\n".join(f"- {error}" for error in errors)
        raise RuntimeError(f"Command discovery failed:\n{error_text}")

    return sorted(modules, key=lambda item: item.__name__)


def _build_commands() -> Dict[str, CommandEntry]:
    entries: Dict[str, Dict[str, object]] = {}

    for index, module in enumerate(_discover_command_modules(), start=1):
        parser = module.build_parser()
        name = parser.prog or module.__name__.split(".")[-1]
        description = parser.description or ""
        entries[str(index)] = {
            "module": module,
            "name": name,
            "description": description,
        }

    return entries


def _print_menu(commands: Dict[str, CommandEntry]) -> None:
    print("\nutils menu")
    print("-" * 40)
    for key in sorted(commands):
        entry = commands[key]
        print(f"{key}) {entry['name']} - {entry['description']}")
    print("q) Quit")


def _prompt_choice() -> str:
    return input("\nChoose a command: ").strip()


def _print_help(parser: ArgumentParser) -> None:
    print(parser.format_help())


def _prompt_arg_line() -> list[str]:
    raw = input("Enter arguments (leave blank for defaults): ").strip()
    if not raw:
        return []
    return shlex.split(raw)


def _collect_args(parser: ArgumentParser) -> Namespace:
    while True:
        try:
            return parser.parse_args(_prompt_arg_line())
        except SystemExit:
            print("Invalid arguments. Try again.\n")


def main() -> None:
    commands = _build_commands()

    while True:
        _print_menu(commands)
        choice = _prompt_choice()

        if choice.lower() in {"q", "quit", "exit"}:
            print("Goodbye.")
            return

        entry = commands.get(choice)
        if not entry:
            print("Unknown command. Try again.")
            continue

        print(f"\nRunning: {entry['name']}\n")
        module = entry["module"]
        parser = module.build_parser()
        _print_help(parser)
        args = _collect_args(parser)
        module.run(args)


if __name__ == "__main__":
    main()
