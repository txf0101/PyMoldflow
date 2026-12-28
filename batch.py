"""
moldflow_kit 批量求解、台账断点续跑、COM 断连自愈与全量数据集验收引擎。

将多案批处理中的工程杂活沉淀到库内，让上层业务脚本只保留参数与单行调用。
"""

from __future__ import annotations

import collections
import csv
import datetime
import os
import time
import traceback
from typing import Callable, Iterable, Sequence

import numpy as np

from .parsers import verify_npz
from .session import MoldflowSession

LEDGER_COLUMNS = [
    "case_id", "category", "category_zh", "sub_type", "dims", "thickness", "gate_tag",
    "gate_node_id", "gate_x", "gate_y", "gate_z", "gate_snap_err_mm",
    "material", "melt_temp", "mold_temp", "inj_time",
    "n_nodes", "n_tris", "max_aspect_ratio", "match_ratio_pct",
    "filled_node_pct", "max_fill_time_s", "max_pressure_vp_mpa",
    "min_temp_front_c", "max_temp_front_c", "solve_sec", "total_sec",
    "status", "notes", "npz_path",
]

DEFAULT_REQUIRED_KEYS = {
    "node_ids", "coords_mm", "triangles", "gate_node_id", "gate_xyz_mm",
    "melt_temp_c", "mold_temp_c", "inj_time_s",
    "fill_time_s", "pressure_vp_mpa", "temp_front_c",
    "inlet_pressure_curve", "clamp_force_curve",
    "category", "sub_type", "gate_tag", "thickness_mm",
}


def _now_str() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _read_ledger(ledger_path: str) -> dict[str, dict]:
    if not os.path.exists(ledger_path):
        return {}
    with open(ledger_path, "r", encoding="utf-8-sig") as f:
        return {row["case_id"]: row for row in csv.DictReader(f)}


def _save_ledger_and_categories(
    ledger_path: str,
    exports_root: str,
    records: dict[str, dict],
    order: Sequence[str],
) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(ledger_path)), exist_ok=True)
    with open(ledger_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=LEDGER_COLUMNS)
        w.writeheader()
        for cid in order:
            if cid in records:
                w.writerow({k: records[cid].get(k, "") for k in LEDGER_COLUMNS})

    by_cat: dict[str, list[dict]] = {}
    for cid in order:
        if cid in records and records[cid].get("category"):
            by_cat.setdefault(records[cid]["category"], []).append(records[cid])
    for cat, rows in by_cat.items():
        cat_dir = os.path.join(exports_root, cat)
        os.makedirs(cat_dir, exist_ok=True)
        cat_csv = os.path.join(cat_dir, "category_manifest.csv")
        with open(cat_csv, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=LEDGER_COLUMNS)
            w.writeheader()
            for r in rows:
                w.writerow({k: r.get(k, "") for k in LEDGER_COLUMNS})


def _dir_size_gb(path: str) -> float:
    if not os.path.isdir(path):
        return 0.0
    total = 0
    for root, _, files in os.walk(path):
        for fn in files:
            total += os.path.getsize(os.path.join(root, fn))
    return total / (1024 ** 3)


