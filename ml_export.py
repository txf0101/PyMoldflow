"""
moldflow_kit 训练数据集离线导出与洁净几何先验缓存模块 (v0.4.0)。

包含两阶段离线处理：
  1. `export_v35_and_priors`: 将已求解 `.sdy` 多进程导出为 Data V3.5 `train_ready/*.npz`，
     同步预计算 Hele-Shaw 物理先验 `hs_prior_cache/*.npz` 并写出分层切分清单 JSON；
  2. `compute_clean_geom_for_npz` / `build_clean_geom_cache`: 基于 1 环去重 + 2 环等距铰链展开
     生成各向同性测地距离、自由边距、包裹体积/面积分数、洁净双壁面配对边与宏观几何向量。
"""

from __future__ import annotations

import csv
import glob
import json
import math
import os
import shutil
import sys
import time
import warnings
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import numpy as np

warnings.filterwarnings("ignore")

DEFAULT_PLM_ROOT = ""
DEFAULT_VAL_QUOTA = {
    "01_square": 10,
    "02_rect": 10,
    "03_triangle": 10,
    "04_cyl_arc": 10,
    "05_dome": 6,
}


def _worker_export_v35_one(job: dict) -> dict:
    plm_root = job["plm_root"]
    tools_dir = os.path.join(plm_root, "tools")
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    if plm_root not in sys.path:
        sys.path.insert(0, plm_root)

    from export_data_v3 import export_single_dd_study_to_staging
    from plm.models.arch_p2_physics import compute_presim_hele_shaw_priors

    uid = job["study_uid"]
    out_root = job["out_root"]
    train_ready_dir = os.path.join(out_root, "train_ready")
    hs_cache_dir = os.path.join(out_root, "hs_prior_cache")
    final_npz = os.path.join(train_ready_dir, f"{uid}.npz")
    hs_npz = os.path.join(hs_cache_dir, f"{uid}.npz")
    t0 = time.time()

    try:
        if not os.path.isfile(final_npz):
            sdys = sorted(glob.glob(os.path.join(job["study_dir"], "*.sdy")))
            if not sdys:
                return {"study_uid": uid, "ok": False, "error": f"No .sdy in {job['study_dir']}"}
            sdy_name = os.path.basename(sdys[0])
            export_single_dd_study_to_staging(
                study_uid=uid,
                project_tag=job["category"],
                source_archive_rel=job["source_tag"],
                study_dir=job["study_dir"],
                sdy_filename=sdy_name,
                out_root=out_root,
            )
            staged_npz = os.path.join(out_root, "staging", f"{uid}.npz")
            if not os.path.isfile(staged_npz):
                return {"study_uid": uid, "ok": False, "error": "staging npz not produced (quarantined)"}
            os.makedirs(train_ready_dir, exist_ok=True)
            shutil.move(staged_npz, final_npz)

        if not os.path.isfile(hs_npz):
            with np.load(final_npz, allow_pickle=False) as z:
                c = {k: z[k] for k in z.files}
            pri = compute_presim_hele_shaw_priors(c)
            os.makedirs(hs_cache_dir, exist_ok=True)
            np.savez_compressed(hs_npz, **pri)

        return {
            "study_uid": uid,
            "ok": True,
            "npz_path": final_npz,
            "hs_path": hs_npz,
            "elapsed_s": round(time.time() - t0, 1),
        }
    except Exception as exc:
        return {"study_uid": uid, "ok": False, "error": str(exc)[:300], "elapsed_s": round(time.time() - t0, 1)}


