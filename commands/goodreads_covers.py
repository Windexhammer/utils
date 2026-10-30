from __future__ import annotations

import os
import re
import urllib.request
from urllib.error import HTTPError
import xml.etree.ElementTree as ET
from argparse import ArgumentParser, ArgumentTypeError, Namespace
from dataclasses import dataclass
from datetime import date, datetime
from email.utils import parsedate_to_datetime
from io import BytesIO
from pathlib import Path

from dotenv import load_dotenv
from PIL import Image

load_dotenv()

DEFAULT_PROFILE = os.environ.get("GOODREADS_PROFILE")
DEFAULT_RSS_KEY = os.environ.get("GOODREADS_RSS_KEY")
DEFAULT_OUTPUT = Path("book_covers.pdf")
DEFAULT_SHELF = "read"
DEFAULT_MAX_WIDTH_MM = 35.0
DEFAULT_MAX_HEIGHT_MM = 50.0
DEFAULT_MARGIN_MM = 10.0
DEFAULT_GAP_MM = 3.0
DEFAULT_DPI = 300
A4_WIDTH_MM = 210.0
A4_HEIGHT_MM = 297.0
MM_PER_INCH = 25.4
LOW_DPI_WARNING = 150
RSS_URL = "https://www.goodreads.com/review/list_rss/{user_id}?shelf={shelf}&page={page}"
MAX_RSS_PAGES = 50
USER_AGENT = "Mozilla/5.0 (compatible; utils-goodreads-covers/1.0)"
REQUEST_TIMEOUT_SECONDS = 30
RSS_KEY_PATTERN = re.compile(r"[?&]key=([\w-]+)")
USER_ID_PATTERN = re.compile(r"(?:/user/show/|/review/list(?:_rss)?/)?(\d+)")
# Goodreads cover URLs carry a size token such as "._SY475_" or "._SX98_";
# stripping it returns the original, full resolution upload.
IMAGE_SIZE_TOKEN_PATTERN = re.compile(r"\._S[XY]\d+_(?=\.\w+$)")
NO_COVER_MARKER = "nophoto"


@dataclass
class Book:
    title: str
    author: str
    read_at: date | None
    added_at: date | None
    image_url: str


def build_parser() -> ArgumentParser:
    parser = ArgumentParser(
        prog="goodreads-covers",
        description="Build a printable A4 PDF of book covers read on Goodreads in a date range",
    )
    parser.add_argument(
        "profile",
        nargs="?",
        default=DEFAULT_PROFILE,
        help="Goodreads profile URL, shelf RSS URL or numeric user ID (or set GOODREADS_PROFILE)",
    )
    parser.add_argument(
        "--key",
        default=DEFAULT_RSS_KEY,
        help="RSS key for private shelves, from the RSS link on the My Books page "
        "(or set GOODREADS_RSS_KEY; read from the URL if an RSS URL is given)",
    )
    parser.add_argument("--start", type=_parse_date, help="First read date to include (YYYY-MM-DD)")
    parser.add_argument("--end", type=_parse_date, help="Last read date to include (YYYY-MM-DD)")
    parser.add_argument(
        "--max-width",
        type=float,
        default=DEFAULT_MAX_WIDTH_MM,
        help=f"Maximum printed cover width in mm (default {DEFAULT_MAX_WIDTH_MM:g})",
    )
    parser.add_argument(
        "--max-height",
        type=float,
        default=DEFAULT_MAX_HEIGHT_MM,
        help=f"Maximum printed cover height in mm (default {DEFAULT_MAX_HEIGHT_MM:g})",
    )
    parser.add_argument(
        "--margin",
        type=float,
        default=DEFAULT_MARGIN_MM,
        help=f"Page margin in mm (default {DEFAULT_MARGIN_MM:g})",
    )
    parser.add_argument(
        "--gap",
        type=float,
        default=DEFAULT_GAP_MM,
        help=f"Space between covers in mm (default {DEFAULT_GAP_MM:g})",
    )
    parser.add_argument(
        "--dpi",
        type=int,
        default=DEFAULT_DPI,
        help=f"Print resolution of the PDF (default {DEFAULT_DPI})",
    )
    parser.add_argument(
        "--shelf",
        default=DEFAULT_SHELF,
        help=f"Goodreads shelf to read from (default {DEFAULT_SHELF})",
    )
    parser.add_argument(
        "--use-date-added",
        action="store_true",
        help="Fall back to the date added when a book has no read date",
    )
    parser.add_argument(
        "--images-dir",
        type=Path,
        help="Also save the downloaded cover images to this directory",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"Output PDF path (default {DEFAULT_OUTPUT})",
    )
    return parser


