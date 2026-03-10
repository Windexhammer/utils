from __future__ import annotations

import os
import re
import shutil
from argparse import ArgumentParser, Namespace
from datetime import datetime
from pathlib import Path
from typing import Iterable

from dotenv import load_dotenv
from PIL import ExifTags, Image

load_dotenv()

DEFAULT_SOURCE = Path(source) if (source := os.environ.get("PHOTO_BACKUP_SOURCE")) else None
DEFAULT_DESTINATION = Path(dest) if (dest := os.environ.get("PHOTO_BACKUP_DESTINATION")) else None
RAW_EXTENSIONS = {
    ".arw",
    ".cr2",
    ".cr3",
    ".dng",
    ".nef",
    ".orf",
    ".raf",
    ".rw2",
    ".srw",
}
PHOTO_EXTENSIONS = {
    ".heic",
    ".jpeg",
    ".jpg",
    ".png",
    ".tif",
    ".tiff",
}
EXIF_DATE_PATTERN = re.compile(r"^(\d{4}):(\d{2}):(\d{2})")


def build_parser() -> ArgumentParser:
    parser = ArgumentParser(
        prog="photo-backup",
        description="Copy photos from an SD card to a backup location",
    )
    parser.add_argument(
        "source",
        nargs="?",
        default=DEFAULT_SOURCE,
        type=Path,
        help="Path to the mounted SD card (or set PHOTO_BACKUP_SOURCE)",
    )
    parser.add_argument(
        "destination",
        nargs="?",
        default=DEFAULT_DESTINATION,
        type=Path,
        help="Path to the backup directory (or set PHOTO_BACKUP_DESTINATION)",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Perform the copy instead of a dry run",
    )
    return parser


def run(args: Namespace) -> None:
    source = args.source
    destination_root = args.destination
    execute = args.execute

    if source is None:
        raise SystemExit(
            "Source path not set. Provide an argument or set PHOTO_BACKUP_SOURCE."
        )
    if destination_root is None:
        raise SystemExit(
            "Destination path not set. Provide an argument or set PHOTO_BACKUP_DESTINATION."
        )

    if not source.exists():
        raise SystemExit(f"Source path not found: {source}")
    if not source.is_dir():
        raise SystemExit(f"Source is not a directory: {source}")

    planned: list[tuple[Path, Path]] = []
    skipped_existing: list[Path] = []
    skipped_unsupported: list[Path] = []
    skipped_conflicts: list[Path] = []
    planned_destinations: set[Path] = set()

    for file_path in _iter_files(source):
        if not _is_supported_photo(file_path):
            skipped_unsupported.append(file_path)
            continue

        year = _determine_year(file_path)
        dest_dir = destination_root / _year_directory_name(file_path, year)
        dest_path = dest_dir / file_path.name

        if dest_path.exists():
            skipped_existing.append(dest_path)
            continue
        if dest_path in planned_destinations:
            skipped_conflicts.append(dest_path)
            continue

        planned_destinations.add(dest_path)
        planned.append((file_path, dest_path))

    if execute:
        for src, dest in planned:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)

    _print_summary(
        planned=planned,
        skipped_existing=skipped_existing,
        skipped_unsupported=skipped_unsupported,
        skipped_conflicts=skipped_conflicts,
        execute=execute,
    )


def _iter_files(root: Path) -> Iterable[Path]:
    for path in root.rglob("*"):
        if path.is_file():
            yield path


def _is_supported_photo(path: Path) -> bool:
    extension = path.suffix.lower()
    return extension in RAW_EXTENSIONS or extension in PHOTO_EXTENSIONS


def _is_raw(path: Path) -> bool:
    return path.suffix.lower() in RAW_EXTENSIONS


def _year_directory_name(path: Path, year: int) -> str:
    if _is_raw(path):
        return f"R{year}"
    return str(year)


def _determine_year(path: Path) -> int:
    exif_year = _read_exif_year(path)
    if exif_year is not None:
        return exif_year
    return datetime.fromtimestamp(path.stat().st_mtime).year


def _read_exif_year(path: Path) -> int | None:
    try:
        with Image.open(path) as image:
            exif = image.getexif()
            if not exif:
                return None

            named = {ExifTags.TAGS.get(tag, tag): value for tag, value in exif.items()}
            for key in ("DateTimeOriginal", "DateTimeDigitized", "DateTime"):
                value = named.get(key)
                if not value:
                    continue
                match = EXIF_DATE_PATTERN.match(str(value))
                if match:
                    return int(match.group(1))
    except Exception:
        return None

    return None


def _print_summary(
    *,
    planned: list[tuple[Path, Path]],
    skipped_existing: list[Path],
    skipped_unsupported: list[Path],
    skipped_conflicts: list[Path],
    execute: bool,
) -> None:
    total_bytes = sum(src.stat().st_size for src, _ in planned)
    mode = "Executed" if execute else "Dry run"
    print(f"{mode}: {len(planned)} files, {_format_bytes(total_bytes)}")
    print(f"Skipped existing: {len(skipped_existing)}")
    print(f"Skipped unsupported: {len(skipped_unsupported)}")
    print(f"Skipped conflicts: {len(skipped_conflicts)}")

    preview_limit = 10
    if planned:
        print("Planned copies:")
        for src, dest in planned[:preview_limit]:
            print(f"- {src} -> {dest}")
        if len(planned) > preview_limit:
            print(f"... and {len(planned) - preview_limit} more")


def _format_bytes(size: int) -> str:
    units = ["B", "KB", "MB", "GB", "TB"]
    value = float(size)
    for unit in units:
        if value < 1024 or unit == units[-1]:
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"

def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    run(args)


## TODO: add progress bar for the copy operation
## TODO: add rclone at the end to sync the backup to the cloud
####     - only sync folders that were modified in this run


if __name__ == "__main__":
    main()

