"""
Moldflow 自动化高层封装：MoldflowSession 与 MoldflowStudy。

把 Synergy COM 接口的零参无括号坑点、自动可执行文件探测、文件锁释放、
`runstudy.exe` 独立求解（含 `try/finally` 清理）、分析序列切换、材料库切换、
保压/冷却多段工艺、全网格解析（1D/2D/3D）与多帧瞬态/翘曲/曲线导出全部封装在内部。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
import numpy as np

from .constants import (
    ANALYSIS_SEQUENCES,
    MESH_TYPE_MAP,
    PROCESS_FIELDS,
    PROP_FILL_PROCESS,
    PROP_INJECTION_LOCATION,
    RESULT_CATALOG,
    RESULT_DATA_IDS,
    find_moldflow_exe,
)
from .parsers import (
    align_fields_to_nodes,
    align_transient_to_ids,
    align_vector_to_nodes,
    find_nearest_node,
    parse_pat_mesh_all,
    parse_xml_nodal,
    parse_xml_transient,
    parse_xml_vector,
    parse_xml_xy_curve,
)


def _set_double(synergy, prop, fid: int, val: float):
    """内部工具：通过 Synergy DoubleArray 向指定字段编号写入单个浮点值。"""
    arr = synergy.CreateDoubleArray  # pywin32 晚绑定无参 COM 方法不加括号
    arr.AddDouble(float(val))
    prop.FieldValues(int(fid), arr)


def _set_double_list(synergy, prop, fid: int, vals):
    """内部工具：向表格型字段（如多段保压曲线 10702 / 10707）写入一组浮点值。"""
    arr = synergy.CreateDoubleArray
    for v in vals:
        arr.AddDouble(float(v))
    prop.FieldValues(int(fid), arr)


def _close_active_cleanly(synergy):
    """内部工具：安全保存并关闭当前打开的 Study 与 Project，释放 .sdy 文件锁。"""
    try:
        sd = synergy.StudyDoc
        if sd is not None:
            try:
                _ = sd.Save
            except Exception:
                pass
            _ = sd.Close
    except Exception:
        pass
    try:
        proj = synergy.Project
        if proj is not None:
            _ = proj.Close
    except Exception:
        pass


class MoldflowSession:
    """
    管理 Moldflow Synergy COM 连接与求解器路径的上下文管理器。

    示例:
        with MoldflowSession() as mf:
            study = mf.new_study("case01", step_path="plate.step", project_dir="projects/case01")
            ...
    """

    def __init__(
        self,
        units: str = "Metric",
        runstudy_exe: str | None = None,
        studyrlt_exe: str | None = None,
    ):
        self.units = units
        self._runstudy_override = runstudy_exe
        self._studyrlt_override = studyrlt_exe
        self.runstudy_exe = runstudy_exe  # 真正求解时若为 None 再自动探测
        self.studyrlt_exe = studyrlt_exe
        self.synergy = None

    def get_runstudy_exe(self) -> str:
        if self.runstudy_exe and os.path.isfile(self.runstudy_exe):
            return self.runstudy_exe
        self.runstudy_exe = find_moldflow_exe("runstudy.exe", explicit_path=self._runstudy_override)
        return self.runstudy_exe

    def get_studyrlt_exe(self) -> str:
        if self.studyrlt_exe and os.path.isfile(self.studyrlt_exe):
            return self.studyrlt_exe
        self.studyrlt_exe = find_moldflow_exe("studyrlt.exe", explicit_path=self._studyrlt_override)
        return self.studyrlt_exe

    def connect(self):
        import win32com.client
        self.synergy = win32com.client.Dispatch("synergy.Synergy")
        self.synergy.SetUnits(self.units)
        return self

    def close(self):
        if self.synergy is not None:
            _close_active_cleanly(self.synergy)

    def __enter__(self):
        return self.connect()

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
        return False

    def new_study(
        self,
        case_id: str,
        step_path: str,
        project_dir: str,
        mesh_type: str = "DualDomain",
        analysis_sequence: str = "Fill",
        edge_length: float = 4.0,
        clean_existing: bool = True,
    ) -> "MoldflowStudy":
        """新建工程、导入 STEP 并自动划分网格，返回 MoldflowStudy 对象。"""
        if self.synergy is None:
            self.connect()
        syn = self.synergy
        _close_active_cleanly(syn)

        if clean_existing and os.path.exists(project_dir):
            shutil.rmtree(project_dir, ignore_errors=True)
        os.makedirs(project_dir, exist_ok=True)

        syn.SetUnits(self.units)
        syn.NewProject(case_id, os.path.abspath(project_dir))

        api_mesh_type = MESH_TYPE_MAP.get(mesh_type, mesh_type)
        imp = syn.ImportOptions
        imp.MeshType = api_mesh_type
        imp.Units = "mm"
        imp.UseMDL = True
        ok = syn.ImportFile(os.path.abspath(step_path), imp, False)
        if not ok:
            raise RuntimeError(f"ImportFile failed: {step_path}")

        sd = syn.StudyDoc
        sd.AnalysisSequence = ANALYSIS_SEQUENCES.get(analysis_sequence, analysis_sequence)

        dm = syn.DiagnosisManager
        ms = dm.GetMeshSummary(False)
        if int(ms.NodesCount) == 0:
            mg = syn.MeshGenerator
            mg.EdgeLength = float(edge_length)
            _ = mg.Generate
            ms = dm.GetMeshSummary(False)
        if int(ms.NodesCount) == 0:
            raise RuntimeError(f"Mesh generation produced 0 nodes for {case_id}")

        return MoldflowStudy(
            session=self,
            case_id=case_id,
            project_dir=os.path.abspath(project_dir),
            sdy_name=sd.StudyName,
        )

    def open_study(self, mpi_path: str, case_id: str | None = None) -> "MoldflowStudy":
        """打开已有的 Moldflow 工程 (.mpi) 及其首个方案。"""
        if self.synergy is None:
            self.connect()
        syn = self.synergy
        _close_active_cleanly(syn)

        mpi_abs = os.path.abspath(mpi_path)
        syn.OpenProject(mpi_abs)
        proj = syn.Project
        study_display = proj.GetFirstStudyName
        proj.OpenItemByName(study_display, "Study")
        sd = syn.StudyDoc

        cid = case_id or os.path.splitext(os.path.basename(mpi_abs))[0]
        return MoldflowStudy(
            session=self,
            case_id=cid,
            project_dir=os.path.dirname(mpi_abs),
            sdy_name=sd.StudyName,
        )


class MoldflowStudy:
    """单个 Moldflow 方案的高层操作接口。"""

    def __init__(self, session: MoldflowSession, case_id: str, project_dir: str, sdy_name: str):
        self.session = session
        self.case_id = case_id
        self.project_dir = project_dir
        self.sdy_name = sdy_name
        self.mpi_path = os.path.join(project_dir, f"{case_id}.mpi")
        self.sdy_path = os.path.join(project_dir, sdy_name)

        self._mesh_data: dict[str, np.ndarray] | None = None
        self._node_ids: np.ndarray | None = None
        self._coords_mm: np.ndarray | None = None
        self._tris: np.ndarray | None = None
        self._pat_path: str | None = None
        self._gate_info: dict | None = None
        self._process_info: dict = {}

    @property
    def _syn(self):
        return self.session.synergy

    def set_analysis_sequence(self, sequence: str) -> str:
        """设置分析序列（支持 Fill / Flow / Fill+Pack / Fill+Pack+Warp / Cool+Flow+Warp 等）。"""
        mapped = ANALYSIS_SEQUENCES.get(sequence, sequence)
        sd = self._syn.StudyDoc
        sd.AnalysisSequence = mapped
        return str(sd.AnalysisSequence)

    def set_material(
        self,
        db_file: str,
        material_id: int,
        db_type: str = "User",
        shot_index: int = 0,
    ) -> bool:
        """
        从系统库或本地 `.udb` 文件切换材料。
        若本地 `.udb` 路径含中文/非 ASCII 字符，会自动复制到纯 ASCII 临时路径以防 Moldflow 拒读。
        """
        target_db = db_file
        tmp_copy = None
        if os.path.isfile(db_file):
            abs_db = os.path.abspath(db_file)
            if not abs_db.isascii():
                tmp_dir = tempfile.mkdtemp(prefix="mf_udb_")
                tmp_copy = os.path.join(tmp_dir, "custom_mat.21000.udb")
                shutil.copy2(abs_db, tmp_copy)
                target_db = tmp_copy
            else:
                target_db = abs_db

        try:
            ok = bool(self._syn.MaterialSelector.Select(target_db, db_type, int(material_id), int(shot_index)))
        finally:
            if tmp_copy and os.path.exists(tmp_copy):
                shutil.rmtree(os.path.dirname(tmp_copy), ignore_errors=True)

        if not ok:
            raise RuntimeError(
                f"MaterialSelector.Select 返回 False（db={db_file}, type={db_type}, id={material_id}）。"
                f"请确认数据库文件、材料 ID 与 db_type（User/System）匹配。"
            )
        return True

    def mesh_summary(self) -> dict:
        """获取当前网格质量摘要。"""
        ms = self._syn.DiagnosisManager.GetMeshSummary(False)
        return {
            "n_nodes": int(ms.NodesCount),
            "n_tris": int(ms.TrianglesCount),
            "max_aspect_ratio": round(float(ms.MaxAspectRatio), 3),
            "match_ratio_pct": round(float(ms.MatchRatio) * 100.0, 2),
        }

    def export_pat(self, pat_path: str):
        """导出 Patran 网格 (*.pat) 并解析缓存全量单元（1D Beam / 2D Tri/Quad / 3D Tet4）。"""
        abs_pat = os.path.abspath(pat_path)
        os.makedirs(os.path.dirname(abs_pat), exist_ok=True)
        ok = self._syn.Project.ExportModel(abs_pat)
        if not ok or not os.path.exists(abs_pat):
            raise RuntimeError(f"ExportModel .pat failed: {abs_pat}")
        self._mesh_data = parse_pat_mesh_all(abs_pat)
        self._node_ids = self._mesh_data["node_ids"]
        self._coords_mm = self._mesh_data["coords_mm"]
        self._tris = self._mesh_data["triangles"]
        self._pat_path = abs_pat
        return self._node_ids, self._coords_mm, self._tris

    def set_gate_node(self, node_id: int, direction=(0.0, 0.0, -1.0)):
        """在指定 Moldflow 节点编号上创建注射位置（浇口）。"""
        syn = self._syn
        sd = syn.StudyDoc
        el = sd.CreateEntityList
        el.SelectFromString(f"N{int(node_id)}")
        node_ent = el.Entity(0)

        vec = syn.CreateVector
        vec.SetXYZ(float(direction[0]), float(direction[1]), float(direction[2]))

        pe = syn.PropertyEditor
        inj_prop = pe.FindProperty(PROP_INJECTION_LOCATION, 1)
        syn.BoundaryConditions.CreateNDBC(node_ent, vec, PROP_INJECTION_LOCATION, inj_prop)

    def set_gate_nearest(
        self,
        x: float,
        y: float,
        z: float,
        pat_path: str | None = None,
        direction=(0.0, 0.0, -1.0),
    ) -> dict:
        """自动导出 .pat（若尚未缓存）并将浇口吸附到离 (x, y, z) 最近的真实网格节点。"""
        if self._node_ids is None:
            p = pat_path or os.path.join(self.project_dir, f"{self.case_id}.pat")
            self.export_pat(p)

        nid, actual_xyz, err, _ = find_nearest_node(self._node_ids, self._coords_mm, (x, y, z))
        self.set_gate_node(nid, direction=direction)
        self._gate_info = {
            "gate_node_id": nid,
            "gate_xyz_mm": actual_xyz,
            "snap_err_mm": err,
        }
        return self._gate_info

    def set_process(
        self,
        melt_temp: float | None = None,
        mold_temp: float | None = None,
        inj_time: float | None = None,
        vp_switch_pct: float | None = 98.0,
        mold_cavity_temp: float | None = None,
        mold_core_temp: float | None = None,
        pack_profile_mpa: list[tuple[float, float]] | None = None,
        pack_profile_pct: list[tuple[float, float]] | None = None,
        cooling_time: float | None = None,
        mold_open_time: float | None = None,
        cycle_time: float | None = None,
    ):
        """
        用直觉化参数名设置充填 / 保压 / 冷却工艺条件（自动查表写入 TSET 30011 并提交）。

        说明：
          - `pack_profile_mpa` / `pack_profile_pct`: 列表 `[(持续时间_s, 压力值), ...]`
            （分别对应绝对压力 MPa 与 %充填压力）。
          - `mold_cavity_temp` / `mold_core_temp`: 型腔与型芯分侧设定模温。
        """
        syn = self._syn
        pe = syn.PropertyEditor
        prop = pe.FindProperty(PROP_FILL_PROCESS, 1)

        if melt_temp is not None:
            _set_double(syn, prop, PROCESS_FIELDS["melt_temp"], melt_temp)
            self._process_info["melt_temp_c"] = float(melt_temp)

        if mold_cavity_temp is not None or mold_core_temp is not None:
            _set_double(syn, prop, PROCESS_FIELDS["mold_temp_mode"], 2)
            if mold_cavity_temp is not None:
                _set_double(syn, prop, PROCESS_FIELDS["mold_cavity_temp"], mold_cavity_temp)
                self._process_info["mold_cavity_temp_c"] = float(mold_cavity_temp)
            if mold_core_temp is not None:
                _set_double(syn, prop, PROCESS_FIELDS["mold_core_temp"], mold_core_temp)
                self._process_info["mold_core_temp_c"] = float(mold_core_temp)
        elif mold_temp is not None:
            _set_double(syn, prop, PROCESS_FIELDS["mold_temp_mode"], 1)
            _set_double(syn, prop, PROCESS_FIELDS["mold_temp"], mold_temp)
            self._process_info["mold_temp_c"] = float(mold_temp)

        if inj_time is not None:
            _set_double(syn, prop, PROCESS_FIELDS["fill_control_mode"], 2)
            _set_double(syn, prop, PROCESS_FIELDS["inj_time"], inj_time)
            self._process_info["inj_time_s"] = float(inj_time)

        if vp_switch_pct is not None:
            _set_double(syn, prop, PROCESS_FIELDS["vp_switch_mode"], 1)
            _set_double(syn, prop, PROCESS_FIELDS["vp_switch_pct"], vp_switch_pct)
            self._process_info["vp_switch_pct"] = float(vp_switch_pct)

        if pack_profile_mpa is not None and pack_profile_pct is not None:
            raise ValueError("pack_profile_mpa 与 pack_profile_pct 不能同时指定")
        if pack_profile_mpa is not None:
            flat = [v for dt, p in pack_profile_mpa for v in (float(dt), float(p))]
            _set_double(syn, prop, PROCESS_FIELDS["pack_control_mode"], 4)  # Packing pressure vs time
            _set_double_list(syn, prop, PROCESS_FIELDS["pack_profile_mpa"], flat)
            self._process_info["pack_profile_mpa"] = np.array(pack_profile_mpa, dtype=np.float32)
        elif pack_profile_pct is not None:
            flat = [v for dt, p in pack_profile_pct for v in (float(dt), float(p))]
            _set_double(syn, prop, PROCESS_FIELDS["pack_control_mode"], 5)  # %Filling pressure vs time
            _set_double_list(syn, prop, PROCESS_FIELDS["pack_profile_pct"], flat)
            self._process_info["pack_profile_pct"] = np.array(pack_profile_pct, dtype=np.float32)

        if cooling_time is not None:
            _set_double(syn, prop, PROCESS_FIELDS["cooling_time_mode"], 1)
            _set_double(syn, prop, PROCESS_FIELDS["cooling_time"], cooling_time)
            self._process_info["cooling_time_s"] = float(cooling_time)

        if mold_open_time is not None:
            _set_double(syn, prop, PROCESS_FIELDS["mold_open_time"], mold_open_time)
            self._process_info["mold_open_time_s"] = float(mold_open_time)

        if cycle_time is not None:
            _set_double(syn, prop, PROCESS_FIELDS["cycle_time_mode"], 1)
            _set_double(syn, prop, PROCESS_FIELDS["cycle_time"], cycle_time)
            self._process_info["cycle_time_s"] = float(cycle_time)

        pe.CommitChanges("Set process settings via moldflow_kit")

    def solve(self, timeout: int = 300, temp_dir: str | None = None) -> dict:
        """
        保存并关闭工程释放文件锁 -> 自动探测并调独立命令行 runstudy.exe 求解 -> 重新打开工程。
        使用 `try/finally` 确保超时或异常时也会清理临时目录。
        """
        syn = self._syn
        runstudy_exe = self.session.get_runstudy_exe()
        _ = syn.StudyDoc.Save
        _close_active_cleanly(syn)

        t0 = time.time()
        tdir = temp_dir or os.path.join(self.project_dir, "_tmp_solve")
        os.makedirs(tdir, exist_ok=True)
        log_path = os.path.join(self.project_dir, "runstudy.log")

        proc = None
        try:
            with open(log_path, "w", encoding="utf-8", errors="replace") as lf:
                proc = subprocess.Popen(
                    [runstudy_exe, "-temp", tdir, self.sdy_path],
                    stdout=lf,
                    stderr=lf,
                    stdin=subprocess.DEVNULL,
                    close_fds=True,
                )
                rc = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            if proc is not None:
                proc.kill()
            raise TimeoutError(f"runstudy 求解超过 {timeout} 秒超时，日志见 {log_path}")
        finally:
            shutil.rmtree(tdir, ignore_errors=True)

        solve_sec = round(time.time() - t0, 1)

        with open(log_path, "r", encoding="utf-8", errors="replace") as lf:
            log_txt = lf.read()
        if rc != 0 and "has completed successfully" not in log_txt:
            raise RuntimeError(f"runstudy failed (rc={rc}), see {log_path}")

        syn.OpenProject(self.mpi_path)
        proj = syn.Project
        study_display = proj.GetFirstStudyName
        proj.OpenItemByName(study_display, "Study")

        return {"solve_sec": solve_sec, "return_code": rc, "log_path": log_path}

    def _resolve_field(self, field) -> tuple[str, int, dict | None]:
        if isinstance(field, int):
            return f"data_{field}", field, None
        if field not in RESULT_CATALOG:
            raise KeyError(
                f"未知物理场名称 '{field}'。可选名称: {list(RESULT_CATALOG.keys())}"
            )
        meta = RESULT_CATALOG[field]
        return field, int(meta["id"]), meta

    def _save_xml(self, fname: str, did: int, out_dir: str) -> str:
        os.makedirs(out_dir, exist_ok=True)
        xml_path = os.path.join(out_dir, f"{self.case_id}_{fname}.xml")
        ok = self._syn.PlotManager.SaveResultDataInXML2(did, os.path.abspath(xml_path), self.session.units)
        if not ok or not os.path.exists(xml_path):
            raise RuntimeError(f"Export XML failed for {fname} (DataID={did})")
        return xml_path

    def export_fields(self, fields: list | tuple, out_dir: str) -> dict[str, dict[int, float]]:
        """导出单帧标量场 XML 并解析为 `{name: {entity_id: value}}`。"""
        parsed = {}
        for f in fields:
            fname, did, _ = self._resolve_field(f)
            xml_path = self._save_xml(fname, did, out_dir)
            parsed[fname] = parse_xml_nodal(xml_path)
        return parsed

    def export_vector_field(self, field, out_dir: str, n_comp: int = 3) -> np.ndarray:
        """导出并对齐单帧矢量场（如 6250 翘曲变形三维位移），返回 `[N, n_comp]`。"""
        if self._node_ids is None:
            self.export_pat(os.path.join(out_dir, f"{self.case_id}.pat"))
        fname, did, meta = self._resolve_field(field)
        comps = int(meta["n_comp"]) if meta else n_comp
        xml_path = self._save_xml(fname, did, out_dir)
        vec_map = parse_xml_vector(xml_path, n_comp=comps)
        return align_vector_to_nodes(self._node_ids, vec_map, n_comp=comps)

    def export_transient_field(self, field, out_dir: str, fill_value: float = np.nan) -> tuple[np.ndarray, np.ndarray]:
        """导出并对齐多帧瞬态场 XML，返回 `(times_s[T], values[T, N_entity])`。"""
        if self._mesh_data is None:
            self.export_pat(os.path.join(out_dir, f"{self.case_id}.pat"))
        fname, did, meta = self._resolve_field(field)
        xml_path = self._save_xml(fname, did, out_dir)
        times_s, frames = parse_xml_transient(xml_path)
        entity = meta["entity"] if meta else "node"
        if entity == "elem":
            entity_ids = self._mesh_data["tri_ids"] if len(self._mesh_data["tri_ids"]) > 0 else self._mesh_data["tet_ids"]
        elif entity == "beam":
            entity_ids = self._mesh_data["beam_ids"]
        else:
            entity_ids = self._node_ids
        return align_transient_to_ids(entity_ids, times_s, frames, fill_value=fill_value)

    def export_xy_curve(self, field, out_dir: str) -> np.ndarray:
        """导出并解析 NMDT XY 曲线（如 1430 入口压力曲线、1150 锁模力曲线），返回 `[K, 2]`。"""
        fname, did, _ = self._resolve_field(field)
        xml_path = self._save_xml(fname, did, out_dir)
        return parse_xml_xy_curve(xml_path)

    def export_npz(
        self,
        npz_path: str,
        fields=("fill_time", "pressure_vp", "temp_front"),
        transient_fields=(),
        vector_fields=(),
        xy_curves=(),
        extra_meta: dict | None = None,
        save_pat_in_out_dir: bool = True,
        include_all_elements: bool = True,
    ) -> dict:
        """
        一键导出静态/瞬态/矢量结果场与 XY 曲线，按 `.pat` 节点/单元顺序严格对齐，
        同步归档 `.pat` 到输出目录并压缩打包为训练就绪的 `.npz`。
        """
        out_dir = os.path.dirname(os.path.abspath(npz_path))
        os.makedirs(out_dir, exist_ok=True)

        target_pat = os.path.join(out_dir, f"{self.case_id}.pat")
        if self._mesh_data is None:
            self.export_pat(target_pat)
        elif save_pat_in_out_dir and self._pat_path and os.path.abspath(self._pat_path) != os.path.abspath(target_pat):
            shutil.copy2(self._pat_path, target_pat)
            self._pat_path = target_pat

        payload: dict = {
            "node_ids": self._node_ids,
            "coords_mm": self._coords_mm.astype(np.float32),
            "triangles": self._tris,
        }
        if include_all_elements and self._mesh_data is not None:
            for k in ("tri_ids", "beams", "beam_ids", "quads", "quad_ids", "tets", "tet_ids"):
                arr = self._mesh_data.get(k)
                if arr is not None and len(arr) > 0:
                    payload[k] = arr

        if self._gate_info is not None:
            payload["gate_node_id"] = np.int32(self._gate_info["gate_node_id"])
            payload["gate_xyz_mm"] = np.array(self._gate_info["gate_xyz_mm"], dtype=np.float32)

        for k, v in self._process_info.items():
            payload[k] = np.asarray(v, dtype=np.float32)

        exported_names: list[str] = []

        # 1. 静态标量场
        if fields:
            parsed = self.export_fields(fields, out_dir)
            for fname, val_map in parsed.items():
                meta = RESULT_CATALOG.get(fname)
                entity = meta["entity"] if meta else "node"
                npz_key = meta["npz_key"] if meta else fname
                if entity == "elem" and self._mesh_data is not None:
                    eids = self._mesh_data["tri_ids"] if len(self._mesh_data["tri_ids"]) > 0 else self._mesh_data["tet_ids"]
                    payload[npz_key] = align_fields_to_nodes(eids, {npz_key: val_map})[npz_key]
                else:
                    payload[npz_key] = align_fields_to_nodes(self._node_ids, {npz_key: val_map})[npz_key]
                exported_names.append(fname)

        # 2. 矢量场（如 6250 翘曲三维位移）
        for vf in vector_fields:
            fname, _, meta = self._resolve_field(vf)
            npz_key = meta["npz_key"] if meta else fname
            payload[npz_key] = self.export_vector_field(vf, out_dir)
            exported_names.append(fname)

        # 3. 瞬态多帧场（如 1180 / 1460 / 1490 / 1491）
        for tf in transient_fields:
            fname, _, meta = self._resolve_field(tf)
            npz_key = meta["npz_key"] if meta else fname
            times_s, values = self.export_transient_field(tf, out_dir)
            payload[f"{npz_key}_times_s"] = times_s
            payload[npz_key] = values
            exported_names.append(fname)

        # 4. XY 曲线（如 1430 / 1150）
        for cf in xy_curves:
            fname, _, meta = self._resolve_field(cf)
            npz_key = meta["npz_key"] if meta else fname
            payload[npz_key] = self.export_xy_curve(cf, out_dir).astype(np.float32)
            exported_names.append(fname)

        if extra_meta:
            for k, v in extra_meta.items():
                payload[k] = np.asarray(v)

        np.savez_compressed(npz_path, **payload)
        return {"npz_path": npz_path, "n_nodes": int(len(self._node_ids)), "fields": exported_names}

    def close(self):
        """安全关闭当前方案与工程。"""
        _close_active_cleanly(self._syn)