def _build_export_jobs(sources: Sequence[dict], out_root: str, plm_root: str) -> List[dict]:
    jobs: List[dict] = []
    for src in sources:
        manifest_csv = src["manifest_csv"]
        projects_dir = src["projects_dir"]
        source_prefix = src.get("source_prefix", Path(manifest_csv).parent.name)
        fixed_split = src.get("fixed_split")
        uid_prefix = src.get("uid_prefix", "")
        val_quota = src.get("val_quota", {})
        shape_to_cat = src.get("shape_to_cat", {})

        with open(manifest_csv, "r", encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))

        if fixed_split:
            for r in rows:
                cid = r["case_id"]
                uid = f"{uid_prefix}{cid}"
                cat, cat_zh = shape_to_cat.get(r.get("shape", ""), (r.get("category", "04_cyl_arc"), r.get("category_zh", "曲面薄壳")))
                if "dome" in cid.lower() and r.get("shape"):
                    cat, cat_zh = "05_dome", "球冠穹顶"
                jobs.append({
                    "study_uid": uid,
                    "category": cat,
                    "category_zh": cat_zh,
                    "sub_type": r.get("sub_type", r.get("shape", "")),
                    "gate_tag": r.get("gate_tag", ""),
                    "thickness": float(r["thickness"]),
                    "split": fixed_split,
                    "source_tag": source_prefix,
                    "study_dir": os.path.join(projects_dir, cid),
                    "out_root": out_root,
                    "plm_root": plm_root,
                })
        else:
            by_cat: Dict[str, List[dict]] = {}
            for r in rows:
                by_cat.setdefault(r["category"], []).append(r)

            for cat, cat_rows in sorted(by_cat.items()):
                n_val = min(int(val_quota.get(cat, 0)), max(0, len(cat_rows) - 1))
                val_indices = set(np.linspace(1, len(cat_rows) - 1, n_val, dtype=int).tolist()) if n_val > 0 else set()
                for idx, r in enumerate(cat_rows):
                    uid = f"{uid_prefix}{r['case_id']}"
                    split = "val" if idx in val_indices else "train"
                    jobs.append({
                        "study_uid": uid,
                        "category": cat,
                        "category_zh": r.get("category_zh", cat),
                        "sub_type": r.get("sub_type", ""),
                        "gate_tag": r.get("gate_tag", ""),
                        "thickness": float(r["thickness"]),
                        "split": split,
                        "source_tag": f"{source_prefix}/{cat}",
                        "study_dir": os.path.join(projects_dir, cat, r["case_id"]),
                        "out_root": out_root,
                        "plm_root": plm_root,
                    })
    return jobs


