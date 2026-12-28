<h1 align="center">PyMoldflow (moldflow-kit)</h1>

<p align="center"><strong>Write readable Python for Autodesk Moldflow Insight instead of fighting raw COM and integer codes.</strong></p>

<p align="center"><strong>English</strong> &nbsp;·&nbsp; <a href="README.zh-CN.md">简体中文</a></p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.8%2B-3776AB?logo=python&amp;logoColor=white" alt="Python 3.8+">
  <img src="https://img.shields.io/badge/Windows-COM-0078D4?logo=windows&amp;logoColor=white" alt="Windows COM">
  <img src="https://img.shields.io/badge/Version-0.4.0-12B886" alt="Version 0.4.0">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-F59E0B" alt="License MIT"></a>
</p>

---

## Why

Raw Moldflow Synergy scripting means memorizing integer codes (`30011`, `11002`, `1610`), no-paren COM calls, `.sdy` file locking, 16-char Patran slicing, and GBK XML parsing. This package hides all of that behind one Python API. Full 16-case comparison (**568 lines → 91 lines**): [COMPARISON.md](COMPARISON.md).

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

# After
study.set_process(melt_temp=220.0, mold_temp=45.0, inj_time=1.2, vp_switch_pct=98.0)
```

## Install

```bash
python -m pip install -e .                                      # core
python -m pip install -e ".[cad]"                               # add cadquery + scipy
python -m pip install "git+https://github.com/txf0101/PyMoldflow.git"
```

## Quick start

**Run a simulation** (Windows + `pywin32` + local Moldflow)

```python
from moldflow_kit import MoldflowSession, verify_npz

with MoldflowSession() as mf:
    study = mf.new_study("demo_01", "./plate.step", "./proj_01", analysis_sequence="Fill+Pack+Warp")
    study.set_gate_nearest(x=0.0, y=0.0, z=1.0)
    study.set_process(melt_temp=220.0, mold_temp=45.0, inj_time=1.2,
                      pack_profile_mpa=[(3.0, 50.0), (5.0, 40.0)], cooling_time=15.0)
    study.solve(timeout=300)
    study.export_npz("./out_01/demo_01.npz",
                     fields=("fill_time", "pressure_vp", "temp_front", "weld_lines"),
                     transient_fields=("pressure_transient", "dd_frozen_layer_transient"),
                     vector_fields=("warpage_deflection",),
                     xy_curves=("inlet_pressure_curve", "clamp_force_curve"))

print(verify_npz("./out_01/demo_01.npz"))
```

**Dataset pipeline (DoE → batch solve → audit → clean geometry, v0.4.0)**

```python
from moldflow_kit import (
    audit_dataset,
    build_clean_geom_cache,
    build_thin_plate_dataset,
    run_batch_solve,
)

build_thin_plate_dataset("./my_ds", categories, process_bounds, std_process)
run_batch_solve("./my_ds/manifest_plan.csv", "./my_ds")          # resume + COM auto-reconnect + per-category CSVs
audit_dataset("./my_ds")                                         # integrity & quantile report -> DATASET_SUMMARY.md
build_clean_geom_cache("./my_ds/data_v35/thin_plate_v35_manifest.json", "./my_ds/data_v35/clean_geom_cache")
```

**CAD + LHS (optional)**

```python
from moldflow_kit import export_step, make_square, sample_lhs

export_step(make_square(150.0, 2.0), "./plate.step")
samples = sample_lhs({"melt_temp": (200, 240), "mold_temp": (30, 60), "inj_time": (0.5, 2.0)}, n_samples=12, seed=2026)
```

**Offline parse (no Moldflow needed)**

```python
from moldflow_kit import export_xml_via_studyrlt, parse_pat_mesh_all, verify_npz

mesh = parse_pat_mesh_all("./out_01/demo_01.pat")  # 1D beams, 2D tris/quads, 3D tets
export_xml_via_studyrlt("./proj_01/demo_01.sdy", 1430, "./inlet_p.xml")
print(verify_npz("./out_01/demo_01.npz"))          # OK / SHORT_SHOT / OVER_PRESSURE + warnings
```

## Key details

- `runstudy.exe` / `studyrlt.exe` lookup order: explicit arg → `MOLDFLOW_RUNSTUDY_EXE` / `MOLDFLOW_STUDYRLT_EXE` / `MOLDFLOW_BIN_DIR` → `PATH` and common install dirs.
- Keep `case_id` and paths passed to Moldflow ASCII-only.
- Sequences (`Fill`, `Fill+Pack`, `Fill+Pack+Warp`, `Cool+Flow+Warp`) and custom `.udb` materials (`study.set_material(...)`) are built in; non-ASCII `.udb` paths auto-copy to ASCII temp.
- DualDomain (`ELDT`) and 3D (`NDDT`) result IDs are separated in [constants.py](constants.py) (e.g. frozen layer `1490`/`1491`, shrinkage `1480`/`1620`, mold wall temp `5111`/`5702`).
- v0.4.0 adds surface/gate helpers (`dome_surface_pt`, `gate_on_*`) and declarative DoE planning in [geometry.py](geometry.py), resilient batch execution + dataset auditing in [batch.py](batch.py), and offline Data V3.5 / isotropic 2-ring unfolded geodesic caching in [ml_export.py](ml_export.py) (`export_v35_and_priors` requires `plm_root` or `MOLDFLOW_KIT_PLM_ROOT`).
- A full Chinese API (same implementation) lives in [zh.py](zh.py) — see [README.zh-CN.md](README.zh-CN.md).

## Test & License

```bash
python tests/test_offline.py   # self-contained; no Moldflow required
```

Released under the [MIT License](LICENSE). Unofficial wrapper; contains no Autodesk software or proprietary data. Online runs require a licensed local Moldflow installation.
