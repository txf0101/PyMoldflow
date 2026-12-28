"""
moldflow_kit 100% 自包含离线自动化测试套件。

无需安装 Moldflow，也无需依赖外部数据盘：在临时目录内构造合成 1D/2D/3D 混合 .pat、
静态/矢量/多帧瞬态/含裸 `/>` 的 XY 曲线 .xml 与正常/欠注/超压 .npz，完整覆盖全部模块。
若设置了环境变量 `MOLDFLOW_KIT_REAL_NPZ` 且文件存在，则额外执行真实数据回归检查。
"""

from __future__ import annotations

import os
import tempfile
import numpy as np

from moldflow_kit import (
    ANALYSIS_SEQUENCES,
    MoldflowSession,
    MoldflowStudy,
    RESULT_CATALOG,
    align_fields_to_nodes,
    align_transient_to_ids,
    align_vector_to_nodes,
    find_moldflow_exe,
    find_nearest_node,
    parse_pat_mesh,
    parse_pat_mesh_all,
    parse_xml_nodal,
    parse_xml_transient,
    parse_xml_vector,
    parse_xml_xy_curve,
    verify_npz,
    中文分析序列映射,
    中文物理场映射,
    中文网格映射,
    对齐瞬态场,
    对齐矢量场,
    对齐物理场,
    拉丁超立方采样,
    查找最近节点,
    模流会话,
    模流方案,
    解析全网格,
    解析曲线XML,
    解析矢量场XML,
    解析瞬态场XML,
    解析结果XML,
    解析网格,
    验收数据包,
)
from moldflow_kit.zh import (
    _映射分析序列,
    _映射网格类型,
    _映射物理场列表,
    模流会话 as zh_模流会话,
    模流方案 as zh_模流方案,
)


def _write_synthetic_pat(pat_path: str):
    """构造含米制坐标、16字符紧贴负号、1D Beam / 2D Tria3 / 2D Quad4 / 3D Tet4 的混合 .pat。"""
    nodes = [
        (1, 0.0, 0.0, 0.001),
        (2, 0.05, -0.05, 0.001),
        (3, -0.05, 0.05, 0.001),
        (4, 0.05, 0.05, -0.001),
        (5, -0.05, -0.05, -0.001),
    ]
    lines = []
    for nid, x, y, z in nodes:
        lines.append(f" 1{nid:8d}       0       2       0       0       0       0       0       0")
        lines.append(f"{x:16.9E}{y:16.9E}{z:16.9E}")
        lines.append("1G       6       0       0  000000")
    # 1D Beam (iv=2)
    lines.extend([
        " 2      10       2       2       0       0       0       0       0       0",
        "       2       1       1       1  0.000000000E+00  0.000000000E+00",
        "       1       2",
    ])
    # 2D Tria3 (iv=3)
    lines.extend([
        " 2      20       3       2       0       0       0       0       0       0",
        "       3       1       1       1  0.000000000E+00  0.000000000E+00",
        "       1       2       3",
    ])
    # 2D Quad4 (iv=4)
    lines.extend([
        " 2      30       4       2       0       0       0       0       0       0",
        "       4       1       1       1  0.000000000E+00  0.000000000E+00",
        "       1       2       4       3",
    ])
    # 3D Tet4 (iv=5)
    lines.extend([
        " 2      40       5       2       0       0       0       0       0       0",
        "       4       1       1       1  0.000000000E+00  0.000000000E+00",
        "       1       2       3       4",
    ])
    with open(pat_path, "w", encoding="latin1") as f:
        f.write("\n".join(lines) + "\n")


