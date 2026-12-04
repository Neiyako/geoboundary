"""GeoBoundary: an agent-facing boundary data composition layer."""

__version__ = "0.5.0"

from .sdk import BoundaryDataset, GeoBoundary, Region

__all__ = ["BoundaryDataset", "GeoBoundary", "Region", "__version__"]
