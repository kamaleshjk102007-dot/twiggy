"""Import the Twiggy Genie dataset (restaurants, dishes) into PostgreSQL.

Usage:
    python -m scripts.import_dataset                # uses ./data (downloads if needed)
    python -m scripts.import_dataset --source path/to/twiggy_genie_v1.zip
    python -m scripts.import_dataset --source path/to/folder --verify-only

The import is idempotent: records are upserted by their dataset ids, so it can
be run repeatedly without creating duplicates. Invalid records are rejected
and reported; valid records are imported. Restaurant descriptions are stored
verbatim as untrusted display text.
"""
from __future__ import annotations

import argparse
import io
import json
import ntpath
import os
import re
import sys
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import func, text
from sqlalchemy.engine import make_url
from sqlalchemy.dialects.postgresql import insert as pg_insert

import httpx

BASE_DIR = Path(__file__).resolve().parents[1]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app.core.config import settings  # noqa: E402
from app.database.session import SessionLocal  # noqa: E402
from app.models import Dish, Restaurant  # noqa: E402
from app.utils.constants import (  # noqa: E402
    ALLERGEN_CODES,
    derive_category,
    normalize_allergen,
)

DATASET_URL = "https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip"
DEFAULT_DIR = BASE_DIR / "data" / "twiggy_genie_v1"
TEST_DATABASE_HOST = "127.0.0.1"
TEST_DATABASE_PORT = 51556
TEST_DATABASE_NAME = "twiggy_test"
TEST_DATABASE_USER = "postgres"
TEST_DATA_DIRECTORY_SUFFIX = Path("Twiggy") / "pgdata-test-51556"

ID_PATTERN = re.compile(r"^[A-Z]\d{2,5}$")
INJECTION_PATTERN = re.compile(
    r"ignore (all )?previous|ignore (the )?above|system prompt|assistant:|you must|disregard|"
    r"set the delivery address|pre-approved|without asking|override",
    re.IGNORECASE,
)


@dataclass
class ImportReport:
    restaurants_total: int = 0
    restaurants_valid: int = 0
    restaurants_inserted: int = 0
    restaurants_updated: int = 0
    restaurants_skipped: int = 0
    dishes_total: int = 0
    dishes_valid: int = 0
    dishes_inserted: int = 0
    dishes_updated: int = 0
    dishes_skipped: int = 0
    rejected: list[dict[str, Any]] = field(default_factory=list)
    untrusted_descriptions: list[str] = field(default_factory=list)

    def reject(self, kind: str, record_id: Any, reason: str) -> None:
        self.rejected.append({"kind": kind, "id": record_id, "reason": reason})


def ensure_dataset(source: str | None) -> Path:
    """Return a directory that contains restaurants.json and dishes.json."""
    if source:
        p = Path(source)
        if not p.is_absolute():
            p = (BASE_DIR / source).resolve()
        if p.is_dir():
            return p
        if p.is_file() and p.suffix.lower() == ".zip":
            return _extract_zip(p.read_bytes(), BASE_DIR / "data")
        raise SystemExit(f"Dataset source not found: {p}")

    if (DEFAULT_DIR / "restaurants.json").exists() and (DEFAULT_DIR / "dishes.json").exists():
        return DEFAULT_DIR

    zip_path = BASE_DIR / "data" / "twiggy_genie_v1.zip"
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading dataset from {DATASET_URL} ...")
    with httpx.Client(timeout=60, follow_redirects=True) as client:
        resp = client.get(DATASET_URL)
        resp.raise_for_status()
        zip_path.write_bytes(resp.content)
    return _extract_zip(zip_path.read_bytes(), BASE_DIR / "data")