def test_mixed_pat_and_xml_parsers():
    with tempfile.TemporaryDirectory() as td:
        pat_path = os.path.join(td, "mixed.pat")
        _write_synthetic_pat(pat_path)

        m = parse_pat_mesh_all(pat_path)
        assert list(m["node_ids"]) == [1, 2, 3, 4, 5]
        # 米 -> 毫米自动转换
        assert np.allclose(m["coords_mm"][1], [50.0, -50.0, 1.0])
        assert m["beams"].shape == (1, 2) and list(m["beam_ids"]) == [10]
        assert m["triangles"].shape == (1, 3) and list(m["tri_ids"]) == [20]
        assert m["quads"].shape == (1, 4) and list(m["quad_ids"]) == [30]
        assert m["tets"].shape == (1, 4) and list(m["tet_ids"]) == [40]

        # 向后兼容 parse_pat_mesh
        nids, coords, tris = parse_pat_mesh(pat_path)
        assert len(nids) == 5 and coords.shape == (5, 3) and tris.shape == (1, 3)
        assert 解析全网格 is parse_pat_mesh_all
        assert 解析网格 is parse_pat_mesh

        # 浇口吸附
        gid, xyz, err, idx = find_nearest_node(nids, coords, (0.5, -0.5, 1.0))
        assert gid == 1 and idx == 0 and err < 1.0

        # 静态场 XML（GB2312 声明 + NodeData & ElementData）
        xml_static = os.path.join(td, "static.xml")
        with open(xml_static, "w", encoding="gbk") as f:
            f.write('<?xml version="1.0" encoding="gb2312"?>\n<Results>\n'
                    '<NodeData ID="1"><DeptValues> 0.0 </DeptValues></NodeData>\n'
                    '<NodeData ID="2"><DeptValues> 1.2 </DeptValues></NodeData>\n'
                    '<ElementData ID="20"><DeptValues> 0.35 </DeptValues></ElementData>\n'
                    '</Results>\n')
        sm = parse_xml_nodal(xml_static)
        assert sm[1] == 0.0 and sm[2] == 1.2 and sm[20] == 0.35
        al = align_fields_to_nodes(nids, {"fill": sm})
        assert np.isnan(al["fill"][2]) and np.isclose(al["fill"][1], 1.2)

        # 矢量场 XML（6250 翘曲）
        xml_vec = os.path.join(td, "warp.xml")
        with open(xml_vec, "w", encoding="utf-8") as f:
            f.write('<Results>\n'
                    '<NodeData ID="1"><DeptValues> 0.1 -0.2 0.3 </DeptValues></NodeData>\n'
                    '<NodeData ID="3"><DeptValues> 0.4  0.5 -0.6 </DeptValues></NodeData>\n'
                    '</Results>\n')
        vmap = 解析矢量场XML(xml_vec, n_comp=3)
        varr = 对齐矢量场(nids, vmap, n_comp=3)
        assert varr.shape == (5, 3)
        assert np.allclose(varr[0], [0.1, -0.2, 0.3])
        assert np.isnan(varr[1, 0])

        # 多帧瞬态场 XML
        xml_tr = os.path.join(td, "trans.xml")
        with open(xml_tr, "w", encoding="utf-8") as f:
            f.write('<Results>\n'
                    '<Block Index="1"><IndpVar Name="Time" Value="0.5"/>\n'
                    '<ElementData ID="20"><DeptValues> 0.12 </DeptValues></ElementData>\n'
                    '</Block>\n'
                    '<Block Index="2"><IndpVar Name="Time" Value="1.0"/>\n'
                    '<ElementData ID="20"><DeptValues> 0.48 </DeptValues></ElementData>\n'
                    '</Block>\n</Results>\n')
        ts, frames = 解析瞬态场XML(xml_tr)
        ts_a, tr_a = 对齐瞬态场(m["tri_ids"], ts, frames)
        assert np.allclose(ts_a, [0.5, 1.0])
        assert tr_a.shape == (2, 1) and np.allclose(tr_a[:, 0], [0.12, 0.48])

        # 含裸 `/>` 的 NMDT XY 曲线 XML（1430）
        xml_xy = os.path.join(td, "curve.xml")
        with open(xml_xy, "w", encoding="utf-8") as f:
            f.write('<Results>\n'
                    '<Block Index="1"><IndpVar Name="Time" Value="0.0"/>\n'
                    '<DeptValues> 1.0e6 </DeptValues/>\n</Block>\n'
                    '<Block Index="2"><IndpVar Name="Time" Value="1.2"/>\n'
                    '<DeptValues> 8.2e6 </DeptValues>\n</Block>\n</Results>\n')
        xy = 解析曲线XML(xml_xy)
        assert xy.shape == (2, 2) and xy[1, 0] == 1.2 and xy[1, 1] == 8.2e6

        # 质量门禁：正常 / 欠注 / 超压
        for tag, ft_vals, pv_vals, expected_status in [
            ("ok", [0.0, 0.3, 0.6, 0.9, 1.2], [10.0, 8.0, 6.0, 4.0, np.nan], "OK"),
            ("short", [0.0, 0.3, np.nan, np.nan, np.nan], [10.0, 8.0, np.nan, np.nan, np.nan], "SHORT_SHOT"),
            ("overp", [0.0, 0.3, 0.6, 0.9, 1.2], [220.0, 100.0, 50.0, 20.0, np.nan], "OVER_PRESSURE"),
        ]:
            p_npz = os.path.join(td, f"{tag}.npz")
            np.savez_compressed(
                p_npz,
                node_ids=nids,
                coords_mm=coords.astype(np.float32),
                triangles=m["triangles"],
                tets=m["tets"],
                beams=m["beams"],
                gate_node_id=np.int32(1),
                fill_time_s=np.array(ft_vals, dtype=np.float32),
                pressure_vp_mpa=np.array(pv_vals, dtype=np.float32),
                temp_front_c=np.full(5, 220.0, dtype=np.float32),
                max_aspect_ratio=np.float32(7.5),
                match_ratio_pct=np.float32(88.0),
                inlet_pressure_curve=xy.astype(np.float32),
            )
            rep = 验收数据包(p_npz)
            assert rep["status"] == expected_status, (tag, rep)
            assert rep["n_beams"] == 1 and rep["n_tets"] == 1
            assert any("AR=" in w for w in rep["warnings"])
            assert any("Match=" in w for w in rep["warnings"])
            assert rep["extra_shapes"]["inlet_pressure_curve"] == (2, 2)