def _solve_one_case(
    session,
    task: dict,
    projects_root: str,
    exports_root: str,
    mesh_type: str,
    analysis_sequence: str,
    edge_length: float,
    fields: Sequence[str],
    xy_curves: Sequence[str],
    timeout: int,
) -> dict:
    cid = task["case_id"]
    cat = task.get("category", "")
    proj_dir = os.path.join(projects_root, cat, cid) if cat else os.path.join(projects_root, cid)
    out_dir = os.path.join(exports_root, cat, cid) if cat else os.path.join(exports_root, cid)
    out_npz = os.path.join(out_dir, f"{cid}.npz")

    t0 = time.time()
    study = session.new_study(
        case_id=cid,
        step_path=task["step_path"],
        project_dir=proj_dir,
        mesh_type=mesh_type,
        analysis_sequence=analysis_sequence,
        edge_length=edge_length,
        clean_existing=True,
    )
    mesh_info = study.mesh_summary()
    gate_info = study.set_gate_nearest(
        float(task["target_gate_x"]),
        float(task["target_gate_y"]),
        float(task["target_gate_z"]),
        pat_path=os.path.join(out_dir, f"{cid}.pat"),
    )
    study.set_process(
        melt_temp=float(task["melt_temp"]),
        mold_temp=float(task["mold_temp"]),
        inj_time=float(task["inj_time"]),
        vp_switch_pct=98.0,
    )
    solve_info = study.solve(timeout=timeout)
    study.export_npz(
        out_npz,
        fields=tuple(fields),
        xy_curves=tuple(xy_curves),
        extra_meta={
            "category": cat,
            "sub_type": task.get("sub_type", ""),
            "gate_tag": task.get("gate_tag", ""),
            "thickness_mm": np.float32(float(task["thickness"])),
            "max_aspect_ratio": np.float32(float(mesh_info["max_aspect_ratio"])),
            "match_ratio_pct": np.float32(float(mesh_info["match_ratio_pct"])),
            "gate_snap_err_mm": np.float32(float(gate_info["snap_err_mm"])),
        },
        save_pat_in_out_dir=True,
        include_all_elements=True,
    )
    study.close()

    report = verify_npz(out_npz)
    min_tf, max_tf = -1.0, -1.0
    with np.load(out_npz) as d:
        if "temp_front_c" in d.files:
            tf = d["temp_front_c"]
            valid_tf = tf[~np.isnan(tf)]
            if len(valid_tf):
                min_tf = round(float(np.min(valid_tf)), 2)
                max_tf = round(float(np.max(valid_tf)), 2)

    gx, gy, gz = [round(float(v), 3) for v in gate_info["gate_xyz_mm"]]
    total_sec = round(time.time() - t0, 1)

    return {
        "case_id": cid,
        "category": cat,
        "category_zh": task.get("category_zh", ""),
        "sub_type": task.get("sub_type", ""),
        "dims": task.get("dims", ""),
        "thickness": task.get("thickness", ""),
        "gate_tag": task.get("gate_tag", ""),
        "gate_node_id": int(gate_info["gate_node_id"]),
        "gate_x": gx,
        "gate_y": gy,
        "gate_z": gz,
        "gate_snap_err_mm": round(float(gate_info["snap_err_mm"]), 3),
        "material": task.get("material", ""),
        "melt_temp": task.get("melt_temp", ""),
        "mold_temp": task.get("mold_temp", ""),
        "inj_time": task.get("inj_time", ""),
        "n_nodes": int(mesh_info["n_nodes"]),
        "n_tris": int(mesh_info["n_tris"]),
        "max_aspect_ratio": float(mesh_info["max_aspect_ratio"]),
        "match_ratio_pct": float(mesh_info["match_ratio_pct"]),
        "filled_node_pct": report.get("filled_node_pct", ""),
        "max_fill_time_s": report.get("max_fill_time_s", ""),
        "max_pressure_vp_mpa": report.get("max_pressure_vp_mpa", ""),
        "min_temp_front_c": min_tf,
        "max_temp_front_c": max_tf,
        "solve_sec": solve_info["solve_sec"],
        "total_sec": total_sec,
        "status": report["status"],
        "notes": "; ".join(report.get("warnings", [])),
        "npz_path": out_npz,
    }