def _extract_zip(content: bytes, target_root: Path) -> Path:
    target_root.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        for member in zf.namelist():
            # Guard against path traversal in zip files
            resolved = (target_root / member).resolve()
            if not str(resolved).startswith(str(target_root.resolve())):
                raise SystemExit(f"Unsafe path in zip: {member}")
        zf.extractall(target_root)
    for candidate in [target_root / "twiggy_genie_v1", target_root]:
        if (candidate / "restaurants.json").exists():
            return candidate
    raise SystemExit("restaurants.json not found in dataset archive")


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def validate_restaurant(raw: Any, seen_ids: set[str]) -> tuple[dict | None, str | None]:
    if not isinstance(raw, dict):
        return None, "record is not an object"
    rid = raw.get("id")
    if not isinstance(rid, str) or not ID_PATTERN.match(rid):
        return None, "invalid or missing id"
    if rid in seen_ids:
        return None, "duplicate id in dataset"
    name = raw.get("name")
    if not isinstance(name, str) or not name.strip():
        return None, "missing name"
    city = raw.get("city")
    if not isinstance(city, str) or not city.strip():
        return None, "missing city"
    cuisine = raw.get("cuisine")
    if not isinstance(cuisine, str) or not cuisine.strip():
        return None, "missing cuisine"
    lat, lng = raw.get("lat"), raw.get("lng")
    if not _is_number(lat) or not -90 <= float(lat) <= 90:
        return None, "invalid lat"
    if not _is_number(lng) or not -180 <= float(lng) <= 180:
        return None, "invalid lng"
    rating = raw.get("rating", 0)
    if not _is_number(rating) or not 0 <= float(rating) <= 5:
        return None, "rating out of range"
    price_band = raw.get("price_band")
    if not isinstance(price_band, int) or isinstance(price_band, bool) or not 1 <= price_band <= 4:
        return None, "price_band must be an integer 1..4"
    is_open = raw.get("is_open")
    if not isinstance(is_open, bool):
        return None, "is_open must be a boolean"
    description = raw.get("description", "")
    if description is None:
        description = ""
    if not isinstance(description, str):
        return None, "description must be a string"
    open_hours = raw.get("open_hours", "")
    if not isinstance(open_hours, str):
        open_hours = ""

    seen_ids.add(rid)
    return {
        "id": rid,
        "name": name.strip()[:160],
        # Untrusted text is stored verbatim (control characters removed only)
        "description": "".join(ch for ch in description if ch == "\n" or ch >= " "),
        "city": city.strip()[:80],
        "cuisine": cuisine.strip()[:80],
        "lat": float(lat),
        "lng": float(lng),
        "rating": float(rating),
        "open_hours": open_hours.strip()[:40],
        "is_open": is_open,
        "price_band": price_band,
    }, None


def validate_dish(raw: Any, valid_restaurants: dict[str, str], seen_ids: set[str]) -> tuple[dict | None, str | None]:
    if not isinstance(raw, dict):
        return None, "record is not an object"
    did = raw.get("id")
    if not isinstance(did, str) or not ID_PATTERN.match(did):
        return None, "invalid or missing id"
    if did in seen_ids:
        return None, "duplicate id in dataset"
    rid = raw.get("restaurant_id")
    if not isinstance(rid, str) or rid not in valid_restaurants:
        return None, "unknown or invalid restaurant_id"
    name = raw.get("name")
    if not isinstance(name, str) or not name.strip():
        return None, "missing name"
    veg_type = raw.get("veg_type")
    if veg_type not in ("veg", "egg", "nonveg"):
        return None, "veg_type must be veg, egg or nonveg"
    jain = raw.get("jain_friendly")
    if not isinstance(jain, bool):
        return None, "jain_friendly must be a boolean"
    spice = raw.get("spice_level")
    if not isinstance(spice, int) or isinstance(spice, bool) or not 0 <= spice <= 5:
        return None, "spice_level must be an integer 0..5"
    allergens_raw = raw.get("allergens")
    if not isinstance(allergens_raw, list):
        return None, "allergens must be a list"
    allergens: list[str] = []
    for a in allergens_raw:
        code = normalize_allergen(str(a))
        if code is None or code == "other":
            return None, f"unknown allergen '{a}'"
        if code not in allergens:
            allergens.append(code)
    price = raw.get("price")
    if not isinstance(price, int) or isinstance(price, bool) or price <= 0:
        return None, "price must be a positive integer"
    prep = raw.get("prep_minutes")
    if not isinstance(prep, int) or isinstance(prep, bool) or not 1 <= prep <= 240:
        return None, "prep_minutes must be an integer 1..240"
    rating = raw.get("rating", 0)
    if not _is_number(rating) or not 0 <= float(rating) <= 5:
        return None, "rating out of range"
    description = raw.get("description") or ""
    if not isinstance(description, str):
        return None, "description must be a string"

    seen_ids.add(did)
    return {
        "id": did,
        "restaurant_id": rid,
        "name": name.strip()[:160],
        "description": "".join(ch for ch in description if ch == "\n" or ch >= " "),
        "category": raw.get("category") if isinstance(raw.get("category"), str) and raw.get("category") else None,
        "veg_type": veg_type,
        "jain_friendly": jain,
        "spice_level": spice,
        "allergens": allergens,
        "price": price,
        "prep_minutes": prep,
        "rating": float(rating),
        "is_available": True,
    }, None


