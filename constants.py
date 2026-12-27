"""
Moldflow 内部编号字典（Property Type / Field ID / Result DataID / Analysis Sequences）
与跨平台可执行文件自动探测工具。

说明：
- 编号严格核对自本机 Autodesk Moldflow Insight 2026 官方字典：
  `tcodes.dat`、`tcodeset.dat`、`results.dat` 以及 `MOLDFLOW_ERRATA_AND_LESSONS.md`。
- 特别注意 DualDomain (DD) 与 3D 的结果 ID 差异：
  * 冻结层演化：DD 单元结果 (ELDT) 为 `1490`，3D 节点结果 (NDDT) 为 `1491`；
  * 体积收缩：DD 为 `1480`，3D 为 `1620`；
  * 冷却模壁温度场：DD 为 `5111`，3D 为 `5702`。
- `runstudy.exe` / `studyrlt.exe` 采用三级优先级自动探测：
  1. 显式传参 `explicit_path`；
  2. 环境变量（`MOLDFLOW_RUNSTUDY_EXE` / `MOLDFLOW_STUDYRLT_EXE` / `MOLDFLOW_BIN_DIR`）；
  3. 系统 `PATH` 及常见 Windows 安装目录按版本号倒序扫描。
"""

from __future__ import annotations

import glob
import os
import re
import shutil

_ENV_VAR_MAP = {
    "runstudy.exe": "MOLDFLOW_RUNSTUDY_EXE",
    "studyrlt.exe": "MOLDFLOW_STUDYRLT_EXE",
    "studymod.exe": "MOLDFLOW_STUDYMOD_EXE",
}

_VERSION_RE = re.compile(r"Moldflow\s+Insight\s+(\d+(?:\.\d+)?)", re.IGNORECASE)


def _version_sort_key(path: str) -> tuple[float, str]:
    m = _VERSION_RE.search(path)
    ver = float(m.group(1)) if m else 0.0
    return (ver, path)


def find_moldflow_exe(exe_name: str, explicit_path: str | None = None) -> str:
    """
    按三级优先级自动探测 Moldflow 可执行文件路径。

    优先级：
      1. 显式传入的 `explicit_path`；
      2. 环境变量（如 `MOLDFLOW_RUNSTUDY_EXE` / `MOLDFLOW_STUDYRLT_EXE` 或 `MOLDFLOW_BIN_DIR`）；
      3. `PATH` 查找，及 C:/D:/E: 常见安装目录下按版本号从新到旧扫描。
    """
    # 1. 显式传参
    if explicit_path:
        if os.path.isfile(explicit_path):
            return os.path.abspath(explicit_path)
        raise FileNotFoundError(
            f"指定的 Moldflow 可执行文件不存在: {explicit_path}。"
            f"请确认路径正确，或设置环境变量 {_ENV_VAR_MAP.get(exe_name.lower(), 'MOLDFLOW_BIN_DIR')}。"
        )

    lower_name = exe_name.lower()

    # 2. 专用环境变量 & 通用 BIN 目录环境变量
    env_var = _ENV_VAR_MAP.get(lower_name)
    if env_var:
        env_val = os.environ.get(env_var, "").strip()
        if env_val:
            if os.path.isfile(env_val):
                return os.path.abspath(env_val)
            raise FileNotFoundError(
                f"环境变量 {env_var} 指向的文件不存在: {env_val}"
            )

    bin_dir = os.environ.get("MOLDFLOW_BIN_DIR", "").strip()
    if bin_dir:
        cand = os.path.join(bin_dir, exe_name)
        if os.path.isfile(cand):
            return os.path.abspath(cand)

    # 3. 系统 PATH
    which_hit = shutil.which(exe_name)
    if which_hit and os.path.isfile(which_hit):
        return os.path.abspath(which_hit)

    # 4. 常见安装目录自动扫描（按版本号倒序）
    patterns = []
    for drive in ("C:", "D:", "E:"):
        patterns.extend([
            rf"{drive}\Program Files\Autodesk\Moldflow Insight *\bin\{exe_name}",
            rf"{drive}\moldflow\Moldflow Insight *\bin\{exe_name}",
            rf"{drive}\Autodesk\Moldflow Insight *\bin\{exe_name}",
        ])
    hits = []
    for pat in patterns:
        hits.extend(glob.glob(pat))
    hits = sorted({os.path.abspath(p) for p in hits if os.path.isfile(p)}, key=_version_sort_key, reverse=True)
    if hits:
        return hits[0]

    raise FileNotFoundError(
        f"未在本机找到 {exe_name}。请先安装 Autodesk Moldflow Insight，或通过以下任一方式指定路径：\n"
        f"  1) 传入参数：MoldflowSession(runstudy_exe=r'C:\\...\\bin\\runstudy.exe')\n"
        f"  2) 设置环境变量：{env_var or 'MOLDFLOW_BIN_DIR'} 或 MOLDFLOW_BIN_DIR\n"
        f"  3) 将 Moldflow 的 bin 目录加入系统 PATH。"
    )


