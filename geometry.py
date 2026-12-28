"""
参数化三维薄板/曲面建模（CadQuery）与实验设计拉丁超立方采样（SciPy QMC）。

说明：
- `cadquery` 与 `scipy` 均为可选依赖（采用延迟导入）；未安装时不影响 `MoldflowSession`
  和离线 `.pat`/`.xml`/`.npz` 解析功能。
- 安装可选依赖：`pip install "moldflow-kit[cad]"`。
"""

from __future__ import annotations

import csv
import math
import os


_SHAPE_ALIASES = {
    "square": "square",
    "方板": "square",
    "rect": "rect",
    "长方板": "rect",
    "triangle": "triangle",
    "三角板": "triangle",
    "cyl_arc": "cyl_arc",
    "圆柱弧板": "cyl_arc",
    "dome": "dome",
    "球冠穹顶": "dome",
    "球冠": "dome",
}

_GATE_ALIASES = {
    "Center": "Center", "中心": "Center",
    "EdgeMid": "EdgeMid", "边中点": "EdgeMid",
    "Corner": "Corner", "角部": "Corner",
    "Offset": "Offset", "偏置": "Offset",
    "ShortEdge": "ShortEdge", "短边": "ShortEdge",
    "LongEdge": "LongEdge", "长边": "LongEdge",
    "Centroid": "Centroid", "质心": "Centroid",
    "Vertex": "Vertex", "顶角": "Vertex",
    "BaseMid": "BaseMid", "底边": "BaseMid",
    "ArcEnd": "ArcEnd", "弧端": "ArcEnd",
    "EdgeSide": "EdgeSide", "侧边": "EdgeSide",
    "MidRing": "MidRing", "中环": "MidRing",
    "NearRim": "NearRim", "近缘": "NearRim",
}

_GATE_ABBR = {
    "Center": "Ctr",
    "EdgeMid": "EM",
    "Corner": "Cor",
    "Offset": "Off",
    "ShortEdge": "SE",
    "LongEdge": "LE",
    "Centroid": "Cen",
    "Vertex": "Vtx",
    "BaseMid": "BM",
    "ArcEnd": "AE",
    "EdgeSide": "ES",
    "MidRing": "MR",
    "NearRim": "Rim",
}

PLAN_COLUMNS = [
    "case_id", "category", "category_zh", "sub_type", "dims", "thickness",
    "gate_tag", "target_gate_x", "target_gate_y", "target_gate_z",
    "material", "melt_temp", "mold_temp", "inj_time", "step_path",
]


def _require_cadquery():
    try:
        import cadquery as cq
    except ImportError as exc:
        raise ImportError(
            "参数化 CAD 建模需要安装可选依赖 cadquery：pip install cadquery"
        ) from exc
    return cq


def _require_qmc():
    try:
        from scipy.stats import qmc
    except ImportError as exc:
        raise ImportError(
            "拉丁超立方采样 (LHS) 需要安装可选依赖 scipy：pip install scipy"
        ) from exc
    return qmc


def make_square(L: float, t: float):
    """生成边长 L、厚度 t 的正方形薄板，中心在 (0,0,0)，Z 范围 [-t/2, +t/2]。"""
    cq = _require_cadquery()
    return cq.Workplane("XY").box(float(L), float(L), float(t))


def make_rect(L: float, W: float, t: float):
    """生成长 L（X）、宽 W（Y）、厚 t（Z）的矩形薄板，中心在 (0,0,0)。"""
    cq = _require_cadquery()
    return cq.Workplane("XY").box(float(L), float(W), float(t))


def make_triangle(pts_2d, t: float):
    """
    生成任意平面三角形薄板并自动将质心平移到 XY 原点 (0, 0)。

    返回:
        (solid, centered_pts)
    """
    cq = _require_cadquery()
    cx = sum(p[0] for p in pts_2d) / 3.0
    cy = sum(p[1] for p in pts_2d) / 3.0
    pts = [(float(p[0] - cx), float(p[1] - cy)) for p in pts_2d]
    solid = (
        cq.Workplane("XY")
        .workplane(offset=-float(t) / 2.0)
        .polyline(pts)
        .close()
        .extrude(float(t))
    )
    return solid, pts