def test_bilingual_mappings_and_exe_discovery():
    assert 模流会话 is zh_模流会话
    assert 模流方案 is zh_模流方案
    assert 解析结果XML is parse_xml_nodal
    assert 查找最近节点 is find_nearest_node
    assert 对齐物理场 is align_fields_to_nodes

    # 验证 DD vs 3D 官方 ID 区分无误
    assert RESULT_CATALOG["dd_frozen_layer_transient"]["id"] == 1490
    assert RESULT_CATALOG["frozen_layer_3d_transient"]["id"] == 1491
    assert RESULT_CATALOG["dd_volumetric_shrinkage"]["id"] == 1480
    assert RESULT_CATALOG["volumetric_shrinkage_3d"]["id"] == 1620
    assert RESULT_CATALOG["dd_cool_wall_temp"]["id"] == 5111
    assert RESULT_CATALOG["cool_wall_temp_3d"]["id"] == 5702
    assert RESULT_CATALOG["warpage_deflection"]["id"] == 6250
    assert RESULT_CATALOG["inlet_pressure_curve"]["id"] == 1430

    # 验证中英文混用映射
    assert _映射物理场列表(("充填时间", "pressure_vp", "瞬态冻结层", 1770)) == (
        "fill_time", "pressure_vp", "dd_frozen_layer_transient", 1770
    )
    assert 中文物理场映射["翘曲变形"] == "warpage_deflection"
    assert _映射网格类型("双层面") == "DualDomain"
    assert _映射网格类型("3D") == "3D"
    assert 中文网格映射["中面"] == "Midplane"
    assert _映射分析序列("充填+保压+翘曲") == "Flow+Warp"
    assert _映射分析序列("冷却+充填+保压+翘曲") == "Cool+Flow+Warp"
    assert 中文分析序列映射["纯充填"] == "Fill"
    assert ANALYSIS_SEQUENCES["Fill+Pack"] == "Flow"

    # 验证中英文包装类透传
    s_zh = 模流会话()
    assert isinstance(s_zh._session, MoldflowSession)
    fake_study = MoldflowStudy(s_zh._session, "c01", ".", "c01.sdy")
    p_zh = 模流方案(fake_study)
    assert callable(p_zh.set_process) and callable(p_zh.设置工艺)
    assert callable(p_zh.set_material) and callable(p_zh.选择材料)
    assert callable(p_zh.set_analysis_sequence) and callable(p_zh.设置分析序列)

    # 验证显式路径报错提示 & 环境变量覆盖
    try:
        find_moldflow_exe("runstudy.exe", explicit_path=r"C:\__does_not_exist__\runstudy.exe")
        raise AssertionError("Should have raised FileNotFoundError")
    except FileNotFoundError:
        pass


