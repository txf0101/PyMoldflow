<p align="center">
  <img src="docs/assets/logo.svg" width="360" alt="moldflow-kit">
</p>

<p align="center"><strong>面向 Autodesk Moldflow Insight 自动化、多网格解析与机器学习数据集导出的中英双语 Python SDK</strong></p>

<p align="center"><a href="README.md">English</a> &nbsp;·&nbsp; <strong>简体中文</strong></p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.8%2B-3776AB?logo=python&amp;logoColor=white" alt="Python 3.8 及以上">
  <img src="https://img.shields.io/badge/Platform-Windows%20(COM)-0078D4?logo=windows&amp;logoColor=white" alt="平台 Windows (COM)">
  <img src="https://img.shields.io/badge/CAD%20%2F%20LHS-Optional-0B7285" alt="CAD 与 LHS 可选">
  <img src="https://img.shields.io/badge/Version-0.2.0-12B886" alt="版本 0.2.0">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-F59E0B" alt="许可证 MIT"></a>
</p>

---

## 👋 概述

**moldflow-kit** 对 Autodesk Moldflow Insight 的 Synergy COM 接口、独立求解器（`runstudy.exe`）与结果提取器（`studyrlt.exe`）做了简洁的中英双语 Python 封装。它把底层容易踩坑的细节——COM 无参属性不加括号、`TSET 30011` 与 `results.dat` 内部数字编号、`.sdy` 文件锁释放、Patran 16 字符定宽切片以及 GBK/UTF-8 XML 畸变——全部收进库内，让工程批处理和代理模型数据采集脚本都更短、更易读、更容易复现。

- **中英双语接口**　英文类（`MoldflowSession` / `MoldflowStudy`）与中文别名（`模流会话` / `模流方案`）共用同一套底层实现，可以单独使用，也可以在同一份脚本里混用。
- **全流程仿真控制**　支持 `Fill`、`Fill+Pack`、`Fill+Pack+Warp`、`Cool+Flow+Warp` 分析序列，支持切换自定义 `.udb` 材料（本地非 ASCII 路径自动复制为纯英文临时文件），并支持分侧模温、多段保压曲线和冷却时间设置。
- **多网格与瞬态解析**　同时从 `.pat` 提取 1D 梁（`iv=2`）、2D 三角形（`iv=3`）、2D 四边形（`iv=4`）和 3D 四面体（`iv=5`），支持静态场、三维矢量场（`6250`）、多帧瞬态场（`1180`/`1460`/`1490`/`1491`）和 XY 曲线（`1430`/`1150`）XML 解析。
- **开箱即用与质量门禁**　三级自动探测查找 `runstudy.exe` / `studyrlt.exe`，`solve()` 在 `try/finally` 中清理临时目录，`verify_npz()` / `验收数据包()` 自动检查充填率、峰值压力、网格告警与浇口物理一致性。

```mermaid
flowchart LR
    A["CAD 与 LHS 采样<br/>（可选：cadquery / scipy）"] --> B["Synergy COM<br/>网格、浇口、材料与工艺"]
    B --> C["runstudy.exe<br/>独立进程隔离求解"]
    C --> D["多网格与 XML 解析<br/>1D/2D/3D .pat + 静态/瞬态/曲线"]
    D --> E[".npz + 质量门禁<br/>欠注 / 超压 / 浇口核验"]
```

## 📊 改写前后对照

以同一个 16 案薄板批量任务（读取 `manifest_plan.csv` → 导入 STEP → 双层面网格 → 最近节点放浇口 → 写工艺参数 → `runstudy.exe` 求解 → 导出 3 个节点场 → 对齐打包 `.npz` → 断点续跑台账）为例，完整 5 环节代码对照见 [COMPARISON.md](COMPARISON.md)。

| 对比维度 | 原版底层脚本 (`run_batch_moldflow.py`) | `moldflow-kit` ([examples/run_batch_zh_simple.py](examples/run_batch_zh_simple.py)) |
| --- | --- | --- |
| 总行数（非空非注释） | 568（447） | 91（76，含命令行参数与质量门禁） |
| 需记忆的 Moldflow 内部编号 | 11 个（`30011`、`40000`、`11002`、`1610` 等） | 0 个（全部使用中英文语义名） |
| 暴露的底层细节 | 无参 COM、16 字符定宽切片、`gbk` 正则、`.sdy` 释锁、退出码兜底 | 全部隐藏在 `moldflow_kit` 内部 |
| 直接引入模块 | `win32com.client`、`subprocess`、`re`、`shutil`、`numpy`、`csv`、`os`、`time`、`traceback` | `moldflow_kit`、`argparse`、`csv`、`os` |
| 验收与质量门禁 | 需另跑 53 行 `verify_exports.py` | 循环内直接调用 `验收数据包()` |

