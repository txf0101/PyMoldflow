# Moldflow 批量求解脚本对照：原版底层写法 vs `moldflow_kit` 中文写法

本对照面向同一项任务：读取 `manifest_plan.csv` 中的 16 个薄板算例，完成“导入 STEP → 双层面网格 → 浇口吸附 → 设定工艺 → `runstudy.exe` 求解 → 导出 3 个节点场 → 对齐打包 `.npz` → 验收与台账断点续跑”。

完整对照文件：

- 原版底层脚本（568 行，另需独立验收脚本 `verify_exports.py` 53 行）：直接调用 `win32com.client`、`subprocess` 与手写解析逻辑的 `run_batch_moldflow.py`
- 中文简化脚本（内置质量门禁验收）：[examples/run_batch_zh_simple.py](examples/run_batch_zh_simple.py)
- 单算例中文示例：[examples/demo_zh_single_case.py](examples/demo_zh_single_case.py)

## 一、核心维度对比

| 对比维度 | 原版底层脚本 (`run_batch_moldflow.py`) | 简化中文脚本 (`run_batch_zh_simple.py`) |
| --- | --- | --- |
| 总代码行数（含空行与注释） | 568 行（非空非注释 447 行） | 91 行（非空非注释 76 行，含命令行参数与质量门禁） |
| 需记忆的 Moldflow 内部编号 | 11 个（表号 `30011` / `40000`、字段 `11002` / `11108` / `10109` / `10100` / `10310` / `10308`、结果 `1610` / `1760` / `1770`） | 0 个（全部用 `"充填时间"`、`"熔体温度"` 等名称） |
| 暴露的底层细节 | `pywin32` 无参属性不加括号、`.pat` Fortran 16 字符定宽切片与米转毫米、`gbk` XML 正则、`.sdy` 释锁、`subprocess` 调 `runstudy.exe` 与异常退出码兜底、节点 ID 对齐 | 全部隐藏在 `moldflow_kit` 包内部 |
| 依赖的直接模块 | `win32com.client`、`subprocess`、`re`、`shutil`、`numpy`、`csv`、`os`、`time`、`traceback` | `moldflow_kit`、`argparse`、`csv`、`os` |
| 新手修改参数成本 | 需先定位 `PropertyEditor` 数字字段与 `RESULT_FIELDS` DataID | 直接改中文参数名与数值 |
| 结果验收 | 需另跑 `verify_exports.py` | 循环内直接调用 `验收数据包()` |

## 二、5 个关键环节逐段对照

### 1. 连接软件、建方案并导入 STEP

原版（`run_batch_moldflow.py`）：需手动管理 `Dispatch`、单位、清理工程目录、COM 导入选项、`Fusion` 旧名称及兜底重划网格。

```python
synergy = win32com.client.Dispatch("synergy.Synergy")
synergy.SetUnits("Metric")
synergy.NewProject(cid, proj_dir)

imp = synergy.ImportOptions
imp.MeshType = "Fusion"
imp.Units = "mm"
imp.UseMDL = True
ok_imp = synergy.ImportFile(step_path, imp, False)
if not ok_imp:
    raise RuntimeError(f"ImportFile failed for {step_path}")

sd = synergy.StudyDoc
sd.AnalysisSequence = "Fill"

dm = synergy.DiagnosisManager
ms = dm.GetMeshSummary(False)
if int(ms.NodesCount) == 0:
    mg = synergy.MeshGenerator
    mg.EdgeLength = 4.0
    _ = mg.Generate  # COM 无参方法不加括号
```

中文简化版（`run_batch_zh_simple.py`）：

```python
with 模流会话() as 模流:
    方案 = 模流.新建方案(cid, 模型路径=任务["step_path"], 工程目录=os.path.join(工程根目录, cid), 网格类型="双层面")
```

### 2. 查找最近节点并放置浇口

原版（`run_batch_moldflow.py`）：需自行导出 `.pat`、手写定宽切片解析与米转毫米、计算欧氏距离、再用 `EntityList` 语法和向量创建边界条件。

```python
pat_path = os.path.join(out_dir, f"{cid}.pat")
synergy.Project.ExportModel(pat_path)
node_ids, coords_mm, tris = parse_pat_mesh(pat_path)  # 需自行实现 16 字符定宽切片
dists = np.linalg.norm(coords_mm - np.array([tx, ty, tz]), axis=1)
gate_nid = int(node_ids[int(np.argmin(dists))])

el = sd.CreateEntityList
el.SelectFromString(f"N{gate_nid}")
node_ent = el.Entity(0)
vec = synergy.CreateVector
vec.SetXYZ(0.0, 0.0, -1.0)
inj_prop = pe.FindProperty(40000, 1)
synergy.BoundaryConditions.CreateNDBC(node_ent, vec, 40000, inj_prop)
```

