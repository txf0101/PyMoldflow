<p align="center">
  <img src="docs/assets/logo.svg" width="360" alt="moldflow-kit">
</p>

<p align="center"><strong>A Bilingual Python SDK for Autodesk Moldflow Insight Automation, Multi-Mesh Parsing, and ML-Ready Dataset Export</strong></p>

<p align="center"><strong>English</strong> &nbsp;·&nbsp; <a href="README.zh-CN.md">简体中文</a></p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.8%2B-3776AB?logo=python&amp;logoColor=white" alt="Python 3.8+">
  <img src="https://img.shields.io/badge/Platform-Windows%20(COM)-0078D4?logo=windows&amp;logoColor=white" alt="Platform Windows (COM)">
  <img src="https://img.shields.io/badge/CAD%20%2F%20LHS-Optional-0B7285" alt="CAD and LHS optional">
  <img src="https://img.shields.io/badge/Version-0.2.0-12B886" alt="Version 0.2.0">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-F59E0B" alt="License MIT"></a>
</p>

---

## 👋 Overview

**moldflow-kit** wraps Autodesk Moldflow Insight's Synergy COM interface, standalone solver (`runstudy.exe`), and result extractor (`studyrlt.exe`) behind a concise, bilingual Python API. It hides brittle low-level details—no-parenthesis COM properties, raw `TSET 30011` and `results.dat` integer IDs, file-lock release, fixed-width Patran slicing, and GBK/UTF-8 XML quirks—so simulation scripts stay short, readable, and reproducible for both engineering batch runs and surrogate-model dataset pipelines.

- **Dual-language API** &nbsp;Use standard English classes (`MoldflowSession` / `MoldflowStudy`) or full Chinese aliases (`模流会话` / `模流方案`) backed by the exact same implementation; mix both freely in one script.
- **Full-flow simulation control** &nbsp;Configure `Fill`, `Fill+Pack`, `Fill+Pack+Warp`, and `Cool+Flow+Warp` sequences, assign custom `.udb` materials (with automatic ASCII temp copy for non-ASCII paths), and set split mold temperatures, multi-stage packing profiles, and cooling times.
- **Multi-mesh & transient parsing** &nbsp;Parse 1D beams (`iv=2`), 2D triangles (`iv=3`), 2D quads (`iv=4`), and 3D tetrahedra (`iv=5`) from `.pat` files, alongside static, vector (`6250`), multi-frame transient (`1180`/`1460`/`1490`/`1491`), and XY-curve (`1430`/`1150`) XML results.
- **Zero-friction setup** &nbsp;Three-level auto-discovery locates `runstudy.exe` and `studyrlt.exe` automatically, `solve()` cleans temp directories in `try/finally`, and `verify_npz()` checks fill coverage, peak pressure, mesh warnings, and gate physics.

```mermaid
flowchart LR
    A["CAD & LHS DoE<br/>(Optional: cadquery / scipy)"] --> B["Synergy COM<br/>Mesh, Gate, Material, Process"]
    B --> C["runstudy.exe<br/>Isolated Solver Run"]
    C --> D["Multi-Mesh & XML<br/>1D/2D/3D .pat + Static/Transient/Curve"]
    D --> E[".npz + Quality Gate<br/>SHORT_SHOT / OVER_PRESSURE / Gate Check"]
```

## 📊 Before vs. After

Wrapping the same 16-case thin-plate batch workflow (`manifest_plan.csv` → import STEP → Dual Domain mesh → nearest-node gate → process settings → `runstudy.exe` → 3 XML fields → aligned `.npz` + resume ledger) removes boilerplate without hiding capability. See [COMPARISON.md](COMPARISON.md) for the full 5-stage side-by-side breakdown.

| Dimension | Raw Synergy COM (`run_batch_moldflow.py`) | `moldflow-kit` ([examples/run_batch_zh_simple.py](examples/run_batch_zh_simple.py)) |
| --- | --- | --- |
| Total lines (non-empty, non-comment) | 568 (447) | 91 (76, includes CLI flags & quality gate) |
| Moldflow integer IDs to memorize | 11 (`30011`, `40000`, `11002`, `1610`, ...) | 0 (human-readable names in English or Chinese) |
| Exposed low-level quirks | No-paren COM, 16-char Patran slicing, `gbk` regex, `.sdy` lock, exit codes | Hidden inside `moldflow_kit` |
| Direct imports required | `win32com.client`, `subprocess`, `re`, `shutil`, `numpy`, `csv`, `os`, `time`, `traceback` | `moldflow_kit`, `argparse`, `csv`, `os` |
| Validation & quality gate | Separate 53-line `verify_exports.py` | Built-in `verify_npz()` / `验收数据包()` |

Setting fill process conditions shifts from memorizing `TSET 30011` field codes to a single call:

```python
# Before (raw Synergy COM)
prop = synergy.PropertyEditor.FindProperty(30011, 1)
set_double(synergy, prop, 11002, 220.0)
set_double(synergy, prop, 11108, 45.0)
set_double(synergy, prop, 10109, 2)
set_double(synergy, prop, 10100, 1.2)
set_double(synergy, prop, 10310, 1)
set_double(synergy, prop, 10308, 98.0)
synergy.PropertyEditor.CommitChanges("Set process settings")

# After (moldflow-kit)
study.set_process(melt_temp=220.0, mold_temp=45.0, inj_time=1.2, vp_switch_pct=98.0)
```