def export_v35_and_priors(
    sources: Sequence[dict],
    out_root: str,
    workers: int = 4,
    plm_root: Optional[str] = None,
    manifest_name: str = "thin_plate_v35_manifest.json",
) -> dict:
    """将已求解 Moldflow 工程批量离线转为 Data V3.5 `train_ready` 与 Hele-Shaw 先验缓存。"""
    resolved_plm = (plm_root or os.environ.get("MOLDFLOW_KIT_PLM_ROOT", "") or DEFAULT_PLM_ROOT).strip()
    if not resolved_plm:
        raise ValueError("需要指定 plm_root 参数或设置环境变量 MOLDFLOW_KIT_PLM_ROOT")
    abs_out = os.path.abspath(out_root)
    train_ready_dir = os.path.join(abs_out, "train_ready")
    hs_cache_dir = os.path.join(abs_out, "hs_prior_cache")
    manifest_json = os.path.join(abs_out, manifest_name)
    os.makedirs(train_ready_dir, exist_ok=True)
    os.makedirs(hs_cache_dir, exist_ok=True)

    jobs = _build_export_jobs(sources, abs_out, os.path.abspath(resolved_plm))
    print(f"准备离线导出 {len(jobs)} 案（workers={workers}）-> {abs_out}", flush=True)

    t0 = time.time()
    results_map: Dict[str, dict] = {}
    ok_cnt = 0
    err_cnt = 0

    if workers <= 1 or len(jobs) <= 1:
        for i, j in enumerate(jobs, 1):
            res = _worker_export_v35_one(j)
            results_map[j["study_uid"]] = res
            if res["ok"]:
                ok_cnt += 1
            else:
                err_cnt += 1
                print(f"  !! FAIL {j['study_uid']}: {res.get('error')}", flush=True)
            print(f"  [{i}/{len(jobs)}] {j['study_uid']} -> {'OK' if res['ok'] else 'FAIL'} ({res.get('elapsed_s', 0)}s)", flush=True)
    else:
        with ProcessPoolExecutor(max_workers=workers) as ex:
            fut_to_job = {ex.submit(_worker_export_v35_one, j): j for j in jobs}
            for i, fut in enumerate(as_completed(fut_to_job), 1):
                j = fut_to_job[fut]
                res = fut.result()
                results_map[j["study_uid"]] = res
                if res["ok"]:
                    ok_cnt += 1
                else:
                    err_cnt += 1
                    print(f"  !! FAIL {j['study_uid']}: {res.get('error')}", flush=True)
                if i % 20 == 0 or i == len(jobs):
                    elapsed = time.time() - t0
                    eta = (elapsed / i) * (len(jobs) - i) / 60.0
                    print(
                        f"  [{i}/{len(jobs)}] ok={ok_cnt} err={err_cnt} | elapsed={elapsed/60:.1f}min, ETA={eta:.1f}min",
                        flush=True,
                    )

    studies = []
    for j in jobs:
        res = results_map[j["study_uid"]]
        if not res["ok"]:
            continue
        studies.append({
            "study_uid": j["study_uid"],
            "category": j["category"],
            "category_zh": j["category_zh"],
            "sub_type": j["sub_type"],
            "gate_tag": j["gate_tag"],
            "thickness": j["thickness"],
            "split": j["split"],
            "cad_leakage_group_id": j["study_uid"],
            "customer_cluster_id": j["category"],
            "npz_path": res["npz_path"],
            "hs_prior_path": res["hs_path"],
        })

    manifest = {
        "schema": "thin_plate_v35_manifest",
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "total_exported": len(studies),
        "total_failed": err_cnt,
        "split_counts": {
            sp: sum(1 for s in studies if s["split"] == sp)
            for sp in ("train", "val", "test")
        },
        "studies": studies,
        "counterfactual_pairs": [],
    }
    with open(manifest_json, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)

    print(
        f"ALL DONE in {(time.time()-t0)/60:.1f} min! OK={ok_cnt}, FAIL={err_cnt} | "
        f"splits={manifest['split_counts']} | manifest={manifest_json}",
        flush=True,
    )
    return manifest


