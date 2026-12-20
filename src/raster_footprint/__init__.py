"""Extract the valid-data footprint of a raster."""
from .core import footprint, write_geojson, write_shapefile

__all__ = ["footprint", "write_geojson", "write_shapefile"]
__version__ = "0.1.0"