写入充填工艺参数从“背字段编号”简化为一行调用：

```python
# 原版底层写法（Synergy COM）
prop = synergy.PropertyEditor.FindProperty(30011, 1)
set_double(synergy, prop, 11002, 220.0)
set_double(synergy, prop, 11108, 45.0)
set_double(synergy, prop, 10109, 2)
set_double(synergy, prop, 10100, 1.2)
set_double(synergy, prop, 10310, 1)
set_double(synergy, prop, 10308, 98.0)
synergy.PropertyEditor.CommitChanges("Set process settings")

# 使用 moldflow-kit
方案.设置工艺(熔体温度=220.0, 模具温度=45.0, 注射时间=1.2, 切换体积比=98.0)
```

## 🚀 快速开始

在线求解需在 Windows 下使用装有 `pywin32` 的 Python 3.8+ 环境，并已安装正版 Autodesk Moldflow Insight / Synergy。离线解析、网格检查与单元测试不依赖 Moldflow，可在任意平台运行。

**安装**

基础安装包含 COM 自动化、全网格/XML 离线解析和 `.npz` 质量门禁；需要参数化建模与拉丁超立方采样时再加可选依赖 `".[cad]"`。

```bash
python -m pip install -e .
python -m pip install -e ".[cad]"

# 或直接从 GitHub 安装：
python -m pip install "git+https://github.com/txf0101/PyMoldflow.git"
```

**中文 · 端到端仿真**

建立 `充填+保压+翘曲` 方案、自动吸附浇口、配置多段保压与冷却、调用 `runstudy.exe` 求解，并一键导出静态场、瞬态场、翘曲矢量和 XY 曲线。注意：传给 Moldflow 的 `算例名` 与路径请保持纯英文/数字。

```python
from moldflow_kit import 模流会话, 验收数据包

with 模流会话() as 模流:
    方案 = 模流.新建方案(
        算例名="demo_case_01",
        模型路径="./work/plate_150.step",
        工程目录="./work/proj_01",
        网格类型="双层面",
        分析序列="充填+保压+翘曲",
    )
    方案.自动吸附浇口(x=0.0, y=0.0, z=1.0)
    # 如需切换自定义 .udb 材料库（含中文路径会自动转存为 ASCII 临时文件）：
    # 方案.选择材料("./materials/custom_mat.21000.udb", 材料编号=14840, 库类型="User")
    方案.设置工艺(
        熔体温度=220.0,
        模具温度=45.0,
        注射时间=1.2,
        切换体积比=98.0,
        保压曲线_MPa=[(3.0, 50.0), (5.0, 40.0)],
        冷却时间=15.0,
    )
    方案.开始求解(超时秒数=300)
    方案.导出数据包(
        保存路径="./work/out_01/demo_case_01.npz",
        物理场=("充填时间", "切换压力", "前沿温度", "熔接线"),
        瞬态物理场=("瞬态压力", "瞬态体均温度", "瞬态冻结层"),
        矢量物理场=("翘曲变形",),
        过程曲线=("入口压力曲线", "锁模力曲线"),
    )

print(验收数据包("./work/out_01/demo_case_01.npz"))
```

**English · 英文接口写法**

英文接口与中文接口行为完全一致，可按团队习惯自由选择或混用。

```python
from moldflow_kit import MoldflowSession, verify_npz

with MoldflowSession() as mf:
    study = mf.new_study(
        case_id="demo_case_01",
        step_path="./work/plate_150.step",
        project_dir="./work/proj_01",
        mesh_type="DualDomain",
        analysis_sequence="Fill+Pack+Warp",
    )
    study.set_gate_nearest(x=0.0, y=0.0, z=1.0)
    study.set_process(
        melt_temp=220.0,
        mold_temp=45.0,
        inj_time=1.2,
        vp_switch_pct=98.0,
        pack_profile_mpa=[(3.0, 50.0), (5.0, 40.0)],
        cooling_time=15.0,
    )
    study.solve(timeout=300)
    study.export_npz(
        "./work/out_01/demo_case_01.npz",
        fields=("fill_time", "pressure_vp", "temp_front", "weld_lines"),
        transient_fields=("pressure_transient", "dd_bulk_temp_transient", "dd_frozen_layer_transient"),
        vector_fields=("warpage_deflection",),
        xy_curves=("inlet_pressure_curve", "clamp_force_curve"),
    )

print(verify_npz("./work/out_01/demo_case_01.npz"))
```

**CAD + LHS · 参数化实验设计**

生成三维 STEP 实体与可复现的拉丁超立方工艺采样（需安装 `".[cad]"`）。完整可运行脚本见 [examples/quickstart_bilingual.py](examples/quickstart_bilingual.py) 与 [examples/demo_zh_single_case.py](examples/demo_zh_single_case.py)。

