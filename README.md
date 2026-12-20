# raster-footprint

Extract the **valid-data footprint** of satellite scenes (GeoTIFF) as GeoJSON or Shapefile.

Satellite scenes are rarely rectangles: after orthorectification they are rotated
and surrounded by nodata. Catalogues, coverage maps and tasking reports need the real
outline of the imaged area, not the bounding box. This tool turns any GeoTIFF into a
clean polygon in one command.

![Footprint of a partial Sentinel-2 scene](docs/footprint_demo.png)

*Sentinel-2 L2A true colour, tile 42UXB near Astana, 10 July 2024: about a quarter of the tile
lies outside the satellite swath. The red outline is the footprint the tool returns (read at
1/8 resolution, under a second for a 290 MB scene). Contains modified Copernicus Sentinel data 2024.*

## Features
- Uses the raster's own mask (nodata value, alpha band or internal mask)
- Fast on large scenes: reads the mask at reduced resolution (`--scale`)
- Removes speckle (`--min-area`), fills interior holes, simplifies the outline
- Reprojects to any CRS (WGS 84 by default)
- Writes GeoJSON or Shapefile (with `.prj`), processes whole folders in batch
- GeoJSON is always WGS 84, as RFC 7946 requires; use Shapefile for other CRS
- Scenes across the 180th meridian are split into two parts

## Install
```bash
pip install git+https://github.com/DmitriyChumachenko-work/raster-footprint
```

## Usage
```bash
# one scene -> GeoJSON in WGS 84
raster-footprint S2B_T42TXN_20250701.tif -o footprints/

# a folder of scenes -> Shapefiles in UTM 42N, finer outline
raster-footprint data/*.tif -o footprints/ -f shp --crs EPSG:32642 --scale 2 --simplify 0.5
```

From Python:
```python
from raster_footprint import footprint, write_geojson
geom = footprint("scene.tif", scale=4, simplify=1, min_area=16)
print(geom.area, geom.bounds)
write_geojson(geom, "scene.geojson", {"name": "scene"})
```

## How it works
1. `dataset_mask()` returns which pixels hold data (nodata, alpha and masks honoured).
2. `rasterio.features.shapes` turns the mask into polygons in map coordinates.
3. Parts are merged, holes filled, small parts dropped, and the outline simplified.
4. The result is reprojected with pyproj and written out.

## Try it on open data
Download any Sentinel-2 L2A band (for example from the public
[Earth Search STAC](https://earth-search.aws.element84.com/v1) or
[Copernicus Data Space](https://dataspace.copernicus.eu/)) and run the tool on it.
Remote Cloud-Optimized GeoTIFFs also work directly by URL, because rasterio reads them over HTTP.

## Tests
```bash
pip install -e .[test]
pytest
```

## License
MIT