def make_cyl_arc(arc_len: float, width: float, angle_deg: float, t: float):
    """
    生成单曲率圆柱弧板：中面顶点位于 (0,0,0)，朝 +Z 方向凸起，圆心在 (0, -R)。

    返回:
        (solid, R): 实体与中面曲率半径 R (mm)
    """
    cq = _require_cadquery()
    theta = math.radians(float(angle_deg))
    R = float(arc_len) / theta
    r_out = R + float(t) / 2.0
    r_in = R - float(t) / 2.0
    half = theta / 2.0

    p_out_l = (-r_out * math.sin(half), r_out * math.cos(half) - R)
    p_out_m = (0.0, float(t) / 2.0)
    p_out_r = (r_out * math.sin(half), r_out * math.cos(half) - R)

    p_in_r = (r_in * math.sin(half), r_in * math.cos(half) - R)
    p_in_m = (0.0, -float(t) / 2.0)
    p_in_l = (-r_in * math.sin(half), r_in * math.cos(half) - R)

    solid = (
        cq.Workplane("XZ")
        .moveTo(*p_out_l)
        .threePointArc(p_out_m, p_out_r)
        .lineTo(*p_in_r)
        .threePointArc(p_in_m, p_in_l)
        .close()
        .extrude(float(width) / 2.0, both=True)
    )
    return solid, R


def cyl_surface_pt(R: float, t: float, s_arc: float, y: float) -> tuple[float, float, float]:
    """计算圆柱弧板外表面 (+Z 侧) 沿中面弧长偏移 `s_arc`、母线坐标 `y` 处的三维坐标。"""
    ang = float(s_arc) / float(R)
    r_out = float(R) + float(t) / 2.0
    return (r_out * math.sin(ang), float(y), r_out * math.cos(ang) - float(R))


def make_spherical_dome(radius_proj: float, arch_h: float, t: float):
    """
    生成双曲率球冠穹顶：投影半径 `radius_proj`，拱高 `arch_h`，壁厚 `t`。
    中面顶点位于 (0,0,0)，球心位于 (0,0,-R)。

    返回:
        (solid, R): 实体与中面球半径 R (mm)
    """
    cq = _require_cadquery()
    rp = float(radius_proj)
    h = float(arch_h)
    thick = float(t)
    R = (rp ** 2 + h ** 2) / (2.0 * h)
    half_angle = math.asin(rp / R)
    r_out = R + thick / 2.0
    r_in = R - thick / 2.0

    p_out_top = (0.0, thick / 2.0)
    p_out_mid = (r_out * math.sin(half_angle / 2.0), r_out * math.cos(half_angle / 2.0) - R)
    p_out_rim = (r_out * math.sin(half_angle), r_out * math.cos(half_angle) - R)

    p_in_rim = (r_in * math.sin(half_angle), r_in * math.cos(half_angle) - R)
    p_in_mid = (r_in * math.sin(half_angle / 2.0), r_in * math.cos(half_angle / 2.0) - R)
    p_in_top = (0.0, -thick / 2.0)

    solid = (
        cq.Workplane("XZ")
        .moveTo(*p_out_top)
        .threePointArc(p_out_mid, p_out_rim)
        .lineTo(*p_in_rim)
        .threePointArc(p_in_mid, p_in_top)
        .close()
        .revolve(360.0, (0, 0, 0), (0, 1, 0))
    )
    return solid, R


def export_step(solid, step_path: str) -> str:
    """将 CadQuery 实体导出为 STEP 文件并自动创建父目录。"""
    cq = _require_cadquery()
    abs_path = os.path.abspath(step_path)
    os.makedirs(os.path.dirname(abs_path), exist_ok=True)
    cq.exporters.export(solid, abs_path)
    return abs_path


