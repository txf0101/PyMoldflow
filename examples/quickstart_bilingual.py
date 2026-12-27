"""
面向开源用户的无私人路径快速示例：
演示如何在任意目录下使用 moldflow_kit 完成参数化建模、LHS 采样与中英文双语调用。
"""

import os
from moldflow_kit import (
    MoldflowSession,
    find_moldflow_exe,
    verify_npz,
    导出STEP,
    拉丁超立方采样,
    模流会话,
    生成方板,
    验收数据包,
)


def main():
    work_dir = os.path.abspath("./moldflow_quickstart_work")
    step_path = os.path.join(work_dir, "cad", "square_150.step")
    proj_dir = os.path.join(work_dir, "proj_demo_01")
    out_npz = os.path.join(work_dir, "out_demo_01", "demo_01.npz")

    # 1. 自动探测 runstudy.exe（也可设置环境变量 MOLDFLOW_RUNSTUDY_EXE）
    print("Detected runstudy.exe:", find_moldflow_exe("runstudy.exe"))

    # 2. 生成参数化 CAD 与 LHS 工艺采样
    导出STEP(生成方板(150.0, 2.0), step_path)
    samples = 拉丁超立方采样(
        {"melt_temp": (200.0, 240.0), "mold_temp": (30.0, 60.0), "inj_time": (0.5, 2.0)},
        n_samples=3,
        seed=2026,
        decimals={"melt_temp": 1, "mold_temp": 1, "inj_time": 2},
    )
    proc = samples[0]
    print("Sampled process:", proc)

    # 3. 连接 Moldflow 求解（中文 API 示例；如需英文把 `模流会话` 换成 `MoldflowSession` 即可）
    with 模流会话() as 模流:
        方案 = 模流.新建方案(
            算例名="demo_01",
            模型路径=step_path,
            工程目录=proj_dir,
            网格类型="双层面",
            分析序列="纯充填",
        )
        方案.自动吸附浇口(x=0.0, y=0.0, z=1.0)
        方案.设置工艺(
            熔体温度=proc["melt_temp"],
            模具温度=proc["mold_temp"],
            注射时间=proc["inj_time"],
            切换体积比=98.0,
        )
        方案.开始求解(超时秒数=300)
        方案.导出数据包(out_npz, 物理场=("充填时间", "切换压力", "前沿温度"))

    print("Verify:", 验收数据包(out_npz))


if __name__ == "__main__":
    main()
