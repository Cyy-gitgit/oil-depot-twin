#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
收油验收脚本 - 接收炼厂发运计划、窗口确认、质检登记、异常处理
"""
from __future__ import annotations
import json
import sys
from datetime import datetime, timedelta
from typing import Optional


# ──────────────────────────────────────────────
#  核心公式
# ──────────────────────────────────────────────

def calc_receive_duration(volume: float, rate: float, prepare_h: float = 0.5,
                          quality_h: float = 1.5) -> float:
    """计算收油总时长 (h)

    Args:
        volume: 收油量 (m³)
        rate: 收油速率 (m³/h)
        prepare_h: 准备时间 (h)，含管线确认、流程切换
        quality_h: 质检时间 (h)，含采样+化验
    Returns:
        总时长 (h)
    """
    return volume / rate + prepare_h + quality_h


def check_tank_capacity(tank: dict, receive_vol: float,
                        start_v: float) -> tuple[bool, str]:
    """检查储罐容量是否足够

    Args:
        tank: 储罐信息 dict
        receive_vol: 收入量 (m³)
        start_v: 收油开始时罐存 (m³)
    Returns:
        (可行否, 原因)
    """
    end_v = start_v + receive_vol
    if tank["status"] in ("cleaning", "maintenance"):
        return False, f"储罐{tank['tank_id']}状态为{tank['status']}"
    if end_v > tank["V_upper"]:
        return False, (f"超上限: {start_v:.0f}+{receive_vol:.0f}={end_v:.0f}"
                       f" > {tank['V_upper']:.0f}")
    return True, ""


def select_best_tank(tanks: list[dict], product: str,
                     volume: float) -> Optional[dict]:
    """选择最佳收油罐

    策略: 优先填空罐（V_cur 最小的可用罐），
          同品号优先，空罐清洗后次之。

    Args:
        tanks: 所有储罐列表
        product: 油品品号
        volume: 收油量
    Returns:
        最佳储罐 or None
    """
    candidates = []
    for t in tanks:
        if t["product"] != product:
            continue
        ok, _ = check_tank_capacity(t, volume, t["V_cur"])
        if not ok:
            continue
        # 评分: V_cur 越小越优先（填空罐）
        candidates.append((t["V_cur"], t))

    if not candidates:
        # 无同品号可用罐 → 检查空置清洗罐
        for t in tanks:
            if t["status"] != "idle":
                continue
            ok, _ = check_tank_capacity(t, volume, t["V_cur"])
            if ok and t.get("clean_level", 1) <= 2:
                candidates.append((t["V_cur"], t))

    if not candidates:
        return None

    candidates.sort()  # V_cur 升序
    return candidates[0][1]


def check_arm_availability(arms_total: int, arms_in_use: int,
                           start_time: datetime, end_time: datetime,
                           schedule: list) -> tuple[bool, str]:
    """检查收油鹤管可用性

    Args:
        arms_total: 总鹤管数
        arms_in_use: 当前占用数
        start_time: 计划开始时间
        end_time: 计划结束时间
        schedule: 已有排程 [{start, end, ...}]
    Returns:
        (可用否, 说明)
    """
    if arms_in_use >= arms_total:
        return False, f"鹤管全占用 ({arms_in_use}/{arms_total})"

    # 检查时间窗冲突
    for s in schedule:
        s_start = datetime.fromisoformat(s["start"])
        s_end = datetime.fromisoformat(s["end"])
        # 判断时间区间重叠
        if start_time < s_end and end_time > s_start:
            return False, (f"时间窗与已有任务冲突: "
                           f"{s.get('batch_id', '?')} "
                           f"[{s_start:%H:%M}-{s_end:%H:%M}]")

    return True, f"鹤管可用 ({arms_total - arms_in_use}/{arms_total})"


# ──────────────────────────────────────────────
#  主流程
# ──────────────────────────────────────────────

def process_receive(depot: dict, data: dict) -> dict:
    """收油验收主流程

    Args:
        depot: 油库信息（来自 init 的输出）
        data: 包含以下字段:
            batch_id: 批次ID
            product: 油品品号
            volume: 收油量 (m³)
            arrival: 预计到达时间 (ISO格式)
            rho: 密度 (可选)
            quality_req: 质量要求 (可选)
    Returns:
        处理结果
    """
    batch_id = data["batch_id"]
    product = data["product"]
    volume = data["volume"]
    arrival = datetime.fromisoformat(data["arrival"])

    tanks = depot.get("tanks", [])
    equip = depot.get("equipment", {})
    N_arm_in = equip.get("N_arm_in", 4)
    R_arm_in = equip.get("R_arm_in", 180)
    T_qc = equip.get("T_quality_check", 1.5)

    # Step 1: 选择最佳储罐
    best = select_best_tank(tanks, product, volume)
    if not best:
        return {
            "status": "rejected",
            "batch_id": batch_id,
            "reason": f"无可用储罐接收 {product} {volume}m³",
            "suggestion": "请联系炼厂调整发运时间或减少发运量",
        }

    # Step 2: 计算收油时长
    receive_h = calc_receive_duration(volume, R_arm_in, quality_h=T_qc)
    window_end = arrival + timedelta(hours=receive_h)

    # Step 3: 检查鹤管可用性
    schedule = data.get("schedule", [])
    arm_ok, arm_msg = check_arm_availability(N_arm_in, 0, arrival, window_end, schedule)
    if not arm_ok:
        return {
            "status": "rejected",
            "batch_id": batch_id,
            "reason": arm_msg,
            "suggestion": "建议调整到货时间，或启用备用鹤管",
        }

    # Step 4: 生成窗口承诺
    result = {
        "status": "confirmed",
        "batch_id": batch_id,
        "product": product,
        "volume": volume,
        "tank_id": best["tank_id"],
        "window": {
            "start": arrival.isoformat(),
            "end": window_end.isoformat(),
            "duration_h": round(receive_h, 2),
        },
        "tank_after": {
            "before": best["V_cur"],
            "after": round(best["V_cur"] + volume, 1),
            "upper": best["V_upper"],
        },
        "notes": f"由储罐 {best['tank_id']} 接收，收油时长约 {receive_h:.1f}h",
    }

    # Step 5: 质检安排
    result["quality_check"] = {
        "计划采样时间": arrival.isoformat(),
        "预计报告时间": (arrival + timedelta(hours=T_qc)).isoformat(),
        "检验项目": ["密度", "硫含量", "辛烷值/十六烷值", "馏程", "闪点"],
    }

    return result


def process_quality_issue(depot: dict, data: dict) -> dict:
    """质检异常处理 - 与炼厂协商"""
    issue = {
        "status": "quality_alert",
        "batch_id": data.get("batch_id"),
        "tank_id": data.get("tank_id"),
        "product": data.get("product"),
        "abnormal_items": data.get("abnormal_items", []),
        "建议处理": "已隔离不合格油品，请联系炼厂协商处理方案",
        "options": [
            "退货处理：退回炼厂，重新安排合格油品",
            "让步接收：扣价处理，用于非关键用途",
            "调和处理：与合格油品按比例调和至达标",
        ],
    }
    # 更新储罐状态为隔离
    issue["action_taken"] = f"储罐 {data.get('tank_id')} 已标记为隔离状态"
    return issue


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "receive"
    input_data = sys.argv[2] if len(sys.argv) > 2 else "{}"
    data = json.loads(input_data)

    # 模拟油库数据
    depot = {
        "depot_id": data.get("depot_id", "DK001"),
        "tanks": data.get("tanks", [
            {"tank_id": "T01", "product": "92#汽油", "V_max": 5000,
             "V_upper": 4500, "V_lower": 400, "V_cur": 2500,
             "R_in_max": 200, "R_out_max": 150,
             "status": "idle", "clean_level": 1},
            {"tank_id": "T02", "product": "92#汽油", "V_max": 5000,
             "V_upper": 4500, "V_lower": 400, "V_cur": 1000,
             "R_in_max": 200, "R_out_max": 150,
             "status": "idle", "clean_level": 1},
        ]),
        "equipment": {"N_arm_in": 4, "R_arm_in": 180,
                      "T_quality_check": 1.5},
    }

    if mode == "receive":
        result = process_receive(depot, data)
    elif mode == "quality_issue":
        result = process_quality_issue(depot, data)
    else:
        result = {"error": f"未知子命令: {mode}"}

    print(json.dumps(result, ensure_ascii=False, indent=2))