def run(args: Namespace) -> None:
    if not args.profile:
        raise SystemExit("Goodreads profile not set. Provide an argument or set GOODREADS_PROFILE.")
    if args.start and args.end and args.start > args.end:
        raise SystemExit("--start must be on or before --end.")

    user_id = _parse_user_id(args.profile)
    key = (match.group(1) if (match := RSS_KEY_PATTERN.search(args.profile)) else None) or args.key
    box_px = (_mm_to_px(args.max_width, args.dpi), _mm_to_px(args.max_height, args.dpi))
    page_px = (_mm_to_px(A4_WIDTH_MM, args.dpi), _mm_to_px(A4_HEIGHT_MM, args.dpi))
    margin_px = _mm_to_px(args.margin, args.dpi)
    gap_px = _mm_to_px(args.gap, args.dpi)

    if box_px[0] > page_px[0] - 2 * margin_px or box_px[1] > page_px[1] - 2 * margin_px:
        raise SystemExit("Cover size plus margins does not fit on an A4 page.")

    print(f"Fetching shelf '{args.shelf}' for Goodreads user {user_id}...")
    books = _fetch_books(user_id, args.shelf, key)
    selected = _filter_books(books, args.start, args.end, args.use_date_added)
    print(f"Found {len(books)} books on the shelf, {len(selected)} in the date range.")
    if not selected:
        return

    covers: list[Image.Image] = []
    skipped: list[Book] = []
    for index, book in enumerate(selected, start=1):
        print(f"[{index}/{len(selected)}] {book.title} - {book.author}")
        if NO_COVER_MARKER in book.image_url:
            skipped.append(book)
            continue
        try:
            image = _download_cover(book.image_url)
        except Exception as error:
            print(f"  Could not download cover: {error}")
            skipped.append(book)
            continue

        if args.images_dir:
            _save_cover(image, args.images_dir, index, book)

        scale = min(box_px[0] / image.width, box_px[1] / image.height)
        effective_dpi = args.dpi / scale
        if effective_dpi < LOW_DPI_WARNING:
            print(f"  Warning: cover is low resolution (~{effective_dpi:.0f} dpi when printed)")
        covers.append(_fit(image, box_px))

    if not covers:
        raise SystemExit("No covers could be downloaded.")

    pages = _layout_pages(covers, page_px, margin_px, gap_px)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    pages[0].save(args.output, "PDF", resolution=args.dpi, save_all=True, append_images=pages[1:])

    print(f"Saved {len(covers)} covers on {len(pages)} A4 page(s) to {args.output}")
    print("Print at 100% / 'Actual size' so the covers keep their physical dimensions.")
    if skipped:
        print(f"Skipped {len(skipped)} book(s) without a usable cover:")
        for book in skipped:
            print(f"- {book.title} - {book.author}")


def _parse_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise ArgumentTypeError(f"invalid date '{value}', expected YYYY-MM-DD") from error


def _parse_user_id(profile: str) -> str:
    match = USER_ID_PATTERN.search(profile)
    if not match:
        raise SystemExit(f"Could not find a Goodreads user ID in: {profile}")
    return match.group(1)


def _mm_to_px(mm: float, dpi: int) -> int:
    return round(mm / MM_PER_INCH * dpi)