def sample_lhs(
    bounds: dict[str, tuple[float, float]],
    n_samples: int,
    seed: int = 2026,
    decimals: dict[str, int] | None = None,
) -> list[dict[str, float]]:
    """
    在任意维度命名参数空间执行拉丁超立方采样 (LHS)。

    示例:
        sample_lhs(
            {"melt_temp": (200, 240), "mold_temp": (30, 60), "inj_time": (0.5, 2.0)},
            n_samples=12,
            seed=2026,
            decimals={"melt_temp": 1, "mold_temp": 1, "inj_time": 2},
        )
    """
    if not bounds:
        raise ValueError("bounds 不能为空")
    if n_samples <= 0:
        raise ValueError("n_samples 必须为正整数")

    qmc = _require_qmc()
    keys = list(bounds.keys())
    l_bounds = [float(bounds[k][0]) for k in keys]
    u_bounds = [float(bounds[k][1]) for k in keys]

    sampler = qmc.LatinHypercube(d=len(keys), seed=seed)
    unit = sampler.random(n=int(n_samples))
    scaled = qmc.scale(unit, l_bounds, u_bounds)

    results: list[dict[str, float]] = []
    for row in scaled:
        item: dict[str, float] = {}
        for j, k in enumerate(keys):
            val = float(row[j])
            if decimals and k in decimals:
                val = round(val, int(decimals[k]))
            item[k] = val
        results.append(item)
    return results


def _norm_gate_tag(gate_tag: str) -> str:
    tag = _GATE_ALIASES.get(gate_tag, gate_tag)
    if tag not in _GATE_ABBR:
        raise ValueError(f"未知浇口位置标签: {gate_tag}")
    return tag


def dome_surface_pt(R: float, t: float, r_xy: float, phi_rad: float) -> tuple[float, float, float]:
    """计算球冠穹顶外表面 (+Z 侧) 水平半径 `r_xy`、方位角 `phi_rad` 处的三维坐标 (mm)。"""
    r_out = float(R) + float(t) / 2.0
    x = float(r_xy) * math.cos(float(phi_rad))
    y = float(r_xy) * math.sin(float(phi_rad))
    z = math.sqrt(max(1e-6, r_out * r_out - float(r_xy) * float(r_xy))) - float(R)
    return (round(x, 2), round(y, 2), round(z, 2))


def gate_on_square(L: float, t: float, gate_tag: str, u: float = 0.0, v: float = 0.0) -> tuple[float, float, float]:
    """计算方板上表面目标浇口坐标（支持 Center/中心, EdgeMid/边中点, Corner/角部, Offset/偏置）。"""
    tag = _norm_gate_tag(gate_tag)
    z = round(float(t) / 2.0, 3)
    margin_e = max(10.0, 0.08 * float(L))
    margin_c = max(12.0, 0.10 * float(L))
    if tag == "Center":
        return (0.0, 0.0, z)
    if tag == "EdgeMid":
        return (round(-(float(L) / 2.0 - margin_e), 2), 0.0, z)
    if tag == "Corner":
        return (round(-(float(L) / 2.0 - margin_c), 2), round(-(float(L) / 2.0 - margin_c), 2), z)
    if tag == "Offset":
        lim = max(10.0, float(L) / 2.0 - 14.0)
        return (round(float(u) * lim, 2), round(float(v) * lim, 2), z)
    raise ValueError(f"方板不支持浇口类型: {gate_tag}")