def compute_clean_geom_for_npz(npz_path: str) -> Dict[str, np.ndarray | float | int]:
    """
    为单个 Data V3.5 DualDomain `.npz` 计算洁净纯几何特征（零流体 PDE 求解器）。

    使用 1 环无向边去重 + 2 环等距铰链展开（最小边权去重）+ 严格过滤双壁面配对边。
    """
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import dijkstra

    t0 = time.perf_counter()
    with np.load(npz_path) as d:
        pos = d["pos_m"].astype(np.float64)
        tri = d["triangles"].astype(np.int64)
        cav = d["cavity_node_mask"].reshape(-1) > 0.5
        h_m = d["node_thickness_m"].reshape(-1).astype(np.float64)
        inj_idx = d["inj_node_indices"].reshape(-1).astype(np.int64)
        tri_match = d["tri_match_status"].reshape(-1).astype(np.int64)
        p_edges = d["paired_node_edges"].astype(np.int64)
        nom_fill_s = float(np.asarray(d["nom_fill_s"]).reshape(-1)[0])
        old_d = d["geodesic_dist_m"].reshape(-1).astype(np.float64)
        y_fill = d["target_fill_time_1610_s"].reshape(-1).astype(np.float64)

    n_nodes, n_tris = int(pos.shape[0]), int(tri.shape[0])

    p0, p1, p2 = pos[tri[:, 0]], pos[tri[:, 1]], pos[tri[:, 2]]
    cr = np.cross(p1 - p0, p2 - p0)
    cr_norm = np.linalg.norm(cr, axis=1, keepdims=True)
    tri_area = 0.5 * cr_norm[:, 0]
    tri_n = cr / np.maximum(cr_norm, 1e-15)

    v_n = np.zeros((n_nodes, 3), dtype=np.float64)
    node_area = np.zeros(n_nodes, dtype=np.float64)
    for k in range(3):
        np.add.at(v_n, tri[:, k], cr)
        np.add.at(node_area, tri[:, k], tri_area / 3.0)
    v_n /= np.maximum(np.linalg.norm(v_n, axis=1, keepdims=True), 1e-15)
    node_vol = node_area * np.maximum(h_m, 1e-4) * 0.5

    all_e = np.vstack([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]])
    u1 = np.minimum(all_e[:, 0], all_e[:, 1])
    v1 = np.maximum(all_e[:, 0], all_e[:, 1])
    len1 = np.linalg.norm(pos[u1] - pos[v1], axis=1)

    tri_ids = np.concatenate([np.arange(n_tris), np.arange(n_tris), np.arange(n_tris)])
    opp_v = np.concatenate([tri[:, 2], tri[:, 0], tri[:, 1]])
    keys = u1 * n_nodes + v1
    order = np.argsort(keys)
    keys_s = keys[order]
    same = keys_s[:-1] == keys_s[1:]
    prev_diff = np.concatenate([[True], ~same[:-1]])
    next_diff = np.concatenate([~same[1:], [True]])

    first_occ = np.concatenate([[True], keys_s[1:] != keys_s[:-1]])
    u1_uniq = u1[order[first_occ]]
    v1_uniq = v1[order[first_occ]]
    len1_uniq = len1[order[first_occ]]

    is_boundary_sorted = np.concatenate([[True], ~same]) & np.concatenate([~same, [True]])
    bnd_edge_ord = order[is_boundary_sorted]

    if p_edges.shape[0] > 0:
        pu = np.minimum(p_edges[:, 0], p_edges[:, 1])
        pv = np.maximum(p_edges[:, 0], p_edges[:, 1])
        valid_id = (pu != pv) & (pu >= 0) & (pv < n_nodes)
        pu, pv = pu[valid_id], pv[valid_id]
        pk = pu * n_nodes + pv
        _, p_uniq = np.unique(pk, return_index=True)
        pu, pv = pu[p_uniq], pv[p_uniq]

        p_len = np.linalg.norm(pos[pv] - pos[pu], axis=1)
        h_pair_m = 0.5 * (h_m[pu] + h_m[pv])
        cos_np = np.sum(v_n[pu] * v_n[pv], axis=1)
        good_p = (p_len <= 1.35 * np.maximum(h_pair_m, 0.5e-3)) & (cos_np < -0.65)
        clean_p = np.stack([pu[good_p], pv[good_p]], axis=1).astype(np.int64)
        clean_plen = p_len[good_p]
        n_raw_p = int(len(pu))
    else:
        clean_p = np.zeros((0, 2), dtype=np.int64)
        clean_plen = np.zeros((0,), dtype=np.float64)
        n_raw_p = 0

    valid_adj = same & prev_diff & next_diff
    idx_a, idx_b = order[:-1][valid_adj], order[1:][valid_adj]
    t_a, t_b = tri_ids[idx_a], tri_ids[idx_b]
    smooth = np.sum(tri_n[t_a] * tri_n[t_b], axis=1) > 0.75
    idx_a, idx_b = idx_a[smooth], idx_b[smooth]
    ea_u, ea_v = u1[idx_a], v1[idx_a]
    va_opp, vb_opp = opp_v[idx_a], opp_v[idx_b]

    pa, pb, pc, pd = pos[ea_u], pos[ea_v], pos[va_opp], pos[vb_opp]
    hinge = pb - pa
    eh = hinge / np.maximum(np.linalg.norm(hinge, axis=1, keepdims=True), 1e-12)
    vc = pc - pa
    xc = np.sum(vc * eh, axis=1)
    perp_c = vc - xc[:, None] * eh
    yc = np.linalg.norm(perp_c, axis=1)
    vd = pd - pa
    xd = np.sum(vd * eh, axis=1)
    perp_d = vd - xd[:, None] * eh
    yd = np.linalg.norm(perp_d, axis=1)
    opp_side = np.sum(perp_c * perp_d, axis=1) < 0.0
    chord2_len = np.hypot(xc[opp_side] - xd[opp_side], yc[opp_side] + yd[opp_side])
    c2_u = np.minimum(va_opp[opp_side], vb_opp[opp_side])
    c2_v = np.maximum(va_opp[opp_side], vb_opp[opp_side])

    parts_u = [u1_uniq, c2_u]
    parts_v = [v1_uniq, c2_v]
    parts_w = [len1_uniq, chord2_len]
    if clean_p.shape[0] > 0:
        parts_u.append(clean_p[:, 0])
        parts_v.append(clean_p[:, 1])
        parts_w.append(clean_plen)

    gu = np.concatenate(parts_u)
    gv = np.concatenate(parts_v)
    gw = np.maximum(np.concatenate(parts_w), 1e-9)

    g_key = gu * n_nodes + gv
    g_ord = np.argsort(gw)
    _, uniq_idx = np.unique(g_key[g_ord], return_index=True)
    sel = g_ord[uniq_idx]
    gu_u, gv_u, gw_u = gu[sel], gv[sel], gw[sel]

    graph = csr_matrix(
        (
            np.concatenate([gw_u, gw_u]),
            (np.concatenate([gu_u, gv_u]), np.concatenate([gv_u, gu_u])),
        ),
        shape=(n_nodes, n_nodes),
    )

    inj_valid = inj_idx[(inj_idx >= 0) & (inj_idx < n_nodes)]
    if clean_p.shape[0] > 0:
        m_a = np.isin(clean_p[:, 0], inj_valid)
        m_b = np.isin(clean_p[:, 1], inj_valid)
        gate_sources = np.unique(np.concatenate([inj_valid, clean_p[m_a, 1], clean_p[m_b, 0]]))
    else:
        gate_sources = np.unique(inj_valid)

    gate_source_mask = np.zeros(n_nodes, dtype=bool)
    gate_source_mask[gate_sources] = True

    d_geo = dijkstra(graph, directed=False, indices=gate_sources, min_only=True)
    if not np.all(np.isfinite(d_geo[cav])):
        bad_idx = np.where(cav & ~np.isfinite(d_geo))[0]
        raise RuntimeError(f"{npz_path}: {len(bad_idx)} cavity nodes have non-finite d_geo_m!")
    d_max_cav = float(d_geo[cav].max())
    if not np.all(np.isfinite(d_geo)):
        d_geo = np.where(np.isfinite(d_geo), d_geo, d_max_cav)

    rim_tris = tri_match == 0
    if np.any(rim_tris):
        rim_nodes = np.unique(tri[rim_tris].ravel())
        rim_area = float(tri_area[rim_tris].sum())
        h_med_m = float(np.median(h_m[cav]))
        rim_perim_m = rim_area / max(h_med_m, 3e-4)
    else:
        rim_nodes = np.unique(np.concatenate([u1[bnd_edge_ord], v1[bnd_edge_ord]]))
        rim_perim_m = float(len1[bnd_edge_ord].sum()) * 0.5

    if len(rim_nodes) > 0:
        d_bnd = dijkstra(graph, directed=False, indices=rim_nodes, min_only=True)
        if not np.all(np.isfinite(d_bnd[cav])):
            bad_b = np.where(cav & ~np.isfinite(d_bnd))[0]
            raise RuntimeError(f"{npz_path}: {len(bad_b)} cavity nodes have non-finite d_bnd_m!")
        d_bnd_max = float(d_bnd[cav].max())
        if not np.all(np.isfinite(d_bnd)):
            d_bnd = np.where(np.isfinite(d_bnd), d_bnd, d_bnd_max)
    else:
        raise RuntimeError(f"{npz_path}: no rim_nodes found!")

    na_cav = np.where(cav, node_area, 0.0)
    nv_cav = np.where(cav, node_vol, 0.0)
    total_area_m2 = float(na_cav.sum())
    total_vol_m3 = float(nv_cav.sum())

    ord_d = np.argsort(d_geo, kind="mergesort")
    cum_a = np.cumsum(na_cav[ord_d])
    cum_v = np.cumsum(nv_cav[ord_d])
    a_frac_geo = np.empty(n_nodes, dtype=np.float64)
    v_frac_geo = np.empty(n_nodes, dtype=np.float64)
    a_frac_geo[ord_d] = np.clip((cum_a - 0.5 * na_cav[ord_d]) / max(total_area_m2, 1e-12), 0.0, 1.0)
    v_frac_geo[ord_d] = np.clip((cum_v - 0.5 * nv_cav[ord_d]) / max(total_vol_m3, 1e-12), 0.0, 1.0)

    d_geo[gate_sources] = 0.0
    a_frac_geo[gate_sources] = 0.0
    v_frac_geo[gate_sources] = 0.0

    d_rel = d_geo / max(d_max_cav, 1e-6)
    n_bins = 32
    edges_d = np.linspace(0.0, 1.0, n_bins + 1)
    centers_d = 0.5 * (edges_d[:-1] + edges_d[1:])
    bin_v = np.zeros(n_bins, dtype=np.float64)
    for bi in range(n_bins):
        lo, hi = edges_d[bi], edges_d[bi + 1]
        if bi == n_bins - 1:
            bm = cav & (d_rel >= lo) & (d_rel <= hi + 1e-6)
        else:
            bm = cav & (d_rel >= lo) & (d_rel < hi)
        bin_v[bi] = nv_cav[bm].sum() / max(total_vol_m3 * (hi - lo), 1e-12)
    if n_bins >= 3:
        bin_v_sm = bin_v.copy()
        bin_v_sm[1:-1] = 0.25 * bin_v[:-2] + 0.5 * bin_v[1:-1] + 0.25 * bin_v[2:]
        bin_v_sm[0] = 0.7 * bin_v[0] + 0.3 * bin_v[1]
        bin_v_sm[-1] = 0.7 * bin_v[-1] + 0.3 * bin_v[-2]
    else:
        bin_v_sm = bin_v
    front_width_rel = np.clip(np.interp(np.clip(d_rel, 0.0, 1.0), centers_d, bin_v_sm), 0.0, 4.0)

    nb_nsum = np.zeros((n_nodes, 3), dtype=np.float64)
    nb_deg = np.zeros(n_nodes, dtype=np.float64)
    np.add.at(nb_nsum, u1_uniq, v_n[v1_uniq])
    np.add.at(nb_nsum, v1_uniq, v_n[u1_uniq])
    np.add.at(nb_deg, u1_uniq, 1.0)
    np.add.at(nb_deg, v1_uniq, 1.0)
    nb_nmean = nb_nsum / np.maximum(nb_deg[:, None], 1.0)
    curv_proxy = np.clip(1.0 - np.linalg.norm(nb_nmean, axis=1), 0.0, 1.0)

    h_med_mm = float(np.median(h_m[cav]) * 1000.0)
    h_std_mm = float(np.std(h_m[cav]) * 1000.0)
    macro_geom_8 = np.array(
        [
            d_max_cav * 5.0,
            total_area_m2 * 25.0,
            total_vol_m3 * 1e4,
            h_med_mm * 0.5,
            h_std_mm,
            rim_perim_m,
            d_max_cav / max(math.sqrt(max(total_area_m2, 1e-8)), 1e-6),
            (total_vol_m3 / max(nom_fill_s, 0.05)) * 2e4,
        ],
        dtype=np.float32,
    )

    dt_ms = (time.perf_counter() - t0) * 1000.0

    yf = y_fill[cav] / max(float(y_fill[cav].max()), 1e-6)
    od = old_d[cav] / max(float(old_d[cav].max()), 1e-6)
    nd = d_rel[cav]
    vf = v_frac_geo[cav]
    vy = max(float(np.var(yf)), 1e-12)
    r2_old = 1.0 - float(np.mean((yf - od) ** 2)) / vy
    r2_new = 1.0 - float(np.mean((yf - nd) ** 2)) / vy
    r2_vf = 1.0 - float(np.mean((yf - vf) ** 2)) / vy

    return {
        "d_geo_m": d_geo.astype(np.float32),
        "d_bnd_m": d_bnd.astype(np.float32),
        "v_frac_geo": v_frac_geo.astype(np.float32),
        "a_frac_geo": a_frac_geo.astype(np.float32),
        "front_width_rel": front_width_rel.astype(np.float32),
        "vertex_normals": v_n.astype(np.float32),
        "curv_proxy": curv_proxy.astype(np.float32),
        "clean_paired_edges": clean_p.astype(np.int64),
        "gate_source_mask": gate_source_mask.astype(np.uint8),
        "macro_geom_8": macro_geom_8,
        "_dt_ms": dt_ms,
        "_r2_old": r2_old,
        "_r2_new": r2_new,
        "_r2_vf": r2_vf,
        "_n_raw_p": n_raw_p,
        "_n_clean_p": int(len(clean_p)),
        "_old_d_max_mm": float(old_d[cav].max() * 1000.0),
        "_new_d_max_mm": d_max_cav * 1000.0,
        "_pos_m": pos,
        "_old_d": old_d,
        "_y_fill": y_fill,
    }


