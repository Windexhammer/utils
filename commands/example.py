from __future__ import annotations

from argparse import ArgumentParser, Namespace


def build_parser() -> ArgumentParser:
    parser = ArgumentParser(prog="echo", description="Repeat text a number of times")
    parser.add_argument("text", help="Text to echo")
    parser.add_argument(
        "-n",
        "--times",
        type=int,
        default=1,
        help="How many times to repeat",
    )
    return parser


def run(args: Namespace) -> None:
    for _ in range(args.times):
        print(args.text)


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    run(args)


if __name__ == "__main__":
    main()
