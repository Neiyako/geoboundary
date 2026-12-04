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
from .naturalearth import (
    NATURAL_EARTH_FILES,
    NE_ATTRIBUTION,
    NE_TERMS_URL,
    NE_VERSION,
    NaturalEarthFile,
    NaturalEarthSource,
)
from .osm import OsmSource, parse_osm_ref
from .wkls import WklsSource, parse_wkls_id

__all__ = [
    "CATALOG_URL",
    "METADATA_URL",
    "NATURAL_EARTH_FILES",
    "NE_ATTRIBUTION",
    "NE_TERMS_URL",
    "NE_VERSION",
    "Catalog",
    "CatalogEntry",
    "GeoBoundariesSource",
    "NaturalEarthFile",
    "NaturalEarthSource",
    "OsmSource",
    "WklsSource",
    "license_from_metadata",
    "parse_catalog",
    "parse_osm_ref",
    "parse_wkls_id",
]