def build_clean_geom_cache(
    manifest_path: str,
    cache_dir: str,
    summary_path: Optional[str] = None,
    dome_probe_substr: str = "dome_c194",
    min_r2_vfrac: Optional[float] = 0.990,
    max_dome_aniso_pct: float = 1.0,
) -> dict:
    """批量预计算洁净纯几何特征缓存并执行各向同性 / 零样本 R² 验收断言。"""
    c_dir = Path(cache_dir)
    c_dir.mkdir(parents=True, exist_ok=True)
    s_path = Path(summary_path) if summary_path else (c_dir / "clean_geom_summary.json")

    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    studies: List[Dict] = manifest["studies"]

    t_all = time.perf_counter()
    dts, r2_olds, r2_news, r2_vfs = [], [], [], []
    total_dropped_pairs = 0
    studies_with_drops = 0
    dome_check: dict = {}

    for i, s in enumerate(studies, 1):
        uid = s["study_uid"]
        res = compute_clean_geom_for_npz(s["npz_path"])
        out_path = c_dir / f"{uid}.npz"
        np.savez_compressed(
            out_path,
            d_geo_m=res["d_geo_m"],
            d_bnd_m=res["d_bnd_m"],
            v_frac_geo=res["v_frac_geo"],
            a_frac_geo=res["a_frac_geo"],
            front_width_rel=res["front_width_rel"],
            vertex_normals=res["vertex_normals"],
            curv_proxy=res["curv_proxy"],
            clean_paired_edges=res["clean_paired_edges"],
            gate_source_mask=res["gate_source_mask"],
            macro_geom_8=res["macro_geom_8"],
        )
        dts.append(float(res["_dt_ms"]))
        r2_olds.append(float(res["_r2_old"]))
        r2_news.append(float(res["_r2_new"]))
        r2_vfs.append(float(res["_r2_vf"]))
        dropped = int(res["_n_raw_p"]) - int(res["_n_clean_p"])
        if dropped > 0:
            total_dropped_pairs += dropped
            studies_with_drops += 1

        if dome_probe_substr and dome_probe_substr in uid:
            pos = res["_pos_m"]
            old_d = res["_old_d"]
            new_d = res["d_geo_m"].astype(np.float64)
            y_fill = res["_y_fill"]
            r_xy = np.hypot(pos[:, 0], pos[:, 1]) * 1000.0
            ang = np.degrees(np.arctan2(pos[:, 1], pos[:, 0]))
            ring = (r_xy > 39.0) & (r_xy < 41.0)
            vals_old, vals_new, rows = [], [], {}
            for target_a in [-180, -90, 0, 90]:
                da = np.abs(((ang - target_a + 180) % 360) - 180)
                m = ring & (da < 5.0)
                if np.any(m):
                    vals_old.append(float(old_d[m].mean() * 1000.0))
                    vals_new.append(float(new_d[m].mean() * 1000.0))
                    rows[str(target_a)] = {
                        "n": int(m.sum()),
                        "gt_s": round(float(y_fill[m].mean()), 4),
                        "old_d_mm": round(float(old_d[m].mean() * 1000.0), 2),
                        "new_d_mm": round(float(new_d[m].mean() * 1000.0), 2),
                    }
            if len(vals_old) >= 2 and float(np.mean(vals_old)) > 0 and float(np.mean(vals_new)) > 0:
                aniso_old = (max(vals_old) - min(vals_old)) / float(np.mean(vals_old)) * 100.0
                aniso_new = (max(vals_new) - min(vals_new)) / float(np.mean(vals_new)) * 100.0
                dome_check = {
                    "study_uid": uid,
                    "aniso_old_pct": round(aniso_old, 3),
                    "aniso_new_pct": round(aniso_new, 3),
                    "old_d_max_mm": round(float(res["_old_d_max_mm"]), 2),
                    "new_d_max_mm": round(float(res["_new_d_max_mm"]), 2),
                    "angles": rows,
                }

        if i % 60 == 0 or i == len(studies):
            print(
                f"  [{i:3d}/{len(studies)}] cached clean geom | median_dt={np.median(dts):.1f}ms | mean_R2_vf={np.mean(r2_vfs):.5f}",
                flush=True,
            )

    summary = {
        "n_studies": len(studies),
        "total_wall_s": round(time.perf_counter() - t_all, 2),
        "compute_ms_median": round(float(np.median(dts)), 2) if dts else 0.0,
        "compute_ms_p95": round(float(np.percentile(dts, 95)), 2) if dts else 0.0,
        "dropped_paired_edges_total": total_dropped_pairs,
        "studies_with_dropped_pairs": studies_with_drops,
        "r2_old_drel_mean": round(float(np.mean(r2_olds)), 5) if r2_olds else 0.0,
        "r2_new_drel_mean": round(float(np.mean(r2_news)), 5) if r2_news else 0.0,
        "r2_vfrac_geo_mean": round(float(np.mean(r2_vfs)), 5) if r2_vfs else 0.0,
        "r2_vfrac_geo_median": round(float(np.median(r2_vfs)), 5) if r2_vfs else 0.0,
        "r2_vfrac_geo_min": round(float(np.min(r2_vfs)), 5) if r2_vfs else 0.0,
        "dome_c194_isotropy_check": dome_check,
    }
    s_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print("\n=== CLEAN GEOM CACHE SUMMARY ===", flush=True)
    print(json.dumps(summary, indent=2, ensure_ascii=False), flush=True)

    if min_r2_vfrac is not None and len(studies) > 0:
        assert summary["r2_vfrac_geo_mean"] >= float(min_r2_vfrac), (
            f"R2 v_frac_geo too low: {summary['r2_vfrac_geo_mean']} < {min_r2_vfrac}"
        )
    if dome_check:
        assert dome_check["aniso_new_pct"] <= float(max_dome_aniso_pct), (
            f"{dome_check['study_uid']} anisotropy too high: {dome_check['aniso_new_pct']}%"
        )
    return summary