def run_batch_solve(
    plan_csv: str,
    work_dir: str,
    mesh_type: str = "DualDomain",
    analysis_sequence: str = "Fill",
    edge_length: float = 4.0,
    fields: Sequence[str] = ("fill_time", "pressure_vp", "temp_front"),
    xy_curves: Sequence[str] = ("inlet_pressure_curve", "clamp_force_curve"),
    timeout: int = 300,
    categories: Iterable[str] | None = None,
    case_ids: Iterable[str] | None = None,
    limit: int = 0,
    reconnect_sleep: float = 3.0,
    session_factory: Callable[[], object] | None = None,
) -> dict:
    """
    批量执行 Moldflow 求解、数据包导出、实时台账/分类表更新与异常 COM 自动重连。

    特性：
      - 断点续跑：台账中 `status=='OK'` 且 `.npz` 存在则自动跳过；
      - COM 自愈：单案异常后记录 `ERROR`、关闭旧会话、休眠并重连继续下一案；
      - 支持传入 `session_factory` 以便离线单元测试注入 Mock 会话。
    """
    abs_plan = os.path.abspath(plan_csv)
    abs_work = os.path.abspath(work_dir)
    projects_root = os.path.join(abs_work, "projects")
    exports_root = os.path.join(abs_work, "exports")
    ledger_path = os.path.join(abs_work, "manifest.csv")
    os.makedirs(projects_root, exist_ok=True)
    os.makedirs(exports_root, exist_ok=True)

    with open(abs_plan, "r", encoding="utf-8-sig") as f:
        all_tasks = list(csv.DictReader(f))
    all_order = [row["case_id"] for row in all_tasks]
    done = _read_ledger(ledger_path)

    cat_filter = {c.strip() for c in categories if c and c.strip()} if categories else set()
    cid_filter = {c.strip() for c in case_ids if c and c.strip()} if case_ids else set()
    pending = [
        row for row in all_tasks
        if (not cat_filter or row.get("category", "") in cat_filter)
        and (not cid_filter or row["case_id"] in cid_filter)
    ]

    print(
        f"[{_now_str()}] 启动批量任务：总计 {len(all_tasks)} 案，本次筛选 {len(pending)} 案，已有台账 {len(done)} 案。",
        flush=True,
    )

    make_session = session_factory or MoldflowSession
    newly_run = 0
    elapsed_list: list[float] = []
    session = make_session().connect()

    try:
        for i, task in enumerate(pending, 1):
            cid = task["case_id"]
            cat = task.get("category", "")
            out_npz = (
                os.path.join(exports_root, cat, cid, f"{cid}.npz")
                if cat else os.path.join(exports_root, cid, f"{cid}.npz")
            )

            if done.get(cid, {}).get("status") == "OK" and os.path.exists(out_npz):
                print(f"[{_now_str()}] [{i}/{len(pending)}] 跳过已完成: {cat}/{cid}", flush=True)
                continue

            if limit > 0 and newly_run >= limit:
                print(f"[{_now_str()}] 已达到本次 limit={limit} 上限，正常停止。", flush=True)
                break

            print(f"[{_now_str()}] [{i}/{len(pending)}] 开始求解: {cat}/{cid} ...", flush=True)
            try:
                res = _solve_one_case(
                    session, task, projects_root, exports_root,
                    mesh_type, analysis_sequence, edge_length,
                    fields, xy_curves, timeout,
                )
                done[cid] = res
                elapsed_list.append(float(res["total_sec"]))
                avg_sec = sum(elapsed_list) / len(elapsed_list)
                rem_cnt = sum(
                    1 for t in pending[i:]
                    if not (
                        done.get(t["case_id"], {}).get("status") == "OK"
                        and os.path.exists(
                            os.path.join(exports_root, t.get("category", ""), t["case_id"], f"{t['case_id']}.npz")
                            if t.get("category", "") else os.path.join(exports_root, t["case_id"], f"{t['case_id']}.npz")
                        )
                    )
                )
                eta_min = round(rem_cnt * avg_sec / 60.0, 1)
                print(
                    f"  -> {res['status']} | nodes={res['n_nodes']}, AR={res['max_aspect_ratio']}, "
                    f"match={res['match_ratio_pct']}% | t={res['max_fill_time_s']}s, "
                    f"P={res['max_pressure_vp_mpa']}MPa | solve={res['solve_sec']}s, total={res['total_sec']}s "
                    f"| 均耗={avg_sec:.1f}s, 预计剩余={eta_min}min",
                    flush=True,
                )
            except Exception as exc:
                print(f"  !! ERROR {cat}/{cid}: {exc}", flush=True)
                traceback.print_exc()
                done[cid] = {
                    "case_id": cid,
                    "category": cat,
                    "category_zh": task.get("category_zh", ""),
                    "sub_type": task.get("sub_type", ""),
                    "dims": task.get("dims", ""),
                    "thickness": task.get("thickness", ""),
                    "gate_tag": task.get("gate_tag", ""),
                    "material": task.get("material", ""),
                    "melt_temp": task.get("melt_temp", ""),
                    "mold_temp": task.get("mold_temp", ""),
                    "inj_time": task.get("inj_time", ""),
                    "status": "ERROR",
                    "notes": str(exc)[:200],
                }
                try:
                    session.close()
                except Exception:
                    pass
                if reconnect_sleep > 0:
                    time.sleep(reconnect_sleep)
                try:
                    session = make_session().connect()
                except Exception as reconn_err:
                    print(f"  !! COM 重连失败: {reconn_err}", flush=True)

            newly_run += 1
            _save_ledger_and_categories(ledger_path, exports_root, done, all_order)
    finally:
        try:
            session.close()
        except Exception:
            pass

    ok_cnt = sum(1 for r in done.values() if r.get("status") == "OK")
    err_cnt = sum(1 for r in done.values() if r.get("status") not in ("OK", ""))
    print(f"[{_now_str()}] 本次批次结束。累计 OK={ok_cnt}, 非OK={err_cnt}, 台账: {ledger_path}", flush=True)
    return {
        "total": len(all_tasks),
        "filtered": len(pending),
        "ok": ok_cnt,
        "error": err_cnt,
        "newly_run": newly_run,
        "manifest_path": ledger_path,
    }


