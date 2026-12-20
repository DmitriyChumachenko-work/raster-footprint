import json

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from raster_footprint import footprint, write_geojson, write_shapefile
from raster_footprint.cli import main


def make_raster(path, data, nodata=0, crs="EPSG:32642"):
    tr = from_origin(500000, 5700000, 10, 10)  # 10 m pixels, UTM 42N
    with rasterio.open(path, "w", driver="GTiff", height=data.shape[0], width=data.shape[1],
                       count=1, dtype=data.dtype, crs=crs, transform=tr, nodata=nodata) as dst:
        dst.write(data, 1)


@pytest.fixture
def scene(tmp_path):
    data = np.zeros((100, 100), dtype=np.uint16)
    data[20:80, 10:90] = 500          # 60 x 80 px of data
    data[40:45, 40:45] = 0            # a hole inside
    data[2, 2] = 7                    # one speckle pixel
    path = tmp_path / "scene.tif"
    make_raster(path, data)
    return path


def test_area_in_native_crs(scene):
    geom = footprint(scene, to_crs=None, min_area=4)
    assert geom.area == pytest.approx(60 * 80 * 100)  # hole filled, speckle removed


def test_keep_holes(scene):
    geom = footprint(scene, to_crs=None, min_area=4, fill_holes=False)
    assert geom.area == pytest.approx((60 * 80 - 25) * 100)


def test_reprojects_to_wgs84(scene):
    geom = footprint(scene, min_area=4)
    minx, miny, maxx, maxy = geom.bounds
    assert 60 < minx < 72 and 40 < miny < 56  # UTM 42N lies over Kazakhstan


def test_no_valid_pixels(tmp_path):
    path = tmp_path / "empty.tif"
    make_raster(path, np.zeros((10, 10), dtype=np.uint8))
    with pytest.raises(ValueError, match="no valid pixels"):
        footprint(path)


def test_writers(scene, tmp_path):
    geom = footprint(scene, min_area=4)
    write_geojson(geom, tmp_path / "a.geojson", {"name": "scene"})
    fc = json.loads((tmp_path / "a.geojson").read_text())
    assert fc["features"][0]["properties"]["name"] == "scene"
    write_shapefile(geom, tmp_path / "a.shp", properties={"name": "scene"})
    for ext in (".shp", ".shx", ".dbf", ".prj"):
        assert (tmp_path / f"a{ext}").exists()
    import shapefile
    r = shapefile.Reader(str(tmp_path / "a.shp"))
    assert len(r.shapes()) == 1 and r.record(0)["name"] == "scene"


def test_cli(scene, tmp_path):
    out = tmp_path / "out"
    assert main([str(scene), "-o", str(out), "-f", "shp", "--scale", "1"]) == 0
    assert (out / "scene.shp").exists()
