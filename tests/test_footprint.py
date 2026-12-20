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


def rotated(path, angle, crs="EPSG:32642", x=500000, y=5700000, size=100, pixel=10):
    tr = rasterio.Affine.translation(x, y) * rasterio.Affine.rotation(angle) * rasterio.Affine.scale(pixel, -pixel)
    data = np.ones((size, size), dtype=np.uint8)
    data[50, :] = 0
    data[50, 0] = 0
    with rasterio.open(path, "w", driver="GTiff", height=size, width=size, count=1, dtype="uint8",
                       crs=crs, transform=tr, nodata=0) as dst:
        dst.write(data, 1)
    return path


@pytest.mark.parametrize("angle", [0, 30, 90])
def test_min_area_on_rotated_raster(tmp_path, angle):
    path = rotated(tmp_path / "r.tif", angle)  # parts of 5000 and 4900 pixels
    geom = footprint(path, to_crs=None, min_area=4950)
    assert geom.area == pytest.approx(5000 * 100)


def test_geojson_refuses_other_crs(scene, tmp_path):
    with pytest.raises(ValueError, match="4326"):
        write_geojson(footprint(scene, to_crs=None), tmp_path / "a.geojson", crs="EPSG:32642")
    with pytest.raises(SystemExit):
        main([str(scene), "-o", str(tmp_path), "--crs", "EPSG:32642"])


def test_antimeridian_is_split(tmp_path):
    path = rotated(tmp_path / "am.tif", 0, crs="EPSG:32660", x=600000, y=7000000, pixel=1000)
    geom = footprint(path, min_area=10)
    assert geom.geom_type == "MultiPolygon" and geom.is_valid
    assert sum(p.bounds[2] - p.bounds[0] for p in geom.geoms) < 5  # not a belt around the globe
    assert geom.bounds[0] == -180 and geom.bounds[2] == 180


def test_long_edges_follow_the_projection(tmp_path):
    path = rotated(tmp_path / "big.tif", 0, x=300000, size=1000, pixel=110)
    native = footprint(path, to_crs=None, scale=1)
    from pyproj import Transformer
    import shapely
    back = Transformer.from_crs("EPSG:4326", "EPSG:32642", always_xy=True)
    dense = shapely.segmentize(footprint(path, scale=1), 0.005)
    got = shapely.transform(dense, lambda xy: np.column_stack(back.transform(xy[:, 0], xy[:, 1])))
    assert shapely.hausdorff_distance(got, native) < 110  # one pixel; straight edges in degrees miss by more


def test_dbf_names_stay_unique(scene, tmp_path):
    import shapefile
    write_shapefile(footprint(scene), tmp_path / "n.shp",
                    properties={"name": "s", "acquisition_start": "1", "acquisition_stop": "2"})
    with shapefile.Reader(str(tmp_path / "n.shp")) as r:
        names = [f[0] for f in r.fields if f[0] != "DeletionFlag"]
    assert len(names) == len(set(names)) == 3


def test_same_names_in_different_folders_keep_both(tmp_path):
    data = np.ones((40, 40), dtype="uint8")
    paths = []
    for d in ("a", "b"):
        (tmp_path / d).mkdir()
        make_raster(tmp_path / d / "scene.tif", data)
        paths.append(tmp_path / d / "scene.tif")
    assert main([str(p) for p in paths] + ["-o", str(tmp_path / "out")]) == 0
    assert sorted(p.name for p in (tmp_path / "out").glob("*.geojson")) == ["a_scene.geojson", "b_scene.geojson"]
