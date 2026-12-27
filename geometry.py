"""
参数化三维薄板/曲面建模（CadQuery）与实验设计拉丁超立方采样（SciPy QMC）。

说明：
- `cadquery` 与 `scipy` 均为可选依赖（采用延迟导入）；未安装时不影响 `MoldflowSession`
  和离线 `.pat`/`.xml`/`.npz` 解析功能。
- 安装可选依赖：`pip install "moldflow-kit[cad]"`。
"""

from __future__ import annotations

import math
import os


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