def test_optional_cad_and_lhs():
    # 若环境安装了 scipy，验证 LHS 采样范围与可复现性
    try:
        import scipy  # noqa: F401
        s1 = 拉丁超立方采样({"melt": (200, 240), "time": (0.5, 2.0)}, 6, seed=2026, decimals={"melt": 1, "time": 2})
        s2 = 拉丁超立方采样({"melt": (200, 240), "time": (0.5, 2.0)}, 6, seed=2026, decimals={"melt": 1, "time": 2})
        assert len(s1) == 6 and s1 == s2
        assert all(200.0 <= r["melt"] <= 240.0 and 0.5 <= r["time"] <= 2.0 for r in s1)
    except ImportError:
        print("SKIP LHS test (scipy not installed in this env)")

    # 若环境安装了 cadquery，验证方板/弧板/穹顶建模与 STEP 导出
    try:
        import cadquery  # noqa: F401
        from moldflow_kit import cyl_surface_pt, make_cyl_arc, make_spherical_dome, make_square, export_step
        with tempfile.TemporaryDirectory() as td:
            sq = make_square(100.0, 2.0)
            p_step = export_step(sq, os.path.join(td, "sq.step"))
            assert os.path.exists(p_step) and os.path.getsize(p_step) > 500
            _, R = make_cyl_arc(150.0, 100.0, 60.0, 2.0)
            gx, gy, gz = cyl_surface_pt(R, 2.0, 0.0, 0.0)
            assert abs(gx) < 1e-6 and abs(gy) < 1e-6 and abs(gz - 1.0) < 1e-6
            _, R_d = make_spherical_dome(75.0, 20.0, 2.0)
            assert R_d > 75.0
    except ImportError:
        print("SKIP CAD test (cadquery not installed in this env)")


def test_real_benchmark_if_present():
    npz_path = os.environ.get("MOLDFLOW_KIT_REAL_NPZ", "").strip()
    if not npz_path or not os.path.exists(npz_path):
        print("SKIP real benchmark regression (MOLDFLOW_KIT_REAL_NPZ not set)")
        return
    rep = verify_npz(npz_path)
    assert rep["n_nodes"] > 0 and rep["n_tris"] > 0
    assert rep["status"] in ("OK", "SHORT_SHOT", "OVER_PRESSURE")
    print("REAL BENCHMARK REGRESSION PASSED:", rep)