def audit_dataset(
    work_dir: str,
    manifest_path: str | None = None,
    summary_md_path: str | None = None,
    required_keys: Iterable[str] | None = None,
    required_curves: Sequence[str] = ("inlet_pressure_curve", "clamp_force_curve"),
    write_report: bool = True,
    print_report: bool = True,
    report_title: str = "Moldflow 数据集全量验收与多维统计报告",
) -> dict:
    """
    全量离线验收并生成多维度分类统计 Markdown 报告。

    检查项：
      - `.npz` 文件完整性、必选键集合、2D 过程曲线有效长度；
      - 按几何分类输出节点数、纵横比、匹配率、V/P 压力分位、充填时间、浇口误差与告警统计；
      - 磁盘占用、压力 Top-5 极值算例及软告警明细。
    """
    base = os.path.abspath(work_dir)
    manifest = os.path.abspath(manifest_path) if manifest_path else os.path.join(base, "manifest.csv")
    summary_md = os.path.abspath(summary_md_path) if summary_md_path else os.path.join(base, "DATASET_SUMMARY.md")
    req_keys = set(required_keys) if required_keys is not None else set(DEFAULT_REQUIRED_KEYS)

    with open(manifest, "r", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))

    statuses = dict(collections.Counter(r.get("status", "") for r in rows))
    missing_npz, bad_keys, bad_curves = [], [], []

    for r in rows:
        p = r.get("npz_path", "")
        if not p or not os.path.isfile(p):
            missing_npz.append(r["case_id"])
            continue
        with np.load(p) as d:
            miss = req_keys - set(d.files)
            if miss:
                bad_keys.append((r["case_id"], sorted(miss)))
            for ck in required_curves:
                if ck in d.files:
                    arr = d[ck]
                    if arr.ndim != 2 or len(arr) < 5:
                        bad_curves.append((r["case_id"], ck, arr.shape))

    cats = sorted(set(r.get("category", "") for r in rows))
    cat_stats = []
    for c in cats:
        cr = [r for r in rows if r.get("category", "") == c]
        nodes = np.array([float(r["n_nodes"]) for r in cr if r.get("n_nodes", "") != ""])
        ar = np.array([float(r["max_aspect_ratio"]) for r in cr if r.get("max_aspect_ratio", "") != ""])
        mr = np.array([float(r["match_ratio_pct"]) for r in cr if r.get("match_ratio_pct", "") != ""])
        pvp = np.array([float(r["max_pressure_vp_mpa"]) for r in cr if r.get("max_pressure_vp_mpa", "") != ""])
        ft = np.array([float(r["max_fill_time_s"]) for r in cr if r.get("max_fill_time_s", "") != ""])
        tf_min = np.array([float(r["min_temp_front_c"]) for r in cr if r.get("min_temp_front_c", "") != ""])
        tf_max = np.array([float(r["max_temp_front_c"]) for r in cr if r.get("max_temp_front_c", "") != ""])
        snap = np.array([float(r["gate_snap_err_mm"]) for r in cr if r.get("gate_snap_err_mm", "") != ""])
        sol = np.array([float(r["solve_sec"]) for r in cr if r.get("solve_sec", "") != ""])
        warns = [r for r in cr if r.get("notes", "").strip()]

        cm = os.path.join(base, "exports", c, "category_manifest.csv")
        n_cm = len(list(csv.DictReader(open(cm, encoding="utf-8-sig")))) if os.path.isfile(cm) else -1

        def _val(arr, fn, nd=2):
            return round(float(fn(arr)), nd) if len(arr) else 0.0

        cat_stats.append({
            "cat": c,
            "zh": cr[0].get("category_zh", c) if cr else c,
            "n": len(cr),
            "ok": sum(1 for r in cr if r.get("status") == "OK"),
            "warns": len(warns),
            "n_cm": n_cm,
            "gates": dict(collections.Counter(r.get("gate_tag", "") for r in cr)),
            "nodes_med": int(np.median(nodes)) if len(nodes) else 0,
            "nodes_rng": f"{int(nodes.min())}–{int(nodes.max())}" if len(nodes) else "0–0",
            "ar_med": _val(ar, np.median, 2),
            "ar_p95": _val(ar, lambda a: np.percentile(a, 95), 2),
            "ar_max": _val(ar, np.max, 2),
            "mr_min": _val(mr, np.min, 2),
            "mr_med": _val(mr, np.median, 2),
            "p_min": _val(pvp, np.min, 2),
            "p_p25": _val(pvp, lambda a: np.percentile(a, 25), 2),
            "p_med": _val(pvp, np.median, 2),
            "p_p75": _val(pvp, lambda a: np.percentile(a, 75), 2),
            "p_max": _val(pvp, np.max, 2),
            "ft_rng": f"{ft.min():.2f}–{ft.max():.2f}" if len(ft) else "0.00–0.00",
            "tf_rng": f"{tf_min.min():.1f}–{tf_max.max():.1f}" if len(tf_min) and len(tf_max) else "0.0–0.0",
            "snap_med": _val(snap, np.median, 3),
            "snap_max": _val(snap, np.max, 3),
            "sol_med": _val(sol, np.median, 1),
        })

    valid_p = [r for r in rows if r.get("max_pressure_vp_mpa", "") != ""]
    top5_p = sorted(valid_p, key=lambda r: float(r["max_pressure_vp_mpa"]), reverse=True)[:5]
    bot5_p = sorted(valid_p, key=lambda r: float(r["max_pressure_vp_mpa"]))[:5]
    warn_cases = [r for r in rows if r.get("notes", "").strip()]

    sz_cad = _dir_size_gb(os.path.join(base, "cad"))
    sz_exp = _dir_size_gb(os.path.join(base, "exports"))
    sz_prj = _dir_size_gb(os.path.join(base, "projects"))

    lines = [
        f"# {report_title}",
        "",
        f"- 总算例数：**{len(rows)}**（状态分布：`{statuses}`）",
        f"- 完整性核查：缺失 `.npz` = `{len(missing_npz)}`，字段缺失 = `{len(bad_keys)}`，曲线异常 = `{len(bad_curves)}`",
        f"- 磁盘占用：`cad/` {sz_cad:.3f} GB、`exports/` {sz_exp:.2f} GB、`projects/` {sz_prj:.2f} GB（合计 {sz_cad + sz_exp + sz_prj:.2f} GB）",
        "",
        "## 按几何分类多维指标分布",
        "",
        "| 分类 | 中文 | 案数 (OK) | 节点数范围 (中位) | 最大纵横比 (中位/P95/最大) | 匹配率最小/中位 (%) | V/P 峰值压力 Min/P25/Med/P75/Max (MPa) | 充填时间范围 (s) | 浇口吸附误差中位/最大 (mm) | 告警数 |",
        "| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for s in cat_stats:
        lines.append(
            f"| `{s['cat']}` | {s['zh']} | {s['n']} ({s['ok']}) | {s['nodes_rng']} ({s['nodes_med']}) | "
            f"{s['ar_med']} / {s['ar_p95']} / {s['ar_max']} | {s['mr_min']} / {s['mr_med']} | "
            f"{s['p_min']} / {s['p_p25']} / {s['p_med']} / {s['p_p75']} / {s['p_max']} | "
            f"{s['ft_rng']} | {s['snap_med']} / {s['snap_max']} | {s['warns']} |"
        )

    lines.extend([
        "",
        "## 极值算例抽查（压力上/下界）",
        "",
        "- 压力最高 Top 5：" + "；".join(
            f"`{r['case_id']}` ({r.get('category_zh', '')}, t={r.get('thickness', '')}mm, P={r['max_pressure_vp_mpa']} MPa)"
            for r in top5_p
        ),
        "- 压力最低 Top 5：" + "；".join(
            f"`{r['case_id']}` ({r.get('category_zh', '')}, t={r.get('thickness', '')}mm, P={r['max_pressure_vp_mpa']} MPa)"
            for r in bot5_p
        ),
        "",
        f"## 软告警明细（共 {len(warn_cases)} 案，均不影响求解有效性）",
        "",
    ])
    for r in warn_cases:
        lines.append(
            f"- `{r.get('category', '')}/{r['case_id']}`：{r['notes']}（P={r.get('max_pressure_vp_mpa', '')} MPa，match={r.get('match_ratio_pct', '')}%）"
        )

    report_md = "\n".join(lines) + "\n"
    if write_report:
        os.makedirs(os.path.dirname(summary_md), exist_ok=True)
        with open(summary_md, "w", encoding="utf-8") as f:
            f.write(report_md)
    if print_report:
        print(report_md)
        if write_report:
            print(f"\nReport saved to: {summary_md}")

    return {
        "total": len(rows),
        "statuses": statuses,
        "missing_npz": missing_npz,
        "bad_keys": bad_keys,
        "bad_curves": bad_curves,
        "cat_stats": cat_stats,
        "warnings_count": len(warn_cases),
        "summary_md_path": summary_md if write_report else None,
        "report_md": report_md,
    }
