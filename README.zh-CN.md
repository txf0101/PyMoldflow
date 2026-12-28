<h1 align="center">PyMoldflow (moldflow-kit)</h1>

<p align="center"><strong>用直白的 Python（支持纯中文接口）驱动 Autodesk Moldflow Insight，告别底层 COM 和数字编号。</strong></p>

<p align="center"><a href="README.md">English</a> &nbsp;·&nbsp; <strong>简体中文</strong></p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.8%2B-3776AB?logo=python&amp;logoColor=white" alt="Python 3.8+">
  <img src="https://img.shields.io/badge/Windows-COM-0078D4?logo=windows&amp;logoColor=white" alt="Windows COM">
  <img src="https://img.shields.io/badge/Version-0.4.0-12B886" alt="Version 0.4.0">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-F59E0B" alt="License MIT"></a>
</p>

---

## 为什么做这个库

直接写 Moldflow Synergy 脚本要背一堆数字编号（`30011`、`11002`、`1610`），还得处理无括号 COM 属性、`.sdy` 文件锁、Patran 16 字符定宽切片和 GBK XML 解析。这个库把这些全藏在里面。同一套 16 案批处理脚本从 **568 行压到 91 行**，完整对照见 [COMPARISON.md](COMPARISON.md)。

```python
# 以前（原始 Synergy COM）
prop = synergy.PropertyEditor.FindProperty(30011, 1)
set_double(synergy, prop, 11002, 220.0)
set_double(synergy, prop, 11108, 45.0)
set_double(synergy, prop, 10109, 2)
set_double(synergy, prop, 10100, 1.2)
set_double(synergy, prop, 10310, 1)
set_double(synergy, prop, 10308, 98.0)
synergy.PropertyEditor.CommitChanges("Set process settings")

# 现在
方案.设置工艺(熔体温度=220.0, 模具温度=45.0, 注射时间=1.2, 切换体积比=98.0)
```

## 安装

```bash
python -m pip install -e .                                      # 基础功能
python -m pip install -e ".[cad]"                               # 含 cadquery + scipy
python -m pip install "git+https://github.com/txf0101/PyMoldflow.git"
```

## 快速开始

**跑一个算例**（需 Windows + `pywin32` + 本机 Moldflow）

```python
from moldflow_kit import 模流会话, 验收数据包

with 模流会话() as 模流:
    方案 = 模流.新建方案("demo_01", "./plate.step", "./proj_01", 分析序列="充填+保压+翘曲")
    方案.自动吸附浇口(x=0.0, y=0.0, z=1.0)
    方案.设置工艺(熔体温度=220.0, 模具温度=45.0, 注射时间=1.2,
                  保压曲线_MPa=[(3.0, 50.0), (5.0, 40.0)], 冷却时间=15.0)
    方案.开始求解(超时秒数=300)
    方案.导出数据包("./out_01/demo_01.npz",
                  物理场=("充填时间", "切换压力", "前沿温度", "熔接线"),
                  瞬态物理场=("瞬态压力", "瞬态冻结层"),
                  矢量物理场=("翘曲变形",),
                  过程曲线=("入口压力曲线", "锁模力曲线"))

print(验收数据包("./out_01/demo_01.npz"))
```

**数据集 DoE 生成、通宵批量求解、全量验收与训练缓存导出（v0.4.0）**

```python
from moldflow_kit import (
    生成薄板数据集清单, 批量求解数据集, 验收并统计数据集,
    导出训练数据与先验缓存, 预计算洁净几何缓存,
)

生成薄板数据集清单(输出目录="./my_ds", 几何分类配置=配置表, 工艺边界=工艺边界, 标准工艺=标准工艺)
批量求解数据集(计划表="./my_ds/manifest_plan.csv", 工作目录="./my_ds")  # 内置断点续跑与 COM 断连自愈
验收并统计数据集(工作目录="./my_ds")                                     # 自动校验并写出 DATASET_SUMMARY.md
导出训练数据与先验缓存(数据源列表=数据源, 输出目录="./my_ds/data_v35")     # 转 Data V3.5 + Hele-Shaw 先验
预计算洁净几何缓存(清单路径="./my_ds/data_v35/thin_plate_v35_manifest.json", 缓存目录="./my_ds/data_v35/clean_geom_cache")
```

**建模 + 拉丁超立方采样（可选）**

```python
from moldflow_kit import 导出STEP, 拉丁超立方采样, 生成方板

导出STEP(生成方板(150.0, 2.0), "./plate.step")
samples = 拉丁超立方采样({"melt_temp": (200, 240), "mold_temp": (30, 60), "inj_time": (0.5, 2.0)}, n_samples=12, seed=2026)
```

**离线解析与体检（无需 Moldflow）**

```python
from moldflow_kit import 离线提取XML, 解析全网格, 验收数据包

mesh = 解析全网格("./out_01/demo_01.pat")          # 同时解析 1D 梁 / 2D 三角与四边 / 3D 四面体
离线提取XML("./proj_01/demo_01.sdy", 1430, "./inlet_p.xml")
print(验收数据包("./out_01/demo_01.npz"))         # 自动判 OK / SHORT_SHOT / OVER_PRESSURE
```

## 关键说明

- `runstudy.exe` / `studyrlt.exe` 查找顺序：传参 → 环境变量 `MOLDFLOW_RUNSTUDY_EXE` / `MOLDFLOW_STUDYRLT_EXE` / `MOLDFLOW_BIN_DIR` → `PATH` 及常见安装目录。
- Python 代码可用中文，但传给 Moldflow 的 `算例名` 和文件路径保持纯英文/数字。
- 内置 `纯充填`、`充填+保压`、`充填+保压+翘曲`、`冷却+充填+保压+翘曲` 序列与自定义 `.udb` 材料切换（`方案.选择材料(...)`，中文路径自动转存）。
- DD 与 3D 官方结果 ID 已在 [constants.py](constants.py) 严格分开（冻结层 `1490`/`1491`、体积收缩 `1480`/`1620`、冷却模壁温度 `5111`/`5702`）。
- v0.4.0 新增：曲面/浇口坐标辅助与声明式 DoE 规划（[geometry.py](geometry.py)）、带断点续跑与 COM 断连自愈的批量引擎及全量验收报告（[batch.py](batch.py)），以及离线 Data V3.5 导出与 2 环展开各向同性洁净几何缓存（[ml_export.py](ml_export.py)，调用 `导出训练数据与先验缓存` 需传入 `plm根目录` 或设置 `MOLDFLOW_KIT_PLM_ROOT`）。
- 完整英文与中文方法映射见 [zh.py](zh.py)，两者共用同一底层实现，可混用。

## 测试与许可

```bash
python tests/test_offline.py   # 全合成自包含测试，不依赖 Moldflow
```

采用 [MIT 许可证](LICENSE)。本项目为非官方封装，不包含任何 Autodesk 软件或私有数据；在线求解需本机正版 Moldflow 环境。