## 🚀 Quick start

Run online simulations on Windows with a Python 3.8+ environment that has `pywin32` installed and a licensed local copy of Autodesk Moldflow Insight / Synergy. Offline parsing, mesh inspection, and unit tests run on any platform without Moldflow.

**Install**

Install the core package (COM automation, multi-mesh/XML parsers, and `.npz` verification), or add the optional `cad` extra for parametric geometry and LHS sampling.

```bash
python -m pip install -e .
python -m pip install -e ".[cad]"

# Or install directly from GitHub:
python -m pip install "git+https://github.com/txf0101/PyMoldflow.git"
```

**English · End-to-End Simulation**

Create a `Fill+Pack+Warp` study, snap the gate to the nearest mesh node, configure multi-stage packing and cooling, solve via `runstudy.exe`, and export aligned fields plus curves into one `.npz`.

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
    # Optional custom .udb material (non-ASCII paths are auto-copied to ASCII temp):
    # study.set_material("./materials/custom_mat.21000.udb", material_id=14840, db_type="User")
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

**中文 · Bilingual API**

The Chinese interface delegates directly to the same classes. Keep `算例名` and file paths passed to Moldflow ASCII-only (letters, digits, underscores).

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

**CAD + LHS · Parametric DoE**

Generate a parameterized STEP solid and reproducible Latin Hypercube process samples (requires `".[cad]"`). See [examples/quickstart_bilingual.py](examples/quickstart_bilingual.py) and [examples/demo_zh_single_case.py](examples/demo_zh_single_case.py) for complete runnable scripts.

```python
from moldflow_kit import export_step, make_square, sample_lhs

step_path = export_step(make_square(150.0, 2.0), "./work/plate_150.step")
samples = sample_lhs(
    {"melt_temp": (200.0, 240.0), "mold_temp": (30.0, 60.0), "inj_time": (0.5, 2.0)},
    n_samples=12,
    seed=2026,
    decimals={"melt_temp": 1, "mold_temp": 1, "inj_time": 2},
)
```

**Offline · Parsing & Quality Gate**

Inspect mixed 1D/2D/3D Patran meshes, extract XML directly from a solved `.sdy` via `studyrlt.exe`, and validate `.npz` bundles without launching Synergy GUI.

```python
from moldflow_kit import export_xml_via_studyrlt, parse_pat_mesh_all, verify_npz

mesh = parse_pat_mesh_all("./work/out_01/demo_case_01.pat")
# keys: node_ids, coords_mm, beams/beam_ids, triangles/tri_ids, quads/quad_ids, tets/tet_ids

export_xml_via_studyrlt("./work/proj_01/demo_case_01.sdy", result_id=1430, out_xml_path="./p_curve.xml")
print(verify_npz("./work/out_01/demo_case_01.npz"))
```

## ⚙️ Executable Discovery & Official Result IDs

`find_moldflow_exe("runstudy.exe")` (and `"studyrlt.exe"`) resolves binaries in three steps:

1. **Explicit argument** &nbsp;`MoldflowSession(runstudy_exe=r"C:\...\bin\runstudy.exe")`
2. **Environment variables** &nbsp;`MOLDFLOW_RUNSTUDY_EXE`, `MOLDFLOW_STUDYRLT_EXE`, or generic `MOLDFLOW_BIN_DIR`
3. **Auto-scan** &nbsp;System `PATH`, followed by common `C:` / `D:` / `E:` Moldflow Insight install paths sorted newest-first

`constants.py` separates **DualDomain (`ELDT`)** and **3D (`NDDT`)** official IDs from `results.dat` so element and node fields are never mixed:

| Physical field | DualDomain ID (`ELDT`) | 3D ID (`NDDT`) | Kind |
| --- | --- | --- | --- |
| Fill time / V-P pressure / Front temp | `1610` / `1760` / `1770` | `1610` / `1760` / `1770` | Static node (`NDDT`) |
| Frozen layer fraction (transient) | `1490` | `1491` | Transient |
| Volumetric shrinkage | `1480` | `1620` | Static |
| Mold wall temperature (from Cool) | `5111` | `5702` | Static |
| Bulk temp / 3D temp (transient) | `1460` | `1540` | Transient |
| Warpage deflection (3 components) | `6250` | `6250` | Vector node (`NDDT`) |
| Inlet pressure / Clamp force curves | `1430` / `1150` | `1430` / `1150` | XY curve (`NMDT`) |

## 🧪 Tests

The test suite is 100% self-contained using synthetic 1D/2D/3D `.pat` meshes, static/vector/transient/malformed-curve `.xml` files, and normal/short-shot/over-pressure `.npz` bundles (no Moldflow installation required):

```bash
python tests/test_offline.py
```

Set `MOLDFLOW_KIT_REAL_NPZ` to a local `.npz` file path to run an optional regression check on real solver output.

## 📄 License & Disclaimer

**moldflow-kit** is released under the [MIT License](LICENSE).

**Disclaimer** &nbsp;This is an unofficial open-source Python wrapper. It does not bundle Autodesk software, commercial material databases, or proprietary industrial models. Running live simulations requires a legitimately licensed local installation of Autodesk Moldflow Insight / Synergy.