def gate_on_rect(L: float, W: float, t: float, gate_tag: str, u: float = 0.0, v: float = 0.0) -> tuple[float, float, float]:
    """计算长方板上表面目标浇口坐标（支持 Center/中心, ShortEdge/短边, LongEdge/长边, Corner/角部, Offset/偏置）。"""
    tag = _norm_gate_tag(gate_tag)
    z = round(float(t) / 2.0, 3)
    if tag == "Center":
        return (0.0, 0.0, z)
    if tag == "ShortEdge":
        return (round(-(float(L) / 2.0 - 10.0), 2), 0.0, z)
    if tag == "LongEdge":
        return (0.0, round(-(float(W) / 2.0 - 10.0), 2), z)
    if tag == "Corner":
        return (round(-(float(L) / 2.0 - 12.0), 2), round(-(float(W) / 2.0 - 12.0), 2), z)
    if tag == "Offset":
        return (
            round(float(u) * max(10.0, float(L) / 2.0 - 14.0), 2),
            round(float(v) * max(8.0, float(W) / 2.0 - 12.0), 2),
            z,
        )
    raise ValueError(f"长方板不支持浇口类型: {gate_tag}")


def gate_on_triangle(pts, t: float, gate_tag: str, w0: float = 0.25, w1: float = 0.35) -> tuple[float, float, float]:
    """计算已质心居中三角板上表面目标浇口坐标（支持 Centroid/质心, Vertex/顶角, BaseMid/底边, Offset/偏置）。"""
    tag = _norm_gate_tag(gate_tag)
    z = round(float(t) / 2.0, 3)
    if tag == "Centroid":
        return (0.0, 0.0, z)
    if tag == "Vertex":
        vx, vy = pts[2]
        return (round(vx * 0.70, 2), round(vy * 0.70, 2), z)
    if tag == "BaseMid":
        mx = (pts[0][0] + pts[1][0]) / 2.0
        my = (pts[0][1] + pts[1][1]) / 2.0
        return (round(mx * 0.78, 2), round(my * 0.78, 2), z)
    if tag == "Offset":
        ww0 = float(w0)
        ww1 = min(float(w1), 0.82 - ww0)
        ww2 = 1.0 - ww0 - ww1
        if ww1 < 0.18 or ww2 < 0.18:
            ww0, ww1, ww2 = 0.25, 0.35, 0.40
        gx = ww0 * pts[0][0] + ww1 * pts[1][0] + ww2 * pts[2][0]
        gy = ww0 * pts[0][1] + ww1 * pts[1][1] + ww2 * pts[2][1]
        return (round(gx, 2), round(gy, 2), z)
    raise ValueError(f"三角板不支持浇口类型: {gate_tag}")


def gate_on_cyl_arc(arc_len: float, width: float, R: float, t: float, gate_tag: str, u: float = 0.0, v: float = 0.0) -> tuple[float, float, float]:
    """计算圆柱弧板外表面目标浇口坐标（支持 Center/中心, ArcEnd/弧端, EdgeSide/侧边, Offset/偏置）。"""
    tag = _norm_gate_tag(gate_tag)
    if tag == "Center":
        s_arc, y_pos = 0.0, 0.0
    elif tag == "ArcEnd":
        s_arc, y_pos = -(float(arc_len) / 2.0 - 12.0), 0.0
    elif tag == "EdgeSide":
        s_arc, y_pos = 0.0, -(float(width) / 2.0 - 12.0)
    elif tag == "Offset":
        s_arc = float(u) * max(10.0, float(arc_len) / 2.0 - 15.0)
        y_pos = float(v) * max(10.0, float(width) / 2.0 - 15.0)
    else:
        raise ValueError(f"圆柱弧板不支持浇口类型: {gate_tag}")
    return tuple(round(val, 2) for val in cyl_surface_pt(R, t, s_arc, y_pos))


