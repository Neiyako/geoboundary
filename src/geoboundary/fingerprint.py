"""内容指纹：跨容器格式（GeoJSON/GPKG/Parquet）可复现的数据集标识。

指纹包含 CRS、要素数、属性列名与逐要素 WKB；不包含文件容器元数据，
避免同一数据因写入格式或时间戳不同而得到不同指纹。
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import geopandas as gpd
import shapely


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 256), b""):
            digest.update(chunk)
    return digest.hexdigest()


def frame_fingerprint(frame: gpd.GeoDataFrame) -> str:
    digest = hashlib.sha256()
    crs = frame.crs.to_string() if frame.crs is not None else ""
    digest.update(crs.encode("utf-8"))
    digest.update(b"\x1f")
    digest.update(str(len(frame)).encode("utf-8"))
    for column in sorted(str(column) for column in frame.columns):
        digest.update(b"\x1e")
        digest.update(column.encode("utf-8"))
    for geometry in frame.geometry:
        digest.update(b"\x1d")
        if geometry is None:
            digest.update(b"\x00")
        elif geometry.is_empty:
            digest.update(b"\x01")
            digest.update(geometry.geom_type.encode("utf-8"))
        else:
            digest.update(
                shapely.to_wkb(
                    geometry,
                    hex=False,
                    output_dimension=3,
                    byte_order=1,
                    include_srid=False,
                    flavor="iso",
                )
            )
    return digest.hexdigest()


__all__ = ["file_sha256", "frame_fingerprint"]