中文简化版（`run_batch_zh_simple.py`）：

```python
方案.自动吸附浇口(float(任务["target_gate_x"]), float(任务["target_gate_y"]), float(任务["target_gate_z"]))
```

### 3. 写入熔温、模温、注射时间与 V/P 切换

原版（`run_batch_moldflow.py`）：需记牢属性表号 `30011`、六个字段 `fid`、用 `DoubleArray` 包装单个浮点，最后手动 `CommitChanges`。

```python
pe = synergy.PropertyEditor
prop = pe.FindProperty(30011, 1)
set_double(synergy, prop, 11002, melt_temp)
set_double(synergy, prop, 11108, mold_temp)
set_double(synergy, prop, 10109, 2)
set_double(synergy, prop, 10100, inj_time)
set_double(synergy, prop, 10310, 1)
set_double(synergy, prop, 10308, 98.0)
pe.CommitChanges("Set process settings")
```

中文简化版（`run_batch_zh_simple.py`）：

```python
方案.设置工艺(熔体温度=float(任务["melt_temp"]), 模具温度=float(任务["mold_temp"]), 注射时间=float(任务["inj_time"]), 切换体积比=98.0)
```

### 4. 关闭工程释锁并调用 `runstudy.exe` 求解

原版（`run_batch_moldflow.py`）：需记住无括号 `sd.Save` / `sd.Close` / `proj.Close` 释锁，用 `subprocess.Popen` 启动独立求解器、管理临时目录、写日志并做退出码 + 日志关键字双重判定。

```python
sdy_path = os.path.join(proj_dir, sd.StudyName)
_ = sd.Save
close_active_cleanly(synergy)

with open(rlog_path, "w", encoding="utf-8", errors="replace") as lf:
    proc = subprocess.Popen(
        [RUNSTUDY, "-temp", tmp_dir, sdy_path],
        stdout=lf, stderr=lf, stdin=subprocess.DEVNULL, close_fds=True,
    )
    rc = proc.wait(timeout=300)
shutil.rmtree(tmp_dir, ignore_errors=True)
if rc != 0 and "has completed successfully" not in rlog_txt:
    raise RuntimeError(f"runstudy rc={rc}")
```

中文简化版（`run_batch_zh_simple.py`）：

```python
求解 = 方案.开始求解(超时秒数=300)
```

### 5. 导出 3 个物理场、对齐打包 `.npz` 与验收

原版（`run_batch_moldflow.py`）：需重新打开 `.mpi` 与方案、逐个按 DataID (`1610`/`1760`/`1770`) 导出 XML、用 `gbk` 正则解析、手写循环按 `node_ids` 对齐预填 `NaN`、保存压缩包，之后还要另跑 `verify_exports.py`。

```python
synergy.OpenProject(mpi_path)
proj = synergy.Project
proj.OpenItemByName(proj.GetFirstStudyName, "Study")
pm = synergy.PlotManager

for fname, did in [("fill_time", 1610), ("pressure_vp", 1760), ("temp_front", 1770)]:
    xml_path = os.path.join(out_dir, f"{cid}_{fname}.xml")
    pm.SaveResultDataInXML2(did, xml_path, "Metric")
    parsed_fields[fname] = parse_moldflow_xml_nodal(xml_path)

# 再手写数组对齐与 np.savez_compressed(...)，完成后另跑 verify_exports.py
```

中文简化版（`run_batch_zh_simple.py`）：

```python
方案.导出数据包(输出包, 物理场=("充填时间", "切换压力", "前沿温度"), 附加信息={"thickness_mm": float(任务["thickness"])})
报告 = 验收数据包(输出包)
```

## 三、说明

- 封装并不是把复杂度变没了，而是把 COM 细节、数字编号表、`runstudy.exe` 调度和解析逻辑**一次性沉淀到 `moldflow_kit` 包内**，让业务层批量脚本只保留“读参数 → 建方案 → 放浇口 → 设工艺 → 求解 → 导出验收”。
- 运行环境提醒：Windows 下连接 Moldflow 在线求解需使用装有 `pywin32` 的 Python 环境；传入 Moldflow 的算例名和文件路径保持纯英文/数字。
- `examples/run_batch_zh_simple.py` 默认写入 `./work_batch/`，可通过 `--plan` 与 `--work-dir` 指定路径；单算例示例见 [examples/demo_zh_single_case.py](examples/demo_zh_single_case.py)。