def _try_find_default(exe_name: str) -> str:
    """导入模块时不抛错，供 DEFAULT_RUNSTUDY_EXE 等兼容常量使用。"""
    try:
        return find_moldflow_exe(exe_name)
    except FileNotFoundError:
        return ""


DEFAULT_RUNSTUDY_EXE = _try_find_default("runstudy.exe")
DEFAULT_STUDYRLT_EXE = _try_find_default("studyrlt.exe")

# Moldflow 属性表类型编号 (PropertyEditor.FindProperty(prop_type, prop_id))
PROP_FILL_PROCESS = 30011        # 充填/保压/冷却工艺设置表 (TSET 30011)
PROP_MATERIAL = 21000            # 热塑性塑料材料属性表
PROP_INJECTION_LOCATION = 40000  # 注射位置边界条件 (NDBC)

# 分析序列人话别名 -> Moldflow StudyDoc.AnalysisSequence 标准字符串
ANALYSIS_SEQUENCES = {
    "Fill": "Fill",
    "Flow": "Flow",
    "Fill+Pack": "Flow",
    "Fill + Pack": "Flow",
    "Pack": "Pack",
    "Warp": "Warp",
    "Flow+Warp": "Flow+Warp",
    "Fill+Pack+Warp": "Flow+Warp",
    "Fill + Pack + Warp": "Flow+Warp",
    "Cool+Flow": "Cool+Flow",
    "Cool+Fill+Pack": "Cool+Flow",
    "Cool + Fill + Pack": "Cool+Flow",
    "Cool+Flow+Warp": "Cool+Flow+Warp",
    "Cool+Fill+Pack+Warp": "Cool+Flow+Warp",
    "Cool + Fill + Pack + Warp": "Cool+Flow+Warp",
}

# 充填 / 保压 / 冷却工艺设置表 (TSET 30011) 官方字段编号 (fid)
PROCESS_FIELDS = {
    # 充填与模温（原有 6 项）
    "melt_temp": 11002,           # 熔体温度 (°C / K，随当前单位制)
    "mold_temp": 11108,           # 统一模具表面温度 (°C / K)
    "fill_control_mode": 10109,   # 充填控制模式（1=自动, 2=指定注射时间, 3=流率）
    "inj_time": 10100,            # 注射时间 (s)
    "vp_switch_mode": 10310,      # V/P 切换方式（1=按已充填体积百分比）
    "vp_switch_pct": 10308,       # V/P 切换体积百分比 (%)
    # 模温分侧控制
    "mold_temp_mode": 11107,      # 模温控制（1=统一, 2=型腔与型芯不同）
    "mold_cavity_temp": 11110,    # 理想型腔侧模温
    "mold_core_temp": 11111,      # 理想型芯侧模温
    # 保压控制与多段曲线（TCOD 10704 枚举: 1=自动, 2=液压, 3=%最大机压, 4=绝对压力, 5=%充填压）
    "pack_control_mode": 10704,   # 保压控制模式
    "pack_profile_pct": 10702,    # %充填压力 vs 持续时间 [dt1, pct1, dt2, pct2, ...]
    "pack_profile_mpa": 10707,    # 绝对保压压力 vs 持续时间 [dt1, P1, dt2, P2, ...]
    "pack_profile_max_pct": 10705,  # %最大机压 vs 持续时间
    # 冷却与周期时间
    "cooling_time_mode": 11109,   # 冷却时间模式（1=指定, 2=自动）
    "cooling_time": 10102,        # 指定冷却时间 (s)
    "mold_open_time": 10104,      # 开模时间 (s)
    "cycle_time_mode": 11112,     # 总周期模式（1=指定, 2=自动）
    "cycle_time": 13312,          # 注射+保压+冷却总时间 (s)
}

# 网格类型人话别名 -> Moldflow COM API 内部名称
MESH_TYPE_MAP = {
    "DualDomain": "Fusion",
    "DD": "Fusion",
    "Fusion": "Fusion",
    "Midplane": "Midplane",
    "3D": "3D",
}

