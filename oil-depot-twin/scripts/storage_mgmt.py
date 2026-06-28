#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
仓储管理脚本 - 库存监控、补货判断、罐位分配、倒罐决策、质检安排
"""
from __future__ import annotations
import io
import json
import math
import sys
from datetime import datetime, timedelta
from typing import Optional


# ══════════════════════════════════════════════
#  核心公式
# ══════════════════════════════════════════════

def calc_safety_stock(Z: float, sigma_d: float, L: float) -> float:
    """安全库存 SS = Z × σ_d × √L

    Args:
        Z: 服务水平系数 (95%→1.65, 99%→2.33)
        sigma_d: 日需求量标准差
        L: 补货提前期 (天)
    Returns:
        安全库存量 (m³)
    """
    return Z * sigma_d * math.sqrt(L)


def calc_reorder_point(d_avg: float, L: float, SS: float) -> float:
    """补货点 ROP = d_avg × L + SS

    Args:
        d_avg: 日均销量 (m³/天)
        L: 补货提前期 (天)
        SS: 安全库存
    Returns:
        补货点库存水平
    """
    return d_avg * L + SS


def calc_forecast_inventory(V_cur: float, V_in_planned: float,
                            d_avg: float, T_days: float) -> float:
    """预测T天后的库存

    Args:
        V_cur: 当前库存
        V_in_planned: 已计划入库量
        d_avg: 日均出库量
        T_days: 预测天数
    Returns:
        预测库存
    """
    return V_cur + V_in_planned - d_avg * T_days


def calc_economic_order_qty(D_annual: float, S: float,
                            H: float) -> float:
    """经济订购批量 EOQ = √(2DS/H)

    Args:
        D_annual: 年需求量
        S: 单次订购成本
        H: 单位年持有成本
    Returns:
        经济订购批量
    """
    if H <= 0:
        return D_annual / 12  # fallback: 一个月量
    return math.sqrt(2 * D_annual * S / H)


# ══════════════════════════════════════════════
#  库存监控
# ══════════════════════════════════════════════

def check_inventory(tanks: list[dict],
                    biz_params: dict) -> dict:
    """全库库存检查与预警

    Args:
        tanks: 储罐列表
        biz_params: 业务参数
    Returns:
        检查结果，含预警列表
    """
    warnings = []
    summary = []

    for t in tanks:
        usage_pct = t["V_cur"] / t["V_upper"] * 100
        item = {
            "tank_id": t["tank_id"],
            "product": t["product"],
            "V_cur": t["V_cur"],
            "V_upper": t["V_upper"],
            "V_lower": t["V_lower"],
            "利用率": f"{usage_pct:.1f}%",
        }

        # 低液位预警
        if t["V_cur"] <= t["V_lower"] * 1.05:
            item["预警等级"] = "[紧急]"
            item["预警原因"] = "库存极低，接近安全下限，需紧急补货"
            warnings.append(item)
        elif t["V_cur"] <= t["V_lower"] * 1.3:
            item["预警等级"] = "[警告]"
            item["预警原因"] = "库存偏低，建议安排补货"
            warnings.append(item)

        # 高液位预警
        if t["V_cur"] >= t["V_upper"] * 0.95:
            item["预警等级"] = "[紧急]"
            item["预警原因"] = "库存极高，接近操作上限，需安排出库"
            warnings.append(item)
        elif t["V_cur"] >= t["V_upper"] * 0.85:
            item["预警等级"] = "[警告]"
            item["预警原因"] = "库存偏高，注意后续收油安排"
            warnings.append(item)

        summary.append(item)

    total_V = sum(t["V_cur"] for t in tanks)
    total_cap = sum(t["V_upper"] for t in tanks)

    return {
        "status": "ok",
        "总库存": round(total_V, 1),
        "总可用容量": round(total_cap, 1),
        "总体利用率": f"{total_V / total_cap * 100:.1f}%" if total_cap > 0 else "N/A",
        "预警数": len(warnings),
        "warnings": warnings,
        "tanks": summary,
    }


# ══════════════════════════════════════════════
#  补货需求判断
# ══════════════════════════════════════════════

def judge_replenishment(tanks: list[dict],
                        biz_params: dict) -> dict:
    """补货需求判断

    Args:
        tanks: 储罐列表
        biz_params: 业务参数
    Returns:
        各品号的补货建议
    """
    Z = biz_params.get("Z", 1.65)
    L = biz_params.get("L", 3)
    d_avg_all = biz_params.get("d_avg", {})
    sigma_d_all = biz_params.get("sigma_d", {})
    T_forecast = biz_params.get("T_forecast", 7)  # 预测天数

    # 按品号汇总
    products = {}
    for t in tanks:
        p = t["product"]
        if p not in products:
            products[p] = {"tanks": [], "total_cur": 0, "total_in": 0}
        products[p]["tanks"].append(t)
        products[p]["total_cur"] += t["V_cur"]
        products[p]["total_in"] += t.get("V_in_planned", 0)

    replenish_reqs = []
    for product, info in products.items():
        d_avg = d_avg_all.get(product, 50)
        sigma_d = sigma_d_all.get(product, 10)
        V_cur = info["total_cur"]
        V_in = info["total_in"]

        SS = calc_safety_stock(Z, sigma_d, L)
        ROP = calc_reorder_point(d_avg, L, SS)
        V_forecast = calc_forecast_inventory(V_cur, V_in, d_avg, T_forecast)

        # 计算各罐可用容量总和
        total_avail = sum(t["V_upper"] - t["V_cur"] for t in info["tanks"]
                          if t["status"] == "idle")

        need_replenish = V_forecast <= ROP

        item = {
            "product": product,
            "当前库存": round(V_cur, 1),
            "日均销量": d_avg,
            "安全库存(SS)": round(SS, 1),
            "补货点(ROP)": round(ROP, 1),
            "预测{}天后库存".format(T_forecast): round(V_forecast, 1),
            "可用罐容": round(total_avail, 1),
            "建议补货": need_replenish,
        }

        if need_replenish:
            # 计算建议补货量
            EOQ = calc_economic_order_qty(
                D_annual=d_avg * 365,
                S=biz_params.get("order_cost", 1000),
                H=biz_params.get("holding_cost", 50),
            )
            max_can_receive = min(EOQ, total_avail * 0.9)
            item["建议补货量"] = round(max_can_receive, 1)
            item["建议到货时间"] = (datetime.now() + timedelta(days=L)).isoformat()
            item["补货原因"] = "预测{}天后库存({:.0f}) 低于补货点({:.0f})".format(
                T_forecast, V_forecast, ROP)

        replenish_reqs.append(item)

    return {
        "status": "ok",
        "判断日期": datetime.now().isoformat(),
        "补货需求数": sum(1 for r in replenish_reqs if r["建议补货"]),
        "replenish_requests": replenish_reqs,
    }


# ══════════════════════════════════════════════
#  罐位分配
# ══════════════════════════════════════════════

def allocate_tanks(tanks: list[dict], plan: list[dict]) -> dict:
    """罐位分配 - 为收发计划预分配储罐

    Args:
        tanks: 储罐列表
        plan: 收发计划列表 [{type, product, volume, time}]
    Returns:
        分配方案
    """
    assignments = []
    for item in plan:
        product = item["product"]
        volume = item["volume"]

        # 找到最佳罐
        candidates = [
            t for t in tanks
            if t["product"] == product
            and t["status"] == "idle"
            and t["V_upper"] - t["V_cur"] >= volume
        ]
        candidates.sort(key=lambda t: t["V_cur"])  # 填空优先

        if candidates:
            chosen = candidates[0]
            assignments.append({
                "task": item,
                "tank_id": chosen["tank_id"],
                "分配前库存": chosen["V_cur"],
                "分配后库存": round(chosen["V_cur"] + volume, 1) if item["type"] == "in"
                else round(chosen["V_cur"] - volume, 1),
                "status": "assigned",
            })
        else:
            assignments.append({
                "task": item,
                "tank_id": None,
                "status": "failed",
                "reason": f"无可用罐接收 {product} {volume}m³",
            })

    return {"status": "ok", "assignments": assignments}


# ══════════════════════════════════════════════
#  倒罐决策
# ══════════════════════════════════════════════

def evaluate_transfer(tanks: list[dict], source_id: str,
                      target_id: str, volume: float,
                      available_window: float) -> dict:
    """倒罐可行性评估

    Args:
        tanks: 储罐列表
        source_id: 源罐
        target_id: 目标罐
        volume: 倒罐量
        available_window: 可用时间窗 (h)
    Returns:
        评估结果
    """
    source = next((t for t in tanks if t["tank_id"] == source_id), None)
    target = next((t for t in tanks if t["tank_id"] == target_id), None)

    if not source or not target:
        return {"status": "failed", "reason": "源罐或目标罐不存在"}

    # 源罐是否够量
    if source["V_cur"] - volume < source["V_lower"]:
        return {"status": "failed",
                "reason": f"源罐{source_id}出库后{source['V_cur'] - volume:.0f} < 下限{source['V_lower']:.0f}"}

    # 目标罐能否接收
    if target["V_cur"] + volume > target["V_upper"]:
        return {"status": "failed",
                "reason": f"目标罐{target_id}接收后{target['V_cur'] + volume:.0f} > 上限{target['V_upper']:.0f}"}

    # 油品相容性
    if source["product"] != target["product"]:
        return {"status": "failed",
                "reason": f"油品不兼容: {source['product']} → {target['product']}"}

    # 时间估算
    pump_rate = 150  # 倒罐泵速率 m³/h
    duration = volume / pump_rate
    if duration > available_window:
        return {"status": "failed",
                "reason": f"倒罐时长{duration:.1f}h > 可用窗口{available_window}h"}

    return {
        "status": "feasible",
        "source": source_id,
        "target": target_id,
        "product": source["product"],
        "volume": round(volume, 1),
        "预估时长": round(duration, 1),
        "source_after": round(source["V_cur"] - volume, 1),
        "target_after": round(target["V_cur"] + volume, 1),
    }


# ══════════════════════════════════════════════
#  质检安排
# ══════════════════════════════════════════════

def schedule_quality_checks(tanks: list[dict],
                            last_check: dict = None) -> dict:
    """生成质检任务安排

    Args:
        tanks: 储罐列表
        last_check: 上次质检记录 {tank_id: date}
    Returns:
        质检任务清单
    """
    now = datetime.now()
    tasks = []

    for t in tanks:
        last = last_check.get(t["tank_id"]) if last_check else None
        if last:
            last_date = datetime.fromisoformat(last) if isinstance(last, str) else last
            days_since = (now - last_date).days
        else:
            days_since = 999  # 从未质检

        # 常规周期 30 天，若最近有不合格则加速到 7 天
        T_check = 7 if t.get("quality_flag", "ok") == "abnormal" else 30

        if days_since >= T_check:
            tasks.append({
                "tank_id": t["tank_id"],
                "product": t["product"],
                "V_cur": t["V_cur"],
                "上次质检": last or "无记录",
                "距上次天数": days_since,
                "质检周期": T_check,
                "建议质检时间": now.isoformat(),
                "检查项目": ["密度", "硫含量", "辛烷值/十六烷值",
                          "馏程", "闪点", "水含量", "机械杂质"],
                "优先级": "高" if days_since >= T_check * 1.5 else "中",
            })

    return {
        "status": "ok",
        "待质检罐数": len(tasks),
        "tasks": tasks,
    }


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
    mode = sys.argv[1] if len(sys.argv) > 1 else "check_inventory"
    input_data = sys.argv[2] if len(sys.argv) > 2 else "{}"
    data = json.loads(input_data)

    tanks = data.get("tanks", [
        {"tank_id": "T01", "product": "92#汽油", "V_max": 5000,
         "V_upper": 4500, "V_lower": 400, "V_cur": 2500, "status": "idle"},
        {"tank_id": "T02", "product": "92#汽油", "V_max": 5000,
         "V_upper": 4500, "V_lower": 400, "V_cur": 1000, "status": "idle"},
        {"tank_id": "T03", "product": "95#汽油", "V_max": 3000,
         "V_upper": 2700, "V_lower": 240, "V_cur": 200, "status": "idle"},
        {"tank_id": "T04", "product": "0#柴油",  "V_max": 5000,
         "V_upper": 4500, "V_lower": 400, "V_cur": 4300, "status": "idle"},
    ])
    biz_params = data.get("biz_params", {
        "Z": 1.65, "L": 3, "T_forecast": 7,
        "d_avg": {"92#汽油": 200, "95#汽油": 120, "0#柴油": 180},
        "sigma_d": {"92#汽油": 30, "95#汽油": 20, "0#柴油": 25},
        "order_cost": 1000, "holding_cost": 50,
    })

    if mode == "check_inventory":
        result = check_inventory(tanks, biz_params)
    elif mode == "replenish_judge":
        result = judge_replenishment(tanks, biz_params)
    elif mode == "allocate":
        result = allocate_tanks(tanks, data.get("plan", []))
    elif mode == "transfer":
        result = evaluate_transfer(
            tanks, data.get("source_id"),
            data.get("target_id"), data.get("volume", 0),
            data.get("window_h", 4))
    elif mode == "quality_check":
        result = schedule_quality_checks(tanks, data.get("last_check"))
    else:
        result = {"error": f"未知子命令: {mode}"}

    print(json.dumps(result, ensure_ascii=False, indent=2))