def _http_get(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
        return response.read()


def _fetch_books(user_id: str, shelf: str, key: str | None) -> list[Book]:
    books: list[Book] = []
    seen_ids: set[str] = set()

    for page in range(1, MAX_RSS_PAGES + 1):
        url = RSS_URL.format(user_id=user_id, shelf=shelf, page=page)
        if key:
            url += f"&key={key}"
        try:
            root = ET.fromstring(_http_get(url))
        except HTTPError as error:
            if error.code == 404:
                raise SystemExit(
                    "Goodreads returned 404 for the shelf feed. If the shelves are private, "
                    "pass the RSS link from the bottom of the My Books page (it includes a key)."
                ) from error
            raise
        except ET.ParseError as error:
            raise SystemExit(
                "Goodreads did not return a valid feed. Check the profile is public "
                f"and the shelf name is correct. ({error})"
            ) from error

        # Stop at the first page with nothing new (empty, or a repeat).
        found_new = False
        for item in root.iter("item"):
            item_id = (item.findtext("guid") or item.findtext("link") or "").strip()
            if item_id in seen_ids:
                continue
            seen_ids.add(item_id)
            books.append(_parse_item(item))
            found_new = True
        if not found_new:
            break

    return books


def _parse_item(item: ET.Element) -> Book:
    def text(tag: str) -> str:
        return (item.findtext(tag) or "").strip()

    image_url = text("book_large_image_url") or text("book_medium_image_url") or text("book_image_url")
    return Book(
        title=text("title"),
        author=text("author_name"),
        read_at=_parse_rss_date(text("user_read_at")),
        added_at=_parse_rss_date(text("user_date_added")),
        image_url=image_url,
    )


def _parse_rss_date(value: str) -> date | None:
    if not value:
        return None
    try:
        return parsedate_to_datetime(value).date()
    except (TypeError, ValueError):
        return None


def _filter_books(
    books: list[Book],
    start: date | None,
    end: date | None,
    use_date_added: bool,
) -> list[Book]:
    selected: list[tuple[date, Book]] = []
    for book in books:
        when = book.read_at or (book.added_at if use_date_added else None)
        if when is None:
            continue
        if start and when < start:
            continue
        if end and when > end:
            continue
        selected.append((when, book))

    selected.sort(key=lambda pair: pair[0])
    return [book for _, book in selected]


def _download_cover(url: str) -> Image.Image:
    full_size_url = IMAGE_SIZE_TOKEN_PATTERN.sub("", url)
    try:
        data = _http_get(full_size_url)
    except Exception:
        if full_size_url == url:
            raise
        data = _http_get(url)

    image = Image.open(BytesIO(data))
    image.load()
    return image.convert("RGB")


def _save_cover(image: Image.Image, directory: Path, index: int, book: Book) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    safe_title = re.sub(r"[^\w\- ]+", "", book.title).strip()[:60] or "cover"
    image.save(directory / f"{index:03d} {safe_title}.jpg", quality=95)


def _fit(image: Image.Image, box: tuple[int, int]) -> Image.Image:
    scale = min(box[0] / image.width, box[1] / image.height)
    size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
    return image.resize(size, Image.Resampling.LANCZOS)


def _layout_pages(
    covers: list[Image.Image],
    page_size: tuple[int, int],
    margin: int,
    gap: int,
) -> list[Image.Image]:
    usable_width = page_size[0] - 2 * margin
    usable_height = page_size[1] - 2 * margin

    # Group covers into rows that fit the usable width, then rows into pages.
    rows: list[list[Image.Image]] = []
    row: list[Image.Image] = []
    row_width = 0
    for cover in covers:
        needed = cover.width if not row else row_width + gap + cover.width
        if row and needed > usable_width:
            rows.append(row)
            row, needed = [], cover.width
        row.append(cover)
        row_width = needed
    if row:
        rows.append(row)

    pages: list[Image.Image] = []
    page: Image.Image | None = None
    y = 0
    for row in rows:
        row_height = max(cover.height for cover in row)
        if page is None or y + row_height > margin + usable_height:
            page = Image.new("RGB", page_size, "white")
            pages.append(page)
            y = margin

        total_width = sum(cover.width for cover in row) + gap * (len(row) - 1)
        x = margin + (usable_width - total_width) // 2
        for cover in row:
            page.paste(cover, (x, y + (row_height - cover.height) // 2))
            x += cover.width + gap
        y += row_height + gap

    return pages


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    run(args)


if __name__ == "__main__":
    main()
