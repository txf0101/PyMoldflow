"""
moldflow_kit 中文兼容层（保留全部底层英文 API，支持纯中文或中英文混用）。

使用示例:
    from moldflow_kit import 模流会话, 生成方板, 导出STEP, 拉丁超立方采样, 验收数据包
"""

from __future__ import annotations

from .constants import find_moldflow_exe
from .geometry import (
    cyl_surface_pt,
    export_step,
    make_cyl_arc,
    make_rect,
    make_spherical_dome,
    make_square,
    make_triangle,
    sample_lhs,
)
from .parsers import (
    align_fields_to_nodes,
    align_transient_to_ids,
    align_vector_to_nodes,
    export_xml_via_studyrlt,
    find_nearest_node,
    parse_pat_mesh,
    parse_pat_mesh_all,
    parse_xml_nodal,
    parse_xml_transient,
    parse_xml_vector,
    parse_xml_xy_curve,
    verify_npz,
)
from .session import MoldflowSession, MoldflowStudy

# 中文物理场名称 -> 底层英文名称映射（涵盖静态、瞬态、矢量与曲线场）
中文物理场映射 = {
    # 静态节点/单元场
    "充填时间": "fill_time",
    "切换压力": "pressure_vp",
    "前沿温度": "temp_front",
    "熔接线": "weld_lines",
    "熔接线与熔合线": "weld_and_meld_lines",
    "翘曲变形": "warpage_deflection",
    "充填末冻结层": "eof_frozen_layer",
    "顶出体积收缩": "shrinkage_ejection",
    "DD体积收缩": "dd_volumetric_shrinkage",
    "3D体积收缩": "volumetric_shrinkage_3d",
    "冷却模壁温度": "dd_cool_wall_temp",
    "3D冷却模壁温度": "cool_wall_temp_3d",
    # 瞬态多帧场
    "瞬态压力": "pressure_transient",
    "瞬态体均温度": "dd_bulk_temp_transient",
    "瞬态3D温度": "temp_3d_transient",
    "瞬态冻结层": "dd_frozen_layer_transient",
    "瞬态3D冻结层": "frozen_layer_3d_transient",
    "瞬态壁面剪应力": "dd_wall_shear_transient",
    "瞬态流道流量": "beam_flow_rate_transient",
    # XY 曲线
    "入口压力曲线": "inlet_pressure_curve",
    "锁模力曲线": "clamp_force_curve",
}

# 中文网格类型名称 -> 底层英文名称映射
中文网格映射 = {
    "双层面": "DualDomain",
    "中面": "Midplane",
    "三维": "3D",
}

# 中文分析序列名称 -> 底层英文标准序列名称映射
中文分析序列映射 = {
    "纯充填": "Fill",
    "充填": "Fill",
    "充填+保压": "Flow",
    "流动": "Flow",
    "保压": "Pack",
    "翘曲": "Warp",
    "充填+保压+翘曲": "Flow+Warp",
    "流动+翘曲": "Flow+Warp",
    "冷却+充填+保压": "Cool+Flow",
    "冷却+流动": "Cool+Flow",
    "冷却+充填+保压+翘曲": "Cool+Flow+Warp",
    "冷却+流动+翘曲": "Cool+Flow+Warp",
}

# 离线解析与验收中文别名
解析网格 = parse_pat_mesh
解析全网格 = parse_pat_mesh_all
解析结果XML = parse_xml_nodal
解析矢量场XML = parse_xml_vector
解析瞬态场XML = parse_xml_transient
解析曲线XML = parse_xml_xy_curve
离线提取XML = export_xml_via_studyrlt
查找最近节点 = find_nearest_node
对齐物理场 = align_fields_to_nodes
对齐矢量场 = align_vector_to_nodes
对齐瞬态场 = align_transient_to_ids
验收数据包 = verify_npz
查找模流程序 = find_moldflow_exe

# 参数化建模与采样中文别名
生成方板 = make_square
生成长方板 = make_rect
生成三角板 = make_triangle
生成圆柱弧板 = make_cyl_arc
圆柱表面坐标 = cyl_surface_pt
生成球冠穹顶 = make_spherical_dome
导出STEP = export_step
拉丁超立方采样 = sample_lhs


def _映射物理场列表(物理场):
    """将物理场名称序列中的中文名转为英文名，英文名与整数 DataID 原样透传。"""
    结果 = []
    for 项 in 物理场:
        if isinstance(项, str):
            结果.append(中文物理场映射.get(项, 项))
        else:
            结果.append(项)
    return tuple(结果)


def _映射网格类型(网格类型: str) -> str:
    """将网格类型中的中文名转为英文名，英文名原样透传。"""
    return 中文网格映射.get(网格类型, 网格类型)


def _映射分析序列(分析序列: str) -> str:
    """将分析序列中的中文名转为英文名，英文名原样透传。"""
    return 中文分析序列映射.get(分析序列, 分析序列)