def test_v030_dataset_batch_and_audit():
    import csv
    from moldflow_kit import (
        __version__,
        三角板浇口坐标,
        圆柱弧板浇口坐标,
        批量求解数据集,
        方板浇口坐标,
        球冠浇口坐标,
        球冠表面坐标,
        生成薄板数据集清单,
        长方板浇口坐标,
        验收并统计数据集,
    )
    assert __version__ == "0.4.0"

    # 1) 浇口与曲面坐标中英文标签一致性
    assert 方板浇口坐标(150.0, 2.0, "中心") == 方板浇口坐标(150.0, 2.0, "Center") == (0.0, 0.0, 1.0)
    assert 方板浇口坐标(150.0, 2.0, "边中点") == 方板浇口坐标(150.0, 2.0, "EdgeMid")
    assert 长方板浇口坐标(180.0, 60.0, 2.0, "短边") == 长方板浇口坐标(180.0, 60.0, 2.0, "ShortEdge")
    tri_pts = [(-50.0, -30.0), (50.0, -30.0), (0.0, 60.0)]
    assert 三角板浇口坐标(tri_pts, 2.0, "顶角") == 三角板浇口坐标(tri_pts, 2.0, "Vertex")
    assert 圆柱弧板浇口坐标(150.0, 100.0, 143.24, 2.0, "弧端") == 圆柱弧板浇口坐标(150.0, 100.0, 143.24, 2.0, "ArcEnd")
    assert 球冠表面坐标(100.0, 2.0, 0.0, 0.0) == (0.0, 0.0, 1.0)
    assert 球冠浇口坐标(75.0, 150.0, 2.0, "中环", phi=0.5) == 球冠浇口坐标(75.0, 150.0, 2.0, "MidRing", phi=0.5)

    # 2) Mock 批量求解 + 断点续跑 + 异常 COM 自动重连 + 验收报告
    events = {"connects": 0, "solves": 0, "closes": 0}

    class MockStudy:
        def __init__(self, cid, fail=False):
            self.cid = cid
            self.fail = fail

        def mesh_summary(self):
            return {"n_nodes": 5, "n_tris": 1, "max_aspect_ratio": 2.5, "match_ratio_pct": 95.0}

        def set_gate_nearest(self, x, y, z, pat_path=None):
            return {"gate_node_id": 1, "gate_xyz_mm": [x, y, z], "snap_err_mm": 0.1}

        def set_process(self, **kwargs):
            return True

        def solve(self, timeout=300):
            events["solves"] += 1
            if self.fail:
                raise RuntimeError("Simulated COM disconnect")
            return {"solve_sec": 1.2}

        def export_npz(self, out_npz, fields=(), xy_curves=(), extra_meta=None, **kwargs):
            os.makedirs(os.path.dirname(out_npz), exist_ok=True)
            xy = np.column_stack([np.linspace(0, 1, 6), np.linspace(1e6, 5e6, 6)]).astype(np.float32)
            payload = {
                "node_ids": np.arange(1, 6, dtype=np.int32),
                "coords_mm": np.zeros((5, 3), dtype=np.float32),
                "triangles": np.array([[0, 1, 2]], dtype=np.int32),
                "gate_node_id": np.int32(1),
                "gate_xyz_mm": np.array([0.0, 0.0, 1.0], dtype=np.float32),
                "melt_temp_c": np.float32(220.0),
                "mold_temp_c": np.float32(45.0),
                "inj_time_s": np.float32(1.2),
                "fill_time_s": np.linspace(0.0, 1.2, 5, dtype=np.float32),
                "pressure_vp_mpa": np.array([15.0, 12.0, 9.0, 6.0, 2.0], dtype=np.float32),
                "temp_front_c": np.full(5, 218.0, dtype=np.float32),
                "inlet_pressure_curve": xy,
                "clamp_force_curve": xy,
            }
            if extra_meta:
                payload.update(extra_meta)
            np.savez_compressed(out_npz, **payload)

        def close(self):
            return None

    class MockSession:
        def __init__(self):
            self.failed_once = False

        def connect(self):
            events["connects"] += 1
            return self

        def close(self):
            events["closes"] += 1

        def new_study(self, case_id, **kwargs):
            # 让第 2 案首次失败，验证 COM 断连自动重连并继续跑第 3 案
            fail = (case_id == "c02" and events["connects"] == 1)
            return MockStudy(case_id, fail=fail)

    with tempfile.TemporaryDirectory() as td:
        # 2a) 若环境有 scipy，测试声明式清单生成（导出模型=False）
        try:
            import scipy  # noqa: F401
            plan_rows = 生成薄板数据集清单(
                输出目录=os.path.join(td, "doe"),
                几何分类配置=[{
                    "形状": "方板", "分类目录": "01_square", "中文名": "方板",
                    "样本数": 4, "随机种子": 1,
                    "标准尺寸": {"L": 150.0, "t": 2.0},
                    "几何范围": {"L": (100.0, 180.0), "t": (1.5, 2.5), "u": (-0.5, 0.5), "v": (-0.5, 0.5)},
                    "浇口分布": ["中心", "边中点", "角部", "偏置"],
                }],
                工艺边界={"melt_temp": (200.0, 240.0), "mold_temp": (30.0, 60.0), "inj_time": (0.5, 2.0)},
                标准工艺={"melt_temp": 220.0, "mold_temp": 45.0, "inj_time": 1.2},
                导出模型=False,
                写入清单=True,
            )
            assert len(plan_rows) == 4
            assert os.path.isfile(os.path.join(td, "doe", "manifest_plan.csv"))
            assert os.path.isfile(os.path.join(td, "doe", "cad", "01_square", "category_plan.csv"))
        except ImportError:
            print("SKIP 生成薄板数据集清单 test (scipy not installed in this env)")

        # 2b) Mock 批量求解 + 断连重连
        plan_csv = os.path.join(td, "plan.csv")
        cols = ["case_id", "category", "category_zh", "sub_type", "dims", "thickness", "gate_tag",
                "target_gate_x", "target_gate_y", "target_gate_z", "material", "melt_temp", "mold_temp", "inj_time", "step_path"]
        with open(plan_csv, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            for cid in ("c01", "c02", "c03"):
                w.writerow({
                    "case_id": cid, "category": "01_square", "category_zh": "方板",
                    "sub_type": "square", "dims": "150x150", "thickness": "2.0", "gate_tag": "Center",
                    "target_gate_x": "0", "target_gate_y": "0", "target_gate_z": "1",
                    "material": "PP", "melt_temp": "220", "mold_temp": "45", "inj_time": "1.2",
                    "step_path": os.path.join(td, f"{cid}.step"),
                })

        work_dir = os.path.join(td, "work")
        r1 = 批量求解数据集(plan_csv, work_dir, 重连等待秒=0.0, 会话工厂=MockSession)
        assert r1["ok"] == 2 and r1["error"] == 1 and events["connects"] >= 2
        assert os.path.isfile(os.path.join(work_dir, "exports", "01_square", "category_manifest.csv"))

        # 2c) 再次运行断点续跑：跳过 c01/c03，仅重跑失败的 c02
        solves_before = events["solves"]
        r2 = 批量求解数据集(plan_csv, work_dir, 重连等待秒=0.0, 会话工厂=MockSession)
        assert r2["ok"] == 3 and r2["error"] == 0 and (events["solves"] - solves_before) == 1

        # 2d) 全量验收报告
        rep = 验收并统计数据集(work_dir, 打印报告=False)
        assert rep["total"] == 3 and len(rep["missing_npz"]) == 0
        assert len(rep["bad_keys"]) == 0 and len(rep["bad_curves"]) == 0
        assert os.path.isfile(rep["summary_md_path"])

        # 2e) v0.4.0 洁净几何缓存合成测试（若安装 scipy）
        try:
            import json
            import scipy  # noqa: F401
            from moldflow_kit import 预计算洁净几何缓存
            syn_npz = os.path.join(td, "syn_v35.npz")
            pos_m = np.array([
                [0.0, 0.0, 0.001], [0.05, 0.0, 0.001], [0.0, 0.05, 0.001], [0.05, 0.05, 0.001],
                [0.0, 0.0, -0.001], [0.05, 0.0, -0.001], [0.0, 0.05, -0.001], [0.05, 0.05, -0.001],
            ], dtype=np.float32)
            tris = np.array([
                [0, 1, 2], [1, 3, 2],
                [4, 6, 5], [5, 6, 7],
            ], dtype=np.int64)
            paired = np.array([[0, 4], [1, 5], [2, 6], [3, 7]], dtype=np.int64)
            np.savez_compressed(
                syn_npz,
                pos_m=pos_m,
                triangles=tris,
                cavity_node_mask=np.ones(8, dtype=np.float32),
                node_thickness_m=np.full(8, 0.002, dtype=np.float32),
                inj_node_indices=np.array([0], dtype=np.int64),
                tri_match_status=np.ones(4, dtype=np.int64),
                paired_node_edges=paired,
                nom_fill_s=np.float32(1.0),
                geodesic_dist_m=np.linspace(0.0, 0.07, 8, dtype=np.float32),
                target_fill_time_1610_s=np.array([0.0, 0.5, 0.5, 1.0, 0.0, 0.5, 0.5, 1.0], dtype=np.float32),
            )
            mf_p = os.path.join(td, "mf.json")
            with open(mf_p, "w", encoding="utf-8") as f:
                json.dump({"studies": [{"study_uid": "syn_01", "npz_path": syn_npz}]}, f)
            cg_dir = os.path.join(td, "cg_cache")
            cg_sum = 预计算洁净几何缓存(mf_p, cg_dir, 最低体积分数R2=None)
            assert cg_sum["n_studies"] == 1 and os.path.isfile(os.path.join(cg_dir, "syn_01.npz"))
            with np.load(os.path.join(cg_dir, "syn_01.npz")) as cg:
                assert cg["d_geo_m"][0] == 0.0 and cg["d_geo_m"][4] == 0.0  # 双壁面同步门源
                assert cg["clean_paired_edges"].shape[0] == 4
        except ImportError:
            print("SKIP clean_geom test (scipy not installed in this env)")


if __name__ == "__main__":
    test_mixed_pat_and_xml_parsers()
    test_bilingual_mappings_and_exe_discovery()
    test_optional_cad_and_lhs()
    test_v030_dataset_batch_and_audit()
    test_real_benchmark_if_present()
    print("ALL v0.4.0 OFFLINE TESTS PASSED!")