# 完整结果场目录（严格区分 DD 与 3D 官方 ID、实体类型与维度）
# 字段说明：
#   id     : Moldflow 官方 Result DataID (results.dat)
#   entity : "node" (NDDT 节点), "elem" (ELDT 单元), "curve" (NMDT XY 曲线)
#   kind   : "static" (单帧标量), "vector" (单帧矢量), "transient" (多帧时间历程), "curve" (时间-标量曲线)
#   n_comp : 分量数（标量=1，翘曲位移=3）
#   mesh   : "DD", "3D", 或 "both"
#   npz_key: 导出到 .npz 时的默认键名
RESULT_CATALOG = {
    # --- 静态节点结果 (NDDT) ---
    "fill_time": {
        "id": 1610, "entity": "node", "kind": "static", "n_comp": 1, "mesh": "both",
        "npz_key": "fill_time_s",
    },
    "pressure_vp": {
        "id": 1760, "entity": "node", "kind": "static", "n_comp": 1, "mesh": "both",
        "npz_key": "pressure_vp_mpa",
    },
    "temp_front": {
        "id": 1770, "entity": "node", "kind": "static", "n_comp": 1, "mesh": "both",
        "npz_key": "temp_front_c",
    },
    "weld_lines": {
        "id": 1722, "entity": "node", "kind": "static", "n_comp": 1, "mesh": "both",
        "npz_key": "weld_lines",
    },
    "weld_and_meld_lines": {
        "id": 1732, "entity": "node", "kind": "static", "n_comp": 1, "mesh": "both",
        "npz_key": "weld_and_meld_lines",
    },
    "warpage_deflection": {
        "id": 6250, "entity": "node", "kind": "vector", "n_comp": 3, "mesh": "both",
        "npz_key": "warpage_deflection_mm",
    },
    "volumetric_shrinkage_3d": {
        "id": 1620, "entity": "node", "kind": "static", "n_comp": 1, "mesh": "3D",
        "npz_key": "volumetric_shrinkage_3d",
    },
    "cool_wall_temp_3d": {
        "id": 5702, "entity": "node", "kind": "static", "n_comp": 1, "mesh": "3D",
        "npz_key": "cool_wall_temp_3d",
    },
    # --- 静态单元结果 (DD ELDT) ---
    "eof_frozen_layer": {
        "id": 1230, "entity": "elem", "kind": "static", "n_comp": 1, "mesh": "DD",
        "npz_key": "eof_frozen_layer",
    },
    "shrinkage_ejection": {
        "id": 1440, "entity": "elem", "kind": "static", "n_comp": 1, "mesh": "DD",
        "npz_key": "shrinkage_ejection",
    },
    "dd_volumetric_shrinkage": {
        "id": 1480, "entity": "elem", "kind": "static", "n_comp": 1, "mesh": "DD",
        "npz_key": "dd_volumetric_shrinkage",
    },
    "dd_cool_wall_temp": {
        "id": 5111, "entity": "elem", "kind": "static", "n_comp": 1, "mesh": "DD",
        "npz_key": "dd_cool_wall_temp",
    },
    # --- 瞬态多帧结果 ---
    "pressure_transient": {
        "id": 1180, "entity": "node", "kind": "transient", "n_comp": 1, "mesh": "both",
        "npz_key": "pressure_transient",
    },
    "dd_bulk_temp_transient": {
        "id": 1460, "entity": "elem", "kind": "transient", "n_comp": 1, "mesh": "DD",
        "npz_key": "dd_bulk_temp_transient",
    },
    "temp_3d_transient": {
        "id": 1540, "entity": "node", "kind": "transient", "n_comp": 1, "mesh": "3D",
        "npz_key": "temp_3d_transient",
    },
    "dd_frozen_layer_transient": {
        "id": 1490, "entity": "elem", "kind": "transient", "n_comp": 1, "mesh": "DD",
        "npz_key": "dd_frozen_layer_transient",
    },
    "frozen_layer_3d_transient": {
        "id": 1491, "entity": "node", "kind": "transient", "n_comp": 1, "mesh": "3D",
        "npz_key": "frozen_layer_3d_transient",
    },
    "dd_wall_shear_transient": {
        "id": 1470, "entity": "elem", "kind": "transient", "n_comp": 1, "mesh": "DD",
        "npz_key": "dd_wall_shear_transient",
    },
    "beam_flow_rate_transient": {
        "id": 1450, "entity": "beam", "kind": "transient", "n_comp": 1, "mesh": "DD",
        "npz_key": "beam_flow_rate_transient",
    },
    # --- XY 曲线 (NMDT) ---
    "inlet_pressure_curve": {
        "id": 1430, "entity": "curve", "kind": "curve", "n_comp": 1, "mesh": "both",
        "npz_key": "inlet_pressure_curve",
    },
    "clamp_force_curve": {
        "id": 1150, "entity": "curve", "kind": "curve", "n_comp": 1, "mesh": "both",
        "npz_key": "clamp_force_curve",
    },
}

# 向下兼容的平铺映射：名称 -> DataID
RESULT_DATA_IDS = {name: meta["id"] for name, meta in RESULT_CATALOG.items()}
