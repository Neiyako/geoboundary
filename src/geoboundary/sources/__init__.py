"""Data source adapters."""

from .cgaz import CGAZ_LEVELS, CgazSource, normalize_cgaz_adm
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
    "CGAZ_LEVELS",
    "METADATA_URL",
    "NATURAL_EARTH_FILES",
    "NE_ATTRIBUTION",
    "NE_TERMS_URL",
    "NE_VERSION",
    "Catalog",
    "CatalogEntry",
    "CgazSource",
    "GeoBoundariesSource",
    "NaturalEarthFile",
    "NaturalEarthSource",
    "OsmSource",
    "WklsSource",
    "license_from_metadata",
    "normalize_cgaz_adm",
    "parse_catalog",
    "parse_osm_ref",
    "parse_wkls_id",
]
