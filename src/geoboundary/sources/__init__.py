"""Data source adapters."""

from .geoboundaries import (
    CATALOG_URL,
    METADATA_URL,
    Catalog,
    CatalogEntry,
    GeoBoundariesSource,
    license_from_metadata,
    parse_catalog,
)

__all__ = [
    "CATALOG_URL",
    "METADATA_URL",
    "Catalog",
    "CatalogEntry",
    "GeoBoundariesSource",
    "license_from_metadata",
    "parse_catalog",
]
