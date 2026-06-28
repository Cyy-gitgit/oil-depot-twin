#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
油库智能体数字孪生体 - 统一入口
调度入口，按参数调用各子模块

GitHub: https://github.com/Cyy-gitgit/oil-depot-twin
"""
import json
import sys
import subprocess
import os
import io

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))


def run_script(script_name: str, mode: str, data: str) -> dict:
    """运行子脚本并获取结果"""
    script_path = os.path.join(SCRIPTS_DIR, script_name)
    if not os.path.exists(script_path):
        return {"error": f"脚本不存在: {script_path}"}

    result = subprocess.run(
        [sys.executable, script_path, mode, data],
        capture_output=True, timeout=60,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    stdout = result.stdout.decode("utf-8", errors="replace")
    if result.returncode != 0:
        stderr = result.stderr.decode("utf-8", errors="replace")
        return {"error": f"脚本执行失败: {stderr}"}

    try:
        return json.loads(stdout)
    except json.JSONDecodeError as e:
        return {"error": f"JSON解析失败: {e}", "raw": stdout}


def show_help():
    """显示帮助信息"""
    return {
        "可用命令": {
            "init": "初始化油库 - main.py init <参数JSON>",
            "receive": "收油验收 - main.py receive <参数JSON>",
            "store": "仓储管理 - main.py store <参数JSON>",
            "dispatch": "发运调度 - main.py dispatch <参数JSON>",
            "negotiate": "协同磋商 - main.py negotiate <参数JSON>",
        },
        "store 子模式": {
            "check_inventory": "库存检查与预警",
            "replenish_judge": "补货需求判断",
            "allocate": "罐位分配",
            "transfer": "倒罐决策",
            "quality_check": "质检安排",
        },
        "dispatch 子模式": {
            "plan": "完整发运方案",
            "prioritize": "订单紧急度排序",
            "match": "运力匹配",
            "route": "路径规划",
            "loading": "装车排程",
        },
        "negotiate 子模式": {
            "refinery": "与炼厂协商",
            "station": "与加油站协商",
            "truck": "与车辆协商",
            "multi_round": "多轮协商",
        },
    }


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(json.dumps(show_help(), ensure_ascii=False, indent=2))
        sys.exit(0)

    command = sys.argv[1]
    data = sys.argv[2] if len(sys.argv) > 2 else "{}"

    if command in ("-h", "--help", "help", ""):
        print(json.dumps(show_help(), ensure_ascii=False, indent=2))
        sys.exit(0)

    command_map = {
        "init": ("init_depot.py", "init"),
        "receive": ("receive_oil.py", "receive"),
        "store": ("storage_mgmt.py", "check_inventory"),
        "dispatch": ("dispatch.py", "plan"),
        "negotiate": ("negotiate.py", "refinery"),
    }

    if command == "full":
        print(json.dumps({"info": "全流程运行暂未实现，请按顺序依次调用各子命令",
                          "status": "not_implemented"}, ensure_ascii=False, indent=2))
        sys.exit(0)

    if command not in command_map:
        print(json.dumps({"error": f"未知命令: {command}",
                          "可用命令": list(command_map.keys()) + ["full"]},
                         ensure_ascii=False, indent=2))
        sys.exit(1)

    script_name, default_mode = command_map[command]

    if command in ("store", "dispatch", "negotiate"):
        parsed = json.loads(data) if data != "{}" else {}
        mode = parsed.pop("mode", default_mode)
        result = run_script(script_name, mode, json.dumps(parsed, ensure_ascii=False))
    else:
        result = run_script(script_name, default_mode, data)

    print(json.dumps(result, ensure_ascii=False, indent=2))
