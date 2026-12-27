"""
批量薄板注塑求解简化版（基于 moldflow_kit 中文 API，无硬编码本机路径）。

用法：
  python examples/run_batch_zh_simple.py --plan ./manifest_plan.csv --work-dir ./work_batch
"""

import argparse
import csv
import os

from moldflow_kit import 模流会话, 验收数据包


def 读取已完成(台账表: str):
    if not os.path.exists(台账表):
        return {}
    with open(台账表, "r", encoding="utf-8-sig") as f:
        return {行["case_id"]: 行 for 行 in csv.DictReader(f)}


def 保存台账(台账表: str, 记录字典: dict, 顺序: list):
    字段 = ["case_id", "n_nodes", "max_fill_time_s", "max_pressure_vp_mpa", "solve_sec", "status", "notes"]
    os.makedirs(os.path.dirname(os.path.abspath(台账表)), exist_ok=True)
    with open(台账表, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=字段)
        w.writeheader()
        for cid in 顺序:
            if cid in 记录字典:
                w.writerow({k: 记录字典[cid].get(k, "") for k in 字段})


def 主流程():
    parser = argparse.ArgumentParser(description="moldflow_kit 中文批量求解示例")
    parser.add_argument("--plan", default="./manifest_plan.csv", help="任务清单 CSV 路径")
    parser.add_argument("--work-dir", default="./work_batch", help="批量输出工作目录")
    args = parser.parse_args()

    计划表 = os.path.abspath(args.plan)
    工作目录 = os.path.abspath(args.work_dir)
    工程根目录 = os.path.join(工作目录, "projects")
    导出根目录 = os.path.join(工作目录, "exports")
    台账表 = os.path.join(工作目录, "manifest_zh.csv")
    os.makedirs(导出根目录, exist_ok=True)

    with open(计划表, "r", encoding="utf-8-sig") as f:
        任务列表 = list(csv.DictReader(f))
    顺序 = [行["case_id"] for 行 in 任务列表]
    已完成 = 读取已完成(台账表)

    with 模流会话() as 模流:
        for i, 任务 in enumerate(任务列表, 1):
            cid = 任务["case_id"]
            输出包 = os.path.join(导出根目录, cid, f"{cid}.npz")
            if 已完成.get(cid, {}).get("status") == "OK" and os.path.exists(输出包):
                print(f"[{i}/{len(任务列表)}] 跳过已完成: {cid}", flush=True)
                continue

            print(f"[{i}/{len(任务列表)}] 运行: {cid}", flush=True)
            try:
                方案 = 模流.新建方案(cid, 模型路径=任务["step_path"], 工程目录=os.path.join(工程根目录, cid), 网格类型="双层面")
                网格信息 = 方案.网格质量()
                方案.自动吸附浇口(float(任务["target_gate_x"]), float(任务["target_gate_y"]), float(任务["target_gate_z"]))
                方案.设置工艺(熔体温度=float(任务["melt_temp"]), 模具温度=float(任务["mold_temp"]), 注射时间=float(任务["inj_time"]), 切换体积比=98.0)
                求解 = 方案.开始求解(超时秒数=300)
                方案.导出数据包(
                    输出包,
                    物理场=("充填时间", "切换压力", "前沿温度"),
                    附加信息={
                        "thickness_mm": float(任务["thickness"]),
                        "max_aspect_ratio": float(网格信息["max_aspect_ratio"]),
                        "match_ratio_pct": float(网格信息["match_ratio_pct"]),
                    },
                )
                报告 = 验收数据包(输出包)
                已完成[cid] = {
                    "case_id": cid,
                    "n_nodes": 报告["n_nodes"],
                    "max_fill_time_s": 报告.get("max_fill_time_s", ""),
                    "max_pressure_vp_mpa": 报告.get("max_pressure_vp_mpa", ""),
                    "solve_sec": 求解["solve_sec"],
                    "status": 报告["status"],
                    "notes": "; ".join(报告.get("warnings", [])),
                }
            except Exception as e:
                已完成[cid] = {"case_id": cid, "status": "ERROR", "notes": str(e)[:120]}
            保存台账(台账表, 已完成, 顺序)


if __name__ == "__main__":
    主流程()