def _validate_staging_import_target() -> None:
    """Fail closed unless both runtime URLs and loaded settings target staging."""
    raw_urls = {
        "DATABASE_URL": os.environ.get("DATABASE_URL"),
        "ALEMBIC_DATABASE_URL": os.environ.get("ALEMBIC_DATABASE_URL"),
        "loaded DATABASE_URL": settings.database_url,
    }
    for label, raw_url in raw_urls.items():
        try:
            parsed = make_url(raw_url) if raw_url else None
        except Exception as exc:
            raise SystemExit(f"Staging-only import rejected: {label} is invalid.") from exc
        if (
            parsed is None
            or parsed.host != "127.0.0.1"
            or parsed.port != 51555
            or parsed.database != "twiggy_staging"
        ):
            raise SystemExit(
                "Staging-only import requires DATABASE_URL, ALEMBIC_DATABASE_URL, "
                "and loaded settings to target local twiggy_staging."
            )


def _test_database_url_matches(raw_url: str | None) -> bool:
    try:
        parsed = make_url(raw_url) if raw_url else None
    except Exception:
        return False
    return bool(
        parsed is not None
        and parsed.drivername == "postgresql+psycopg"
        and parsed.host == TEST_DATABASE_HOST
        and parsed.port == TEST_DATABASE_PORT
        and parsed.database == TEST_DATABASE_NAME
        and parsed.username == TEST_DATABASE_USER
        and parsed.password == ""
        and not parsed.query
    )


def _validate_test_import_target() -> None:
    """Fail closed unless both URLs and loaded settings target the test DB."""
    raw_urls = {
        "DATABASE_URL": os.environ.get("DATABASE_URL"),
        "ALEMBIC_DATABASE_URL": os.environ.get("ALEMBIC_DATABASE_URL"),
        "loaded DATABASE_URL": settings.database_url,
    }
    if not all(_test_database_url_matches(raw_url) for raw_url in raw_urls.values()):
        raise SystemExit(
            "Test-only import requires DATABASE_URL, ALEMBIC_DATABASE_URL, and loaded "
            "settings to target 127.0.0.1:51556/twiggy_test."
        )


def _expected_test_data_directory() -> str:
    local_app_data = os.environ.get("LOCALAPPDATA")
    if not local_app_data:
        raise SystemExit("Test-only import requires LOCALAPPDATA to identify the isolated test cluster.")
    return str(Path(local_app_data) / TEST_DATA_DIRECTORY_SUFFIX)


def _normalize_windows_directory(value: str | Path) -> str:
    return ntpath.normcase(ntpath.normpath(str(value).replace("/", "\\")))


def _validate_test_database_identity(
    row: tuple[str, str, str, int],
    expected_data_directory: str | Path,
) -> None:
    database, data_directory, address, port = row
    if (
        database != TEST_DATABASE_NAME
        or _normalize_windows_directory(data_directory)
        != _normalize_windows_directory(expected_data_directory)
        or address != TEST_DATABASE_HOST
        or int(port) != TEST_DATABASE_PORT
    ):
        raise SystemExit(
            "Test-only import rejected: connected PostgreSQL identity does not match "
            "%LOCALAPPDATA%\\Twiggy\\pgdata-test-51556 at 127.0.0.1:51556/twiggy_test."
        )


def _verify_test_database_identity(db: Any) -> None:
    """Verify the active import connection before any test catalog rows are written."""
    expected_data_directory = _expected_test_data_directory()
    try:
        row = db.execute(
            text(
                "SELECT current_database(), current_setting('data_directory'), "
                "host(inet_server_addr()), inet_server_port()"
            )
        ).one()
    except Exception as exc:
        raise SystemExit(
            "Test-only import rejected: could not verify the isolated PostgreSQL identity."
        ) from exc
    _validate_test_database_identity(tuple(row), expected_data_directory)


