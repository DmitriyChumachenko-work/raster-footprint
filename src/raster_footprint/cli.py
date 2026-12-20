"""Command line interface: raster-footprint scene.tif -o scene.geojson"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from pyproj import CRS

from .core import footprint, write_geojson, write_shapefile


def _out_stems(paths: list[Path]) -> dict[Path, str]:
    """Output name per input; same-named files from different folders get the folder added."""
    count: dict[str, int] = {}
    for q in paths:
        count[q.stem.lower()] = count.get(q.stem.lower(), 0) + 1
    stems, used = {}, set()
    for q in paths:
        stem = q.stem if count[q.stem.lower()] == 1 else f"{q.parent.name}_{q.stem}"
        base, n = stem, 2
        while stem.lower() in used:
            stem, n = f"{base}_{n}", n + 1
        used.add(stem.lower())
        stems[q] = stem
    return stems


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Extract the valid-data footprint of rasters.")
    p.add_argument("rasters", nargs="+", type=Path, help="input GeoTIFF(s)")
    p.add_argument("-o", "--out-dir", type=Path, default=Path("."), help="output folder")
    p.add_argument("-f", "--format", choices=["geojson", "shp"], default="geojson")
    p.add_argument("--scale", type=int, default=4, help="read mask at 1/scale resolution (default 4)")
    p.add_argument("--simplify", type=float, default=1.0, help="tolerance in mask pixels (default 1)")
    p.add_argument("--min-area", type=float, default=16, help="drop parts smaller than N mask pixels")
    p.add_argument("--keep-holes", action="store_true", help="keep interior nodata holes")
    p.add_argument("--crs", default="EPSG:4326", help="output CRS (default EPSG:4326)")
    a = p.parse_args(argv)
    if a.format == "geojson" and CRS(a.crs) != CRS("EPSG:4326"):
        p.error("GeoJSON must be in EPSG:4326; use --format shp for other CRS")

    a.out_dir.mkdir(parents=True, exist_ok=True)
    failed = 0
    stems = _out_stems(a.rasters)
    for path in a.rasters:
        try:
            geom = footprint(path, scale=a.scale, simplify=a.simplify, min_area=a.min_area,
                             fill_holes=not a.keep_holes, to_crs=a.crs)
        except Exception as exc:  # report and continue with the next file
            print(f"[skip] {path}: {exc}", file=sys.stderr)
            failed += 1
            continue
        props = {"name": path.stem}
        if a.format == "geojson":
            out = a.out_dir / f"{stems[path]}.geojson"
            write_geojson(geom, out, props)
        else:
            out = a.out_dir / f"{stems[path]}.shp"
            write_shapefile(geom, out, a.crs, props)
        print(f"[ok] {path} -> {out}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
