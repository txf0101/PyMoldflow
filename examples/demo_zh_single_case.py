"""
moldflow_kit 中文 API 单算例端到端示例脚本（无硬编码本机路径，支持命令行参数）。

用法：
  # 直接使用内置参数化建模生成 150×150×2.0 mm 方板并求解
  python examples/demo_zh_single_case.py

  # 或指定自己的 STEP 模型与工作目录
  python examples/demo_zh_single_case.py --step ./my_part.step --work-dir ./work_demo
"""

import argparse
import os

from moldflow_kit import 导出STEP, 模流会话, 生成方板, 验收数据包


def main():
    parser = argparse.ArgumentParser(description="moldflow_kit 中文 API 单算例示例")
    parser.add_argument("--case-id", default="demo_zh_square150", help="算例名（建议使用纯英文/数字）")
    parser.add_argument("--step", default="", help="可选：外部 STEP 模型路径；留空则自动生成 150×150×2.0 mm 方板")
    parser.add_argument("--work-dir", default="./work_demo", help="工作目录（保存工程与导出结果）")
    args = parser.parse_args()

    工作目录 = os.path.abspath(args.work_dir)
    算例名 = args.case_id
    模型路径 = os.path.abspath(args.step) if args.step else os.path.join(工作目录, "cad", f"{算例名}.step")
    工程目录 = os.path.join(工作目录, f"proj_{算例名}")
    输出数据包 = os.path.join(工作目录, f"out_{算例名}", f"{算例名}.npz")

    if not args.step:
        导出STEP(生成方板(150.0, 2.0), 模型路径)

    with 模流会话() as 模流:
        方案 = 模流.新建方案(
            算例名=算例名,
            模型路径=模型路径,
            工程目录=工程目录,
            网格类型="双层面",
        )
        print("网格质量:", 方案.网格质量(), flush=True)

        浇口信息 = 方案.自动吸附浇口(x=0.0, y=0.0, z=1.0)
        print("浇口吸附:", 浇口信息, flush=True)

        方案.设置工艺(
            熔体温度=220.0,
            模具温度=45.0,
            注射时间=1.2,
            切换体积比=98.0,
        )

        求解信息 = 方案.开始求解(超时秒数=300)
        print("求解完成:", 求解信息, flush=True)

        导出信息 = 方案.导出数据包(
            保存路径=输出数据包,
            物理场=("充填时间", "切换压力", "前沿温度"),
            附加信息={"thickness_mm": 2.0},
        )
        print("导出完成:", 导出信息, flush=True)

    验收报告 = 验收数据包(输出数据包)
    print("验收报告:", 验收报告, flush=True)

    assert 验收报告["n_nodes"] > 0
    assert 验收报告["nan_counts"]["fill_time_s"] == 0
    assert 验收报告["nan_counts"]["temp_front_c"] == 0
    assert 验收报告["gate_fill_time_s"] < 0.05
    assert abs(验收报告["gate_pressure_vp_mpa"] - 验收报告["max_pressure_vp_mpa"]) < 0.1
    print("端到端实测全部断言通过！", flush=True)


if __name__ == "__main__":
    main()