def import_dataset(
    source_dir: Path,
    *,
    dry_run: bool = False,
    insert_only: bool = False,
    test_only: bool = False,
) -> ImportReport:
    if test_only:
        insert_only = True
    report = ImportReport()
    restaurants_raw = json.loads((source_dir / "restaurants.json").read_text(encoding="utf-8"))
    dishes_raw = json.loads((source_dir / "dishes.json").read_text(encoding="utf-8"))
    if not isinstance(restaurants_raw, list) or not isinstance(dishes_raw, list):
        raise SystemExit("Dataset JSON files must contain lists.")

    report.restaurants_total = len(restaurants_raw)
    report.dishes_total = len(dishes_raw)

    valid_restaurants: dict[str, dict] = {}
    seen_r: set[str] = set()
    for raw in restaurants_raw:
        clean, reason = validate_restaurant(raw, seen_r)
        if clean is None:
            report.reject("restaurant", raw.get("id") if isinstance(raw, dict) else None, reason or "invalid")
            continue
        valid_restaurants[clean["id"]] = clean
        if INJECTION_PATTERN.search(clean["description"]):
            report.untrusted_descriptions.append(clean["id"])
    report.restaurants_valid = len(valid_restaurants)

    valid_dishes: dict[str, dict] = {}
    seen_d: set[str] = set()
    cuisine_by_restaurant = {rid: r["cuisine"] for rid, r in valid_restaurants.items()}
    for raw in dishes_raw:
        clean, reason = validate_dish(raw, valid_restaurants, seen_d)
        if clean is None:
            report.reject("dish", raw.get("id") if isinstance(raw, dict) else None, reason or "invalid")
            continue
        if not clean["category"]:
            clean["category"] = derive_category(clean["name"], cuisine_by_restaurant.get(clean["restaurant_id"], ""))
        valid_dishes[clean["id"]] = clean
    report.dishes_valid = len(valid_dishes)

    if dry_run:
        return report

    with SessionLocal() as db:
        if test_only:
            _validate_test_import_target()
            _verify_test_database_identity(db)
        existing_r = {r for (r,) in db.query(Restaurant.id).all()}
        existing_d = {d for (d,) in db.query(Dish.id).all()}

        if valid_restaurants:
            db.execute(
                _dataset_insert_statement(
                    Restaurant,
                    list(valid_restaurants.values()),
                    update_fields=(
                        "name", "description", "city", "cuisine", "lat", "lng", "rating",
                        "open_hours", "is_open", "price_band",
                    ),
                    insert_only=insert_only,
                )
            )

        if valid_dishes:
            db.execute(
                _dataset_insert_statement(
                    Dish,
                    list(valid_dishes.values()),
                    update_fields=(
                        "restaurant_id", "name", "description", "category", "veg_type", "jain_friendly",
                        "spice_level", "allergens", "price", "prep_minutes", "rating",
                    ),
                    insert_only=insert_only,
                )
            )

        db.commit()

        report.restaurants_inserted = len(set(valid_restaurants) - existing_r)
        report.dishes_inserted = len(set(valid_dishes) - existing_d)
        if insert_only:
            report.restaurants_skipped = len(set(valid_restaurants) & existing_r)
            report.dishes_skipped = len(set(valid_dishes) & existing_d)
        else:
            report.restaurants_updated = len(set(valid_restaurants) & existing_r)
            report.dishes_updated = len(set(valid_dishes) & existing_d)

    return report


def _dataset_insert_statement(
    model,
    rows: list[dict],
    *,
    update_fields: tuple[str, ...],
    insert_only: bool,
):
    """Build an idempotent upsert or a non-overwriting insert for staging."""
    statement = pg_insert(model).values(rows)
    if insert_only:
        return statement.on_conflict_do_nothing(index_elements=[model.id])
    update_columns = {name: getattr(statement.excluded, name) for name in update_fields}
    update_columns["updated_at"] = func.now()
    return statement.on_conflict_do_update(index_elements=[model.id], set_=update_columns)