def gate_on_dome(r_proj: float, R: float, t: float, gate_tag: str, r_frac: float = 0.5, phi: float = 0.0) -> tuple[float, float, float]:
    """计算球冠穹顶外表面目标浇口坐标（支持 Center/中心, MidRing/中环, NearRim/近缘, Offset/偏置）。"""
    tag = _norm_gate_tag(gate_tag)
    if tag == "Center":
        return (0.0, 0.0, round(float(t) / 2.0, 3))
    if tag == "MidRing":
        return dome_surface_pt(R, t, 0.45 * float(r_proj), phi)
    if tag == "NearRim":
        return dome_surface_pt(R, t, max(15.0, float(r_proj) - 12.0), phi)
    if tag == "Offset":
        r_xy = min(float(r_proj) - 14.0, max(12.0, float(r_frac) * float(r_proj)))
        return dome_surface_pt(R, t, r_xy, phi)
    raise ValueError(f"球冠穹顶不支持浇口类型: {gate_tag}")


def _center_tri_pts_2d(pts_2d):
    cx = sum(p[0] for p in pts_2d) / 3.0
    cy = sum(p[1] for p in pts_2d) / 3.0
    return [(float(p[0] - cx), float(p[1] - cy)) for p in pts_2d]


def _expand_gate_sequence(gates_spec, n_samples: int) -> list[str]:
    if isinstance(gates_spec, list):
        seq = [_norm_gate_tag(g) for g in gates_spec]
    else:
        raise ValueError("gates 需为列表或通过 (标签, 数量) 列表展开")
    if len(seq) != n_samples:
        raise ValueError(f"浇口序列长度 {len(seq)} 与样本数 {n_samples} 不一致")
    return seq


def _normalize_category_spec(spec: dict) -> dict:
    """将中英文分类配置字典统一标准化为内部键。"""
    def _pick(*keys, default=None):
        for k in keys:
            if k in spec:
                return spec[k]
        return default

    raw_shape = _pick("shape", "形状")
    shape = _SHAPE_ALIASES.get(str(raw_shape), str(raw_shape))
    if shape not in ("square", "rect", "triangle", "cyl_arc", "dome"):
        raise ValueError(f"不支持的几何形状: {raw_shape}")

    return {
        "shape": shape,
        "category": _pick("category", "分类目录"),
        "category_zh": _pick("category_zh", "中文名"),
        "n_samples": int(_pick("n_samples", "样本数")),
        "seed": int(_pick("seed", "随机种子", default=2026)),
        "geom_bounds": _pick("geom_bounds", "几何范围"),
        "gates": _expand_gate_sequence(_pick("gates", "浇口分布"), int(_pick("n_samples", "样本数"))),
        "std_geom": _pick("std_geom", "标准尺寸", default={}),
        "sub_types": _pick("sub_types", "子类型分布"),
        "decimals": _pick("decimals", "小数位"),
    }


def _default_decimals(shape: str) -> dict[str, int]:
    common = {"melt_temp": 1, "mold_temp": 1, "inj_time": 2, "t": 2}
    if shape == "square":
        return {"L": 1, "u": 3, "v": 3, **common}
    if shape == "rect":
        return {"L": 1, "ar": 2, "u": 3, "v": 3, **common}
    if shape == "triangle":
        return {"a": 1, "b": 1, "w0": 3, "w1": 3, **common}
    if shape == "cyl_arc":
        return {"arc_len": 1, "width": 1, "angle_deg": 1, "u": 3, "v": 3, **common}
    return {"r_proj": 1, "h_ratio": 3, "r_frac": 3, "phi": 3, **common}


def _write_csv(path: str, rows: list[dict], fieldnames: list[str]) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)


