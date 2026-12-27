"""
离线网格、结果 XML 解析（静态/矢量/多帧瞬态/XY 曲线）、studyrlt 提取与 .npz 验收门禁工具。
纯 Python + NumPy 实现，无需打开 Moldflow Synergy。
"""

from __future__ import annotations

import os
import re
import subprocess
import numpy as np

from .constants import find_moldflow_exe


def _read_xml_text(xml_path: str) -> str:
    """读取 Moldflow XML 文本：兼容 UTF-8 与中文环境 gb2312/gbk 编码。"""
    with open(xml_path, "rb") as f:
        raw = f.read()
    head = raw[:200].lower()
    if b"gb2312" in head or b"gbk" in head or b"gb18030" in head:
        return raw.decode("gbk", errors="replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("gbk", errors="replace")


def parse_pat_mesh_all(pat_path: str) -> dict[str, np.ndarray]:
    """
    解析 Moldflow 导出的 Patran 中性网格文件 (*.pat)，同时支持：
      - 1D 梁/流道单元 (Packet 02, iv == 2)
      - 2D 三角形壳单元 (Packet 02, iv == 3)
      - 2D 四边形壳单元 (Packet 02, iv == 4)
      - 3D 四面体实体单元 (Packet 02, iv == 5)

    自动处理：
      1. Fortran 16 字符定宽坐标切片（防止负数紧贴前数导致 split 失败）；
      2. 单位自适应检测（若最大绝对坐标 < 2.0 视为米，自动乘 1000 转为毫米）。
    """
    node_ids: list[int] = []
    coords: list[tuple[float, float, float]] = []
    beam_ids: list[int] = []
    beams: list[list[int]] = []
    tri_ids: list[int] = []
    tris: list[list[int]] = []
    quad_ids: list[int] = []
    quads: list[list[int]] = []
    tet_ids: list[int] = []
    tets: list[list[int]] = []

    with open(pat_path, "r", encoding="latin1") as f:
        while True:
            line = f.readline()
            if not line:
                break
            if len(line) >= 2 and line[:2] in (" 1", "01"):
                parts = line.split()
                nid = int(parts[1])
                coord_line = f.readline()
                x = float(coord_line[0:16])
                y = float(coord_line[16:32])
                z = float(coord_line[32:48])
                f.readline()  # 跳过 Packet 01 第 3 行
                node_ids.append(nid)
                coords.append((x, y, z))
            elif len(line) >= 2 and line[:2] in (" 2", "02"):
                parts = line.split()
                eid = int(parts[1]) if len(parts) > 1 else 0
                iv = int(parts[2]) if len(parts) > 2 else 0
                f.readline()  # 跳过 Card 2
                card3 = f.readline()
                conn = [int(v) for v in card3.split()]
                if iv == 2 and len(conn) >= 2:
                    beam_ids.append(eid)
                    beams.append(conn[:2])
                elif iv == 3 and len(conn) >= 3:
                    tri_ids.append(eid)
                    tris.append(conn[:3])
                elif iv == 4 and len(conn) >= 4:
                    quad_ids.append(eid)
                    quads.append(conn[:4])
                elif iv == 5 and len(conn) >= 4:
                    tet_ids.append(eid)
                    tets.append(conn[:4])

    node_ids_arr = np.array(node_ids, dtype=np.int32)
    coords_arr = np.array(coords, dtype=np.float64).reshape((-1, 3)) if coords else np.zeros((0, 3), dtype=np.float64)
    if len(coords_arr) > 0 and np.max(np.abs(coords_arr)) < 2.0:
        coords_mm = coords_arr * 1000.0
    else:
        coords_mm = coords_arr

    return {
        "node_ids": node_ids_arr,
        "coords_mm": coords_mm,
        "beam_ids": np.array(beam_ids, dtype=np.int32),
        "beams": np.array(beams, dtype=np.int32).reshape((-1, 2)) if beams else np.zeros((0, 2), dtype=np.int32),
        "tri_ids": np.array(tri_ids, dtype=np.int32),
        "triangles": np.array(tris, dtype=np.int32).reshape((-1, 3)) if tris else np.zeros((0, 3), dtype=np.int32),
        "quad_ids": np.array(quad_ids, dtype=np.int32),
        "quads": np.array(quads, dtype=np.int32).reshape((-1, 4)) if quads else np.zeros((0, 4), dtype=np.int32),
        "tet_ids": np.array(tet_ids, dtype=np.int32),
        "tets": np.array(tets, dtype=np.int32).reshape((-1, 4)) if tets else np.zeros((0, 4), dtype=np.int32),
    }


def parse_pat_mesh(pat_path: str):
    """
    向后兼容接口：返回 (node_ids, coords_mm, triangles)。
    如需同时提取 1D 梁 / 2D 四边形 / 3D 四面体，请调用 `parse_pat_mesh_all`。
    """
    m = parse_pat_mesh_all(pat_path)
    return m["node_ids"], m["coords_mm"], m["triangles"]


def parse_xml_nodal(xml_path: str) -> dict[int, float]:
    """
    高速解析 Moldflow 单帧标量场 XML（同时兼容 NDDT `NodeData` 与 ELDT `ElementData`）。

    返回:
        dict[int, float]: {原始节点或单元 ID: 标量数值}
    """
    text = _read_xml_text(xml_path)
    pattern = re.compile(
        r'<(?:Node|Element)?Data\s+ID="(\d+)">\s*<DeptValues>\s*([^<\s]+)\s*</DeptValues>',
        re.MULTILINE,
    )
    out: dict[int, float] = {}
    for m in pattern.finditer(text):
        nid = int(m.group(1))
        try:
            val = float(m.group(2))
        except ValueError:
            val = float("nan")
        out[nid] = val
    return out


def parse_xml_vector(xml_path: str, n_comp: int = 3) -> dict[int, tuple[float, ...]]:
    """
    解析 Moldflow 单帧矢量场 XML（如 DataID 6250 翘曲三维位移 X/Y/Z）。

    返回:
        dict[int, tuple[float, ...]]: {原始节点或单元 ID: (v0, v1, ..., v_{n_comp-1})}
    """
    text = _read_xml_text(xml_path)
    pattern = re.compile(
        r'<(?:Node|Element)?Data\s+ID="(\d+)">\s*<DeptValues>([^<]+)</DeptValues>',
        re.MULTILINE,
    )
    out: dict[int, tuple[float, ...]] = {}
    for m in pattern.finditer(text):
        nid = int(m.group(1))
        parts = m.group(2).split()
        try:
            vals = tuple(float(x) for x in parts[:n_comp])
        except ValueError:
            continue
        if len(vals) == n_comp:
            out[nid] = vals
    return out


def parse_xml_transient(xml_path: str) -> tuple[np.ndarray, list[dict[int, float]]]:
    """
    解析 Moldflow 多时间步瞬态场 XML（如 1180 压力、1460/1540 温度、1490/1491 冻结层、1470 剪应力、1450 流率）。

    返回:
        (times_s, frames):
            times_s: shape=(T,), float64 时间戳数组
            frames : 长度为 T 的列表，每项为 {entity_id: value}
    """
    text = _read_xml_text(xml_path)
    blocks = text.split("<Block Index=")[1:]
    re_time = re.compile(r'<IndpVar[^>]*Value="([-+0-9.eE]+)"')
    re_pair = re.compile(r'<(?:Node|Element)?Data\s+ID="(\d+)">\s*<DeptValues>\s*([-+0-9.eE]+)')

    times: list[float] = []
    frames: list[dict[int, float]] = []
    for blk in blocks:
        mt = re_time.search(blk[:400])
        if not mt:
            continue
        t_val = float(mt.group(1))
        fmap: dict[int, float] = {}
        for mp in re_pair.finditer(blk):
            fmap[int(mp.group(1))] = float(mp.group(2))
        times.append(t_val)
        frames.append(fmap)

    return np.array(times, dtype=np.float64), frames


def align_transient_to_ids(
    entity_ids: np.ndarray,
    times_s: np.ndarray,
    frames: list[dict[int, float]],
    fill_value: float = np.nan,
) -> tuple[np.ndarray, np.ndarray]:
    """
    将多帧瞬态字典列表按 `entity_ids` 顺序对齐为二维数组 `[T, N]` (float32)。
    """
    n_t = len(frames)
    n_e = len(entity_ids)
    out = np.full((n_t, n_e), fill_value, dtype=np.float32)
    id_to_idx = {int(eid): i for i, eid in enumerate(entity_ids)}
    for t_i, fmap in enumerate(frames):
        for eid, val in fmap.items():
            idx = id_to_idx.get(int(eid))
            if idx is not None:
                out[t_i, idx] = val
    return np.asarray(times_s, dtype=np.float32), out


def parse_xml_xy_curve(xml_path: str) -> np.ndarray:
    """
    解析 Moldflow NMDT 时间-标量 XY 曲线 XML（如 1430 入口压力曲线、1150 锁模力曲线）。
    免疫 Moldflow 导出的裸 `/>` 语法问题。

    返回:
        np.ndarray, shape=(K, 2), float64: 每行为 [time_s, value]
    """
    text = _read_xml_text(xml_path)
    blocks = text.split("<Block Index=")[1:]
    re_time = re.compile(r'<IndpVar[^>]*Value="([-+0-9.eE]+)"')
    re_val = re.compile(r"<DeptValues>\s*([-+0-9.eE]+)\s*</DeptValues\s*/?>")
    pts: list[tuple[float, float]] = []
    for blk in blocks:
        mt = re_time.search(blk)
        mv = re_val.search(blk)
        if mt and mv:
            pts.append((float(mt.group(1)), float(mv.group(1))))
    if not pts:
        return np.zeros((0, 2), dtype=np.float64)
    return np.array(pts, dtype=np.float64)


def export_xml_via_studyrlt(
    sdy_path: str,
    result_id: int,
    out_xml_path: str,
    studyrlt_exe: str | None = None,
) -> str:
    """
    不打开 Synergy GUI，直接调用 `studyrlt.exe <sdy> -xml <result_id>` 离线提取结果 XML。
    """
    exe = find_moldflow_exe("studyrlt.exe", explicit_path=studyrlt_exe)
    sdy_abs = os.path.abspath(sdy_path)
    work_dir = os.path.dirname(sdy_abs)
    sdy_name = os.path.basename(sdy_abs)
    stem = os.path.splitext(sdy_name)[0]
    default_xml = os.path.join(work_dir, f"{stem}.xml")
    if os.path.exists(default_xml):
        os.remove(default_xml)

    subprocess.run(
        [exe, sdy_name, "-xml", str(int(result_id))],
        cwd=work_dir,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if not os.path.exists(default_xml) or os.path.getsize(default_xml) == 0:
        raise RuntimeError(f"studyrlt 未生成有效 XML（sdy={sdy_name}, DataID={result_id}）")

    os.makedirs(os.path.dirname(os.path.abspath(out_xml_path)), exist_ok=True)
    os.replace(default_xml, os.path.abspath(out_xml_path))
    return os.path.abspath(out_xml_path)


def find_nearest_node(node_ids: np.ndarray, coords_mm: np.ndarray, target_xyz):
    """
    在网格节点中按欧氏距离找离目标坐标 (x, y, z) 最近的真实节点。

    返回:
        (gate_node_id, actual_xyz_mm, snap_err_mm, array_idx)
    """
    target = np.asarray(target_xyz, dtype=np.float64).reshape(3)
    dists = np.linalg.norm(coords_mm - target, axis=1)
    idx = int(np.argmin(dists))
    nid = int(node_ids[idx])
    actual_xyz = tuple(round(float(v), 3) for v in coords_mm[idx])
    err = round(float(dists[idx]), 3)
    return nid, actual_xyz, err, idx


def align_fields_to_nodes(
    node_ids: np.ndarray,
    parsed_fields: dict[str, dict[int, float]],
) -> dict[str, np.ndarray]:
    """
    将多个 {entity_id: value} 字典按 `entity_ids` 顺序对齐为等长 float32 数组，缺失项保留 NaN。
    """
    n_total = len(node_ids)
    aligned: dict[str, np.ndarray] = {}
    id_to_idx = {int(nid): i for i, nid in enumerate(node_ids)}
    for name, val_map in parsed_fields.items():
        arr = np.full(n_total, np.nan, dtype=np.float32)
        for eid, val in val_map.items():
            idx = id_to_idx.get(int(eid))
            if idx is not None:
                arr[idx] = val
        aligned[name] = arr
    return aligned


def align_vector_to_nodes(
    node_ids: np.ndarray,
    vec_map: dict[int, tuple[float, ...]],
    n_comp: int = 3,
) -> np.ndarray:
    """将矢量字典 `{node_id: (vx, vy, vz)}` 按 `node_ids` 顺序对齐为 `[N, n_comp]` (float32)。"""
    out = np.full((len(node_ids), n_comp), np.nan, dtype=np.float32)
    id_to_idx = {int(nid): i for i, nid in enumerate(node_ids)}
    for eid, vals in vec_map.items():
        idx = id_to_idx.get(int(eid))
        if idx is not None:
            out[idx, : min(len(vals), n_comp)] = vals[:n_comp]
    return out


def verify_npz(
    npz_path: str,
    max_pressure_limit_mpa: float = 180.0,
    min_filled_pct: float = 99.0,
    max_ar_warn: float = 6.0,
    min_match_warn: float = 90.0,
) -> dict:
    """
    对导出的 .npz 数据包做完整性、物理一致性与质量门禁体检。

    返回字典保留全部原有键，并新增 `filled_node_pct`、`status`、`warnings` 及可选的
    `n_beams` / `n_quads` / `n_tets` / `extra_shapes` 信息。
    """
    d = np.load(npz_path)
    node_ids = d["node_ids"]
    tris = d["triangles"] if "triangles" in d else np.zeros((0, 3), dtype=np.int32)
    n_nodes = int(len(node_ids))

    res: dict = {
        "file": os.path.basename(npz_path),
        "n_nodes": n_nodes,
        "n_tris": int(len(tris)),
        "nan_counts": {},
    }
    if "beams" in d and len(d["beams"]) > 0:
        res["n_beams"] = int(len(d["beams"]))
    if "quads" in d and len(d["quads"]) > 0:
        res["n_quads"] = int(len(d["quads"]))
    if "tets" in d and len(d["tets"]) > 0:
        res["n_tets"] = int(len(d["tets"]))

    warnings: list[str] = []
    status = "OK"

    for key in ("fill_time_s", "pressure_vp_mpa", "temp_front_c"):
        if key in d:
            arr = d[key]
            res["nan_counts"][key] = int(np.isnan(arr).sum())

    if "fill_time_s" in d and n_nodes > 0:
        valid_fill = int((~np.isnan(d["fill_time_s"])).sum())
        filled_pct = round(100.0 * valid_fill / n_nodes, 2)
        res["filled_node_pct"] = filled_pct
        if filled_pct < min_filled_pct:
            status = "SHORT_SHOT"
            warnings.append(f"filled={filled_pct}%<{min_filled_pct}%")

    if "gate_node_id" in d:
        gid = int(d["gate_node_id"])
        matches = np.where(node_ids == gid)[0]
        if len(matches) > 0:
            gidx = int(matches[0])
            res["gate_node_id"] = gid
            if "fill_time_s" in d:
                res["gate_fill_time_s"] = round(float(d["fill_time_s"][gidx]), 4)
                res["max_fill_time_s"] = round(float(np.nanmax(d["fill_time_s"])), 4)
            if "pressure_vp_mpa" in d:
                max_p = float(np.nanmax(d["pressure_vp_mpa"]))
                res["gate_pressure_vp_mpa"] = round(float(d["pressure_vp_mpa"][gidx]), 3)
                res["max_pressure_vp_mpa"] = round(max_p, 3)
                if max_p > max_pressure_limit_mpa:
                    status = "OVER_PRESSURE"
                    warnings.append(f"P={max_p:.2f}MPa>{max_pressure_limit_mpa}")
    elif "pressure_vp_mpa" in d:
        max_p = float(np.nanmax(d["pressure_vp_mpa"]))
        res["max_pressure_vp_mpa"] = round(max_p, 3)
        if max_p > max_pressure_limit_mpa:
            status = "OVER_PRESSURE"
            warnings.append(f"P={max_p:.2f}MPa>{max_pressure_limit_mpa}")

    if "max_aspect_ratio" in d:
        ar = float(d["max_aspect_ratio"])
        if ar >= max_ar_warn:
            warnings.append(f"AR={ar:.3f}>={max_ar_warn}")
    if "match_ratio_pct" in d:
        mr = float(d["match_ratio_pct"])
        if mr < min_match_warn:
            warnings.append(f"Match={mr:.2f}%<{min_match_warn}%")

    extra_shapes = {}
    for k in d.files:
        if k.endswith("_transient") or k.endswith("_curve") or k == "warpage_deflection_mm":
            extra_shapes[k] = tuple(int(s) for s in d[k].shape)
    if extra_shapes:
        res["extra_shapes"] = extra_shapes

    res["status"] = status
    res["warnings"] = warnings
    return res