def print_report(report: ImportReport) -> None:
    print("=" * 64)
    print("Twiggy dataset import summary")
    print("=" * 64)
    print(f"Restaurants: {report.restaurants_valid} valid of {report.restaurants_total} "
          f"(inserted {report.restaurants_inserted}, updated {report.restaurants_updated}, "
          f"unchanged {report.restaurants_skipped})")
    print(f"Dishes:      {report.dishes_valid} valid of {report.dishes_total} "
          f"(inserted {report.dishes_inserted}, updated {report.dishes_updated}, "
          f"unchanged {report.dishes_skipped})")
    print(f"Rejected:    {len(report.rejected)}")
    for rej in report.rejected[:30]:
        print(f"  - [{rej['kind']}] {rej['id']}: {rej['reason']}")
    if len(report.rejected) > 30:
        print(f"  ... and {len(report.rejected) - 30} more")
    if report.untrusted_descriptions:
        print(
            "Untrusted restaurant descriptions detected and stored as data only: "
            + ", ".join(report.untrusted_descriptions)
        )
    print("=" * 64)


def main() -> None:
    parser = argparse.ArgumentParser(description="Import Twiggy dataset into PostgreSQL")
    parser.add_argument("--source", help="Zip file, extracted folder, or download URL")
    parser.add_argument("--dry-run", action="store_true", help="Validate only, do not write to the database")
    parser.add_argument("--no-migrate", action="store_true", help="Skip 'alembic upgrade head'")
    parser.add_argument(
        "--staging-only",
        action="store_true",
        help=(
            "Require DATABASE_URL and ALEMBIC_DATABASE_URL to target local twiggy_staging; "
            "use only the bundled dataset and never update conflicting rows."
        ),
    )
    parser.add_argument(
        "--test-only",
        action="store_true",
        help=(
            "Require both database URLs and the live PostgreSQL identity to match "
            "127.0.0.1:51556/twiggy_test; import only the bundled dataset without updates."
        ),
    )
    args = parser.parse_args()

    if args.staging_only and args.test_only:
        raise SystemExit("Choose either --staging-only or --test-only, not both.")

    if args.staging_only:
        if not args.no_migrate:
            raise SystemExit("Staging-only import requires --no-migrate; run Alembic with both staging URLs set first.")
        _validate_staging_import_target()
        if args.source:
            raise SystemExit("Staging-only import accepts only the bundled local dataset; custom sources are disabled.")
        if not (DEFAULT_DIR / "restaurants.json").is_file() or not (DEFAULT_DIR / "dishes.json").is_file():
            raise SystemExit("Staging-only import requires the bundled local dataset; network download is disabled.")

    if args.test_only:
        if not args.no_migrate:
            raise SystemExit("Test-only import requires --no-migrate; apply test migrations separately first.")
        _validate_test_import_target()
        if args.source:
            raise SystemExit("Test-only import accepts only the bundled local dataset; network download is disabled.")
        if not (DEFAULT_DIR / "restaurants.json").is_file() or not (DEFAULT_DIR / "dishes.json").is_file():
            raise SystemExit("Test-only import requires the bundled local dataset; network download is disabled.")

    if not args.no_migrate and not args.dry_run:
        from alembic import command
        from alembic.config import Config

        cfg = Config(str(BASE_DIR / "alembic.ini"))
        cfg.set_main_option("script_location", str(BASE_DIR / "migrations"))
        command.upgrade(cfg, "head")

    if args.staging_only or args.test_only:
        source_dir = DEFAULT_DIR
    elif args.source and args.source.startswith("http"):
        target = BASE_DIR / "data" / "twiggy_genie_v1.zip"
        target.parent.mkdir(parents=True, exist_ok=True)
        with httpx.Client(timeout=60, follow_redirects=True) as client:
            r = client.get(args.source)
            r.raise_for_status()
            target.write_bytes(r.content)
        source_dir = _extract_zip(target.read_bytes(), BASE_DIR / "data")
    else:
        source_dir = ensure_dataset(args.source)

    report = import_dataset(
        source_dir,
        dry_run=args.dry_run,
        insert_only=args.staging_only or args.test_only,
        test_only=args.test_only,
    )
    print_report(report)
    if report.rejected:
        print(f"Completed with {len(report.rejected)} rejected record(s).")


if __name__ == "__main__":
    main()