class 模流方案:
    """MoldflowStudy 的中文包装类，同时通过 __getattr__ 透传原英文属性与方法。"""

    def __init__(self, study: MoldflowStudy):
        self._study = study

    def __getattr__(self, name):
        return getattr(self._study, name)

    def 设置分析序列(self, 分析序列: str) -> str:
        return self._study.set_analysis_sequence(_映射分析序列(分析序列))

    def 选择材料(
        self,
        材料库文件: str,
        材料编号: int,
        库类型: str = "User",
        注射序号: int = 0,
    ) -> bool:
        return self._study.set_material(
            db_file=材料库文件,
            material_id=材料编号,
            db_type=库类型,
            shot_index=注射序号,
        )

    def 网格质量(self) -> dict:
        return self._study.mesh_summary()

    def 导出网格(self, 路径: str):
        return self._study.export_pat(路径)

    def 指定浇口节点(self, 节点号: int, 方向=(0.0, 0.0, -1.0)):
        return self._study.set_gate_node(节点号, direction=方向)

    def 自动吸附浇口(
        self,
        x: float,
        y: float,
        z: float,
        网格路径: str | None = None,
        方向=(0.0, 0.0, -1.0),
    ) -> dict:
        return self._study.set_gate_nearest(x, y, z, pat_path=网格路径, direction=方向)

    def 设置工艺(
        self,
        熔体温度: float | None = None,
        模具温度: float | None = None,
        注射时间: float | None = None,
        切换体积比: float | None = 98.0,
        腔侧模温: float | None = None,
        芯侧模温: float | None = None,
        保压曲线_MPa=None,
        保压曲线_百分比=None,
        冷却时间: float | None = None,
        开模时间: float | None = None,
        周期时间: float | None = None,
    ):
        return self._study.set_process(
            melt_temp=熔体温度,
            mold_temp=模具温度,
            inj_time=注射时间,
            vp_switch_pct=切换体积比,
            mold_cavity_temp=腔侧模温,
            mold_core_temp=芯侧模温,
            pack_profile_mpa=保压曲线_MPa,
            pack_profile_pct=保压曲线_百分比,
            cooling_time=冷却时间,
            mold_open_time=开模时间,
            cycle_time=周期时间,
        )

    def 开始求解(self, 超时秒数: int = 300, 临时目录: str | None = None) -> dict:
        return self._study.solve(timeout=超时秒数, temp_dir=临时目录)

    def 导出物理场(self, 物理场, 输出目录: str):
        return self._study.export_fields(list(_映射物理场列表(物理场)), 输出目录)

    def 导出矢量场(self, 物理场, 输出目录: str, 分量数: int = 3):
        mapped = _映射物理场列表((物理场,))[0]
        return self._study.export_vector_field(mapped, 输出目录, n_comp=分量数)

    def 导出瞬态场(self, 物理场, 输出目录: str):
        mapped = _映射物理场列表((物理场,))[0]
        return self._study.export_transient_field(mapped, 输出目录)

    def 导出曲线(self, 曲线名称, 输出目录: str):
        mapped = _映射物理场列表((曲线名称,))[0]
        return self._study.export_xy_curve(mapped, 输出目录)

    def 导出数据包(
        self,
        保存路径: str,
        物理场=("充填时间", "切换压力", "前沿温度"),
        瞬态物理场=(),
        矢量物理场=(),
        过程曲线=(),
        附加信息: dict | None = None,
        归档网格: bool = True,
        包含全单元: bool = True,
    ) -> dict:
        return self._study.export_npz(
            保存路径,
            fields=_映射物理场列表(物理场),
            transient_fields=_映射物理场列表(瞬态物理场),
            vector_fields=_映射物理场列表(矢量物理场),
            xy_curves=_映射物理场列表(过程曲线),
            extra_meta=附加信息,
            save_pat_in_out_dir=归档网格,
            include_all_elements=包含全单元,
        )

    def 关闭(self):
        return self._study.close()


class 模流会话:
    """MoldflowSession 的中文包装类，支持 with 上下文，并透传原英文属性与方法。"""

    def __init__(
        self,
        units: str = "Metric",
        runstudy_exe: str | None = None,
        studyrlt_exe: str | None = None,
    ):
        self._session = MoldflowSession(
            units=units,
            runstudy_exe=runstudy_exe,
            studyrlt_exe=studyrlt_exe,
        )

    def __getattr__(self, name):
        return getattr(self._session, name)

    def 连接(self) -> "模流会话":
        self._session.connect()
        return self

    def 关闭(self):
        self._session.close()

    def __enter__(self) -> "模流会话":
        return self.连接()

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.关闭()
        return False

    def 新建方案(
        self,
        算例名: str,
        模型路径: str,
        工程目录: str,
        网格类型: str = "双层面",
        分析序列: str = "纯充填",
        网格边长: float = 4.0,
        清理旧目录: bool = True,
    ) -> 模流方案:
        study = self._session.new_study(
            case_id=算例名,
            step_path=模型路径,
            project_dir=工程目录,
            mesh_type=_映射网格类型(网格类型),
            analysis_sequence=_映射分析序列(分析序列),
            edge_length=网格边长,
            clean_existing=清理旧目录,
        )
        return 模流方案(study)

    def 打开方案(self, 工程路径: str, 算例名: str | None = None) -> 模流方案:
        study = self._session.open_study(工程路径, case_id=算例名)
        return 模流方案(study)


__all__ = [
    "模流会话",
    "模流方案",
    "中文物理场映射",
    "中文网格映射",
    "中文分析序列映射",
    "解析网格",
    "解析全网格",
    "解析结果XML",
    "解析矢量场XML",
    "解析瞬态场XML",
    "解析曲线XML",
    "离线提取XML",
    "查找最近节点",
    "对齐物理场",
    "对齐矢量场",
    "对齐瞬态场",
    "验收数据包",
    "查找模流程序",
    "生成方板",
    "生成长方板",
    "生成三角板",
    "生成圆柱弧板",
    "圆柱表面坐标",
    "生成球冠穹顶",
    "导出STEP",
    "拉丁超立方采样",
]