def build_thin_plate_dataset(
    out_dir: str,
    categories: list[dict],
    process_bounds: dict[str, tuple[float, float]],
    std_process: dict[str, float],
    material: str = "Generic PP : Generic Default",
    export_cad: bool = True,
    write_csv: bool = True,
) -> list[dict]:
    """
    声明式批量生成多分类薄板注塑 DoE 清单与参数化 STEP 文件。

    每类 `categories` 元素支持英文或中文键名：
      shape/形状, category/分类目录, category_zh/中文名, n_samples/样本数,
      seed/随机种子, geom_bounds/几何范围, gates/浇口分布, std_geom/标准尺寸,
      sub_types/子类型分布（三角板专用）。
    """
    abs_root = os.path.abspath(out_dir)
    cad_root = os.path.join(abs_root, "cad")
    plan_path = os.path.join(abs_root, "manifest_plan.csv")
    if write_csv or export_cad:
        os.makedirs(cad_root, exist_ok=True)

    all_rows: list[dict] = []
    seen_cats: list[str] = []

    for raw_spec in categories:
        cfg = _normalize_category_spec(raw_spec)
        shape = cfg["shape"]
        cat = cfg["category"]
        cat_zh = cfg["category_zh"]
        n = cfg["n_samples"]
        gates = cfg["gates"]
        std_g = cfg["std_geom"]
        seen_cats.append(cat)

        bounds = {**cfg["geom_bounds"], **process_bounds}
        dec = cfg["decimals"] or _default_decimals(shape)
        samples = sample_lhs(bounds, n_samples=n, seed=cfg["seed"], decimals=dec)
        start_idx = len(all_rows) + 1

        for idx, s in enumerate(samples):
            seq_no = start_idx + idx
            gtag = gates[idx]
            proc = std_process if idx == 0 else s
            solid = None

            if shape == "square":
                L = float(std_g.get("L", 150.0)) if idx == 0 else s["L"]
                t = float(std_g.get("t", 2.0)) if idx == 0 else s["t"]
                gxyz = gate_on_square(L, t, gtag, u=s.get("u", 0.0), v=s.get("v", 0.0))
                if export_cad:
                    solid = make_square(L, t)
                sub_type = "square"
                dims = f"{L}x{L}"
                cid = f"sq_c{seq_no:03d}_L{int(round(L))}_t{int(round(t * 10)):02d}_g{_GATE_ABBR[gtag]}"

            elif shape == "rect":
                if idx == 0:
                    L = float(std_g.get("L", 180.0))
                    W = float(std_g.get("W", 60.0))
                    t = float(std_g.get("t", 2.0))
                else:
                    L = s["L"]
                    W = round(max(50.0, L / s["ar"]), 1)
                    t = s["t"]
                gxyz = gate_on_rect(L, W, t, gtag, u=s.get("u", 0.0), v=s.get("v", 0.0))
                if export_cad:
                    solid = make_rect(L, W, t)
                sub_type = f"rect_ar{round(L / W, 1)}"
                dims = f"{L}x{W}"
                cid = f"rect_c{seq_no:03d}_{int(round(L))}x{int(round(W))}_t{int(round(t * 10)):02d}_g{_GATE_ABBR[gtag]}"

            elif shape == "triangle":
                sub_list = cfg["sub_types"] or (["eq"] * n)
                sub = sub_list[idx]
                a = float(std_g.get("a", 150.0)) if idx == 0 else s["a"]
                b = float(std_g.get("b", 130.0)) if idx == 0 else s["b"]
                t = float(std_g.get("t", 2.0)) if idx == 0 else s["t"]
                if sub == "eq":
                    h_eq = a * math.sqrt(3.0) / 2.0
                    raw_pts = [(-a / 2.0, 0.0), (a / 2.0, 0.0), (0.0, h_eq)]
                    dims = f"eq{a}"
                elif sub == "rt":
                    raw_pts = [(0.0, 0.0), (a, 0.0), (0.0, b)]
                    dims = f"rt{a}x{b}"
                else:
                    raw_pts = [(-a / 2.0, 0.0), (a / 2.0, 0.0), (0.0, b)]
                    dims = f"iso{a}x{b}"
                if export_cad:
                    solid, pts = make_triangle(raw_pts, t)
                else:
                    pts = _center_tri_pts_2d(raw_pts)
                gxyz = gate_on_triangle(pts, t, gtag, w0=s.get("w0", 0.25), w1=s.get("w1", 0.35))
                sub_type = f"tri_{sub}"
                cid = f"tri_c{seq_no:03d}_{sub}{int(round(a))}_t{int(round(t * 10)):02d}_g{_GATE_ABBR[gtag]}"

            elif shape == "cyl_arc":
                if idx == 0:
                    arc_len = float(std_g.get("arc_len", 150.0))
                    width = float(std_g.get("width", 100.0))
                    angle_deg = float(std_g.get("angle_deg", 60.0))
                    t = float(std_g.get("t", 2.0))
                else:
                    arc_len, width, angle_deg, t = s["arc_len"], s["width"], s["angle_deg"], s["t"]
                if export_cad:
                    solid, R = make_cyl_arc(arc_len, width, angle_deg, t)
                else:
                    R = float(arc_len) / math.radians(float(angle_deg))
                gxyz = gate_on_cyl_arc(arc_len, width, R, t, gtag, u=s.get("u", 0.0), v=s.get("v", 0.0))
                sub_type = "cyl_arc"
                dims = f"arc{arc_len}x{width}_a{angle_deg}"
                cid = f"cyl_c{seq_no:03d}_a{int(round(angle_deg))}_t{int(round(t * 10)):02d}_g{_GATE_ABBR[gtag]}"

            else:  # dome
                if idx == 0:
                    r_proj = float(std_g.get("r_proj", 75.0))
                    arch_h = float(std_g.get("arch_h", 20.0))
                    t = float(std_g.get("t", 2.0))
                else:
                    r_proj = s["r_proj"]
                    arch_h = round(r_proj * s["h_ratio"], 1)
                    t = s["t"]
                if export_cad:
                    solid, R = make_spherical_dome(r_proj, arch_h, t)
                else:
                    R = (float(r_proj) ** 2 + float(arch_h) ** 2) / (2.0 * float(arch_h))
                gxyz = gate_on_dome(r_proj, R, t, gtag, r_frac=s.get("r_frac", 0.5), phi=s.get("phi", 0.0))
                sub_type = "spherical_dome"
                dims = f"dome_r{r_proj}_h{arch_h}"
                cid = f"dome_c{seq_no:03d}_r{int(round(r_proj))}h{int(round(arch_h))}_t{int(round(t * 10)):02d}_g{_GATE_ABBR[gtag]}"

            step_path = os.path.join(cad_root, cat, f"{cid}.step")
            if export_cad and solid is not None:
                export_step(solid, step_path)

            all_rows.append({
                "case_id": cid,
                "category": cat,
                "category_zh": cat_zh,
                "sub_type": sub_type,
                "dims": dims,
                "thickness": t,
                "gate_tag": gtag,
                "target_gate_x": gxyz[0],
                "target_gate_y": gxyz[1],
                "target_gate_z": gxyz[2],
                "material": material,
                "melt_temp": proc["melt_temp"],
                "mold_temp": proc["mold_temp"],
                "inj_time": proc["inj_time"],
                "step_path": step_path,
            })

    # 校验 case_id 唯一性与纯 ASCII
    ids = [r["case_id"] for r in all_rows]
    if len(ids) != len(set(ids)):
        raise ValueError("存在重复的 case_id！")
    for r in all_rows:
        if not r["case_id"].isascii():
            raise ValueError(f"case_id 含非 ASCII 字符: {r['case_id']}")
        if not r["step_path"].isascii():
            raise ValueError(f"step_path 含非 ASCII 字符: {r['step_path']}")
        if export_cad and not os.path.isfile(r["step_path"]):
            raise FileNotFoundError(f"STEP 文件缺失: {r['step_path']}")

    if write_csv:
        _write_csv(plan_path, all_rows, PLAN_COLUMNS)
        for cat in seen_cats:
            cat_rows = [r for r in all_rows if r["category"] == cat]
            _write_csv(os.path.join(cad_root, cat, "category_plan.csv"), cat_rows, PLAN_COLUMNS)

    return all_rows