```python
from moldflow_kit import 导出STEP, 拉丁超立方采样, 生成方板

step_path = 导出STEP(生成方板(150.0, 2.0), "./work/plate_150.step")
samples = 拉丁超立方采样(
    {"melt_temp": (200.0, 240.0), "mold_temp": (30.0, 60.0), "inj_time": (0.5, 2.0)},
    n_samples=12,
    seed=2026,
    decimals={"melt_temp": 1, "mold_temp": 1, "inj_time": 2},
)
```

**离线 · 解析与质量门禁**

无需启动 Synergy GUI，直接解析 1D/2D/3D 混合 `.pat` 网格、调用 `studyrlt.exe` 提取结果 XML 并体检 `.npz`。

```python
from moldflow_kit import 离线提取XML, 解析全网格, 验收数据包

mesh = 解析全网格("./work/out_01/demo_case_01.pat")
# 包含：node_ids, coords_mm, beams/beam_ids, triangles/tri_ids, quads/quad_ids, tets/tet_ids

离线提取XML("./work/proj_01/demo_case_01.sdy", result_id=1430, out_xml_path="./p_curve.xml")
print(验收数据包("./work/out_01/demo_case_01.npz"))
```

## ⚙️ 可执行文件探测与常用中英文对照

`find_moldflow_exe("runstudy.exe")`（及 `"studyrlt.exe"`）按以下三级优先级定位程序：

1. **显式传参**　`MoldflowSession(runstudy_exe=r"C:\...\bin\runstudy.exe")`
2. **环境变量**　`MOLDFLOW_RUNSTUDY_EXE`、`MOLDFLOW_STUDYRLT_EXE` 或通用目录 `MOLDFLOW_BIN_DIR`
3. **自动扫描**　系统 `PATH`，以及 `C:` / `D:` / `E:` 下常见 Moldflow Insight 安装目录（按版本号倒序）

`constants.py` 依据官方 `results.dat` 严格区分 **DualDomain（`ELDT`）** 与 **3D（`NDDT`）** 结果 ID：

| 物理场 | DualDomain ID (`ELDT`) | 3D ID (`NDDT`) | 类型 |
| --- | --- | --- | --- |
| 充填时间 / V-P 切换压力 / 前沿温度 | `1610` / `1760` / `1770` | `1610` / `1760` / `1770` | 静态节点场 (`NDDT`) |
| 冻结层比例（瞬态） | `1490` | `1491` | 多帧瞬态 |
| 体积收缩 | `1480` | `1620` | 静态 |
| 冷却模壁温度场 | `5111` | `5702` | 静态 |
| 体均温度 / 3D 温度（瞬态） | `1460` | `1540` | 多帧瞬态 |
| 翘曲变形（3 分量位移） | `6250` | `6250` | 矢量节点场 (`NDDT`) |
| 入口压力 / 锁模力曲线 | `1430` / `1150` | `1430` / `1150` | XY 曲线 (`NMDT`) |

核心中英文 API 对照：

| 英文 | 中文 | 说明 |
| --- | --- | --- |
| `MoldflowSession` / `MoldflowStudy` | `模流会话` / `模流方案` | 透传底层全部英文属性与方法 |
| `set_analysis_sequence` / `set_material` | `设置分析序列` / `选择材料` | 支持序列别名与非 ASCII `.udb` 自动转存 |
| `set_process` / `solve` | `设置工艺` / `开始求解` | 支持充填、分侧模温、多段保压、冷却与 `try/finally` 清理 |
| `export_npz` | `导出数据包` | 一键打包静态/瞬态/矢量场、XY 曲线与全单元拓扑 |
| `parse_pat_mesh_all` / `export_xml_via_studyrlt` | `解析全网格` / `离线提取XML` | 无需启动 Synergy GUI |
| `make_square` / `make_cyl_arc` / `sample_lhs` | `生成方板` / `生成圆柱弧板` / `拉丁超立方采样` | 可选依赖 `cadquery` / `scipy` |

## 🧪 测试

测试套件 100% 自包含（合成 1D/2D/3D `.pat`、静态/矢量/瞬态/含裸 `/>` 曲线 `.xml` 及正常/欠注/超压 `.npz`），无需安装 Moldflow 即可运行：

```bash
python tests/test_offline.py
```

如需附带验证真实算例包，可将环境变量 `MOLDFLOW_KIT_REAL_NPZ` 指向本地 `.npz` 文件后再运行。

## 📄 许可证与声明

**moldflow-kit** 采用 [MIT 许可证](LICENSE) 开源。

**免责声明**　本项目为非官方 Python 封装工具，不包含任何 Autodesk 专有软件、商业材料数据库或工厂真实模型；在线运行仿真需本机已安装正版授权的 Autodesk Moldflow Insight / Synergy。
