"""Core logic: build a valid-data mask, polygonize it, clean it up, write it out."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import rasterio
from rasterio import features
from rasterio.enums import Resampling
from pyproj import CRS, Transformer
from shapely.geometry import mapping, shape
import shapely
from shapely.ops import unary_union


def _valid_mask(src: rasterio.io.DatasetReader, scale: int) -> tuple[np.ndarray, rasterio.Affine]:
    """Return a boolean mask of pixels that hold data, read at 1/scale resolution."""
    height = max(1, src.height // scale)
    width = max(1, src.width // scale)
    # dataset_mask() honours nodata, alpha bands and internal masks.
    mask = src.dataset_mask(out_shape=(height, width), resampling=Resampling.nearest) > 0
    tr = src.transform * rasterio.Affine.scale(src.width / width, src.height / height)
    return mask, tr


def footprint(
    path: str | Path,
    *,
    scale: int = 1,
    simplify: float = 0.0,
    min_area: float = 0.0,
    fill_holes: bool = True,
    to_crs: str | None = "EPSG:4326",
):
    """Return the footprint of the valid pixels in ``path`` as a shapely geometry.

    scale       read the mask at 1/scale resolution (faster on big scenes)
    simplify    tolerance in pixels of the read mask (0 = no simplification)
    min_area    drop parts smaller than this many pixels (removes speckle)
    fill_holes  remove interior holes (nodata pockets inside the scene)
    to_crs      output CRS; None keeps the raster CRS
    """
    if scale < 1:
        raise ValueError("scale must be >= 1")
    with rasterio.open(path) as src:
        if src.crs is None:
            raise ValueError(f"{path} has no CRS; cannot georeference the footprint")
        mask, tr = _valid_mask(src, scale)
        src_crs = src.crs

    pixel = abs(tr.determinant) ** 0.5  # also right for rotated rasters
    parts = [
        shape(geom)
        for geom, val in features.shapes(mask.astype(np.uint8), mask=mask, transform=tr)
        if val == 1
    ]
    if not parts:
        raise ValueError(f"{path} has no valid pixels")

    geom = unary_union(parts)
    polys = list(getattr(geom, "geoms", [geom]))
    if fill_holes:
        from shapely.geometry import Polygon
        polys = [Polygon(p.exterior) for p in polys]
    if min_area > 0:
        polys = [p for p in polys if p.area >= min_area * pixel * pixel]
        if not polys:
            raise ValueError("min_area removed every part of the footprint")
    geom = unary_union(polys)
    if simplify > 0:
        geom = geom.simplify(simplify * pixel, preserve_topology=True)

    if to_crs is not None and CRS(to_crs) != CRS(src_crs.to_wkt()):
        t = Transformer.from_crs(src_crs.to_wkt(), to_crs, always_xy=True)
        # Straight edges bend in another CRS, so add points first and drop the useless ones afterwards.
        minx, miny, maxx, maxy = geom.bounds
        dense = shapely.segmentize(geom, max(maxx - minx, maxy - miny) / 100)
        out = shapely.transform(dense, lambda xy: np.column_stack(t.transform(xy[:, 0], xy[:, 1])))
        geographic = CRS(to_crs).is_geographic
        if geographic:
            out = _shift_over_antimeridian(out)
        out = out.simplify(0.5 * pixel * (out.area / geom.area) ** 0.5, preserve_topology=True)
        geom = _split_at_antimeridian(out) if geographic else out
    return geom


def _shift_over_antimeridian(geom):
    """Make a scene that crosses the 180th meridian continuous (longitudes up to 360)."""
    west, _, east, _ = geom.bounds
    if east - west <= 180:
        return geom
    moved = shapely.transform(geom, lambda xy: np.column_stack([np.where(xy[:, 0] < 0, xy[:, 0] + 360, xy[:, 0]), xy[:, 1]]))
    return moved if 0 < moved.bounds[2] - moved.bounds[0] < 180 else geom


def _split_at_antimeridian(geom):
    """Cut at 180 degrees, as RFC 7946 asks."""
    if geom.bounds[2] <= 180:
        return geom
    west = geom.intersection(shapely.box(-180, -90, 180, 90))
    east = shapely.transform(geom.intersection(shapely.box(180, -90, 540, 90)), lambda xy: xy - [360, 0])
    polys = [p for g in (west, east) for p in getattr(g, "geoms", [g]) if p.geom_type == "Polygon"]
    return shapely.MultiPolygon(polys)


def write_geojson(geom, out: str | Path, properties: dict | None = None, crs: str = "EPSG:4326") -> None:
    """Write one feature. GeoJSON is always WGS 84 (RFC 7946), so any other ``crs`` is refused."""
    if CRS(crs) != CRS("EPSG:4326"):
        raise ValueError("GeoJSON must be in EPSG:4326; write a Shapefile for other CRS")
    fc = {
        "type": "FeatureCollection",
        "features": [{"type": "Feature", "properties": properties or {}, "geometry": mapping(geom)}],
    }
    Path(out).write_text(json.dumps(fc), encoding="utf-8")


def write_shapefile(geom, out: str | Path, crs: str = "EPSG:4326", properties: dict | None = None) -> None:
    """Write a single-feature polygon Shapefile with a .prj file."""
    import shapefile  # pyshp

    out = Path(out).with_suffix("")
    props = properties or {}
    with shapefile.Writer(str(out), shapeType=shapefile.POLYGON) as w:
        w.field("name", "C", size=254)
        used = {"name"}
        for key in props:
            if key != "name":
                short, n = key[:10], 1
                while short.lower() in used:  # DBF names have 10 characters at most
                    short, n = f"{key[:10 - len(str(n)) - 1]}_{n}", n + 1
                used.add(short.lower())
                w.field(short, "C", size=254)
        polys = list(getattr(geom, "geoms", [geom]))
        rings = []
        for p in polys:
            # Shapefile: outer rings clockwise, holes counter-clockwise.
            rings.append(list(p.exterior.coords)[::-1] if p.exterior.is_ccw else list(p.exterior.coords))
            for h in p.interiors:
                rings.append(list(h.coords) if h.is_ccw else list(h.coords)[::-1])
        w.poly(rings)
        w.record(str(props.get("name", "")), *[str(v) for k, v in props.items() if k != "name"])
    out.with_suffix(".prj").write_text(CRS(crs).to_wkt("WKT1_ESRI"), encoding="utf-8")
