#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
发运调度脚本 - 需求汇总、运力匹配、路径优化、装车排程、在途跟踪
"""
from __future__ import annotations
import json
import math
import sys
from datetime import datetime, timedelta
from typing import Optional


# ══════════════════════════════════════════════
#  核心公式
# ══════════════════════════════════════════════

def calc_transport_cost(distance_km: float, volume_tons: float,
                        C_trans: float = 0.5, C_fixed: float = 500) -> float:
    """运输成本 = 固定费用 + 单位运价 × 距离 × 吨数

    Args:
        distance_km: 距离 (km)
        volume_tons: 运量 (吨)
        C_trans: 单位运价 (元/吨·公里)
        C_fixed: 单次固定费用 (元)
    Returns:
        总运输成本 (元)
    """
    return C_fixed + C_trans * distance_km * volume_tons


def _dist(dist_matrix: dict, frm: str, to: str, default: float = 50) -> float:
    """获取距离（兼容 JSON 字符串键和 Python 元组键）"""
    key = f"{frm}-{to}"
    if key in dist_matrix:
        return dist_matrix[key]
    tup_key = (frm, to)
    if tup_key in dist_matrix:
        return dist_matrix[tup_key]
    return default


def calc_multi_stop_route(stops: list[dict],
                          distance_matrix: dict) -> dict:
    """多站拼车路径计算（最近邻启发式）

    Args:
        stops: [{station_id, demand, time_window, ...}]
        distance_matrix: {"depot-S001": km} 或 {("depot","S001"): km}
    Returns:
        最优路径
    """
    if not stops:
        return {"status": "no_stops"}

    # 从油库出发，按最近邻法构造路径
    unvisited = list(stops)
    route = []
    current = "depot"
    total_dist = 0
    total_time = 0
    load = 0
    max_load = stops[0].get("truck_capacity", 20)  # 默认20吨

    while unvisited:
        # 找最近的未访问站
        nearest = None
        nearest_dist = float("inf")
        for s in unvisited:
            dist = _dist(distance_matrix, current, s["station_id"],
                         s.get("distance_from_depot", 100))
            if dist < nearest_dist:
                nearest_dist = dist
                nearest = s

        if nearest is None:
            break

        # 检查载重
        if load + nearest.get("demand", 0) > max_load:
            # 超载，先回油库卸货再出发
            return_dist = _dist(distance_matrix, current, "depot", 50)
            route.append({"to": "depot", "type": "return",
                          "dist": return_dist, "reason": "满载"})
            total_dist += return_dist
            total_time += return_dist / 40  # 40km/h 平均速度
            load = 0
            current = "depot"
            continue

        route.append({
            "to": nearest["station_id"],
            "dist": nearest_dist,
            "demand": nearest.get("demand", 0),
            "time_window": nearest.get("time_window", ""),
        })
        total_dist += nearest_dist
        total_time += nearest_dist / 40  # 行驶时间
        total_time += 0.5  # 卸车时间 0.5h
        load += nearest.get("demand", 0)
        current = nearest["station_id"]
        unvisited.remove(nearest)

    # 返回油库
    return_dist = _dist(distance_matrix, current, "depot", 50)
    total_dist += return_dist
    total_time += return_dist / 40

    return {
        "status": "ok",
        "route": route,
        "total_distance_km": round(total_dist, 1),
        "total_time_h": round(total_time, 1),
        "total_demand": load,  # 实际总配送量
        "stops_visited": len(stops) - len(unvisited),
        "remaining_stops": len(unvisited),
    }


def calc_shortage_penalty(shortage_vol: float, C_short: float = 200,
                          duration_days: float = 1) -> float:
    """缺货惩罚成本

    Args:
        shortage_vol: 缺货量 (吨)
        C_short: 单位缺货惩罚 (元/吨·天)
        duration_days: 缺货持续天数
    Returns:
        惩罚成本
    """
    return shortage_vol * C_short * duration_days


# ══════════════════════════════════════════════
#  需求汇总与排序
# ══════════════════════════════════════════════

def prioritize_orders(orders: list[dict]) -> list[dict]:
    """订单按紧急度排序

    紧急度:  紧急缺油(断供风险) > 常规补货 > 备货
    同级内: 按时间窗升序

    Args:
        orders: [{station_id, product, volume, time_window, urgency}]
    Returns:
        排序后订单
    """
    urgency_map = {"emergency": 0, "normal": 1, "stock": 2}

    scored = []
    for o in orders:
        u = urgency_map.get(o.get("urgency", "normal"), 1)
        # 时间窗越早越紧急
        tw = o.get("time_window", "")
        time_score = 0
        if tw:
            try:
                tw_start = tw.split(" ")[1] if " " in tw else tw.split("-")[0]
                t = datetime.strptime(tw_start, "%H:%M")
                time_score = t.hour * 60 + t.minute
            except (ValueError, IndexError):
                time_score = 720  # 默认 12:00

        scored.append((u, time_score, o))

    scored.sort(key=lambda x: (x[0], x[1]))
    ordered = [s[2] for s in scored]

    return ordered


# ══════════════════════════════════════════════
#  运力匹配
# ══════════════════════════════════════════════

def match_fleet(orders: list[dict], trucks: list[dict]) -> dict:
    """运力匹配 - 将订单分配给可用车辆

    Args:
        orders: [{station_id, product, volume(吨), ...}]
        trucks: [{truck_id, capacity(吨), compartments(多仓配置)}]
    Returns:
        匹配方案
    """
    available = [t for t in trucks if t.get("status", "idle") == "idle"]
    # 按载重量降序排列（大车优先）
    available.sort(key=lambda t: t.get("capacity", 0), reverse=True)

    assignments = []
    unassigned = []
    truck_idx = 0

    for o in orders:
        vol = o.get("volume", 0)
        product = o.get("product", "")

        if truck_idx >= len(available):
            unassigned.append(o)
            continue

        truck = available[truck_idx]
        cap = truck.get("capacity", 0)
        if vol <= cap:
            # 一车一站
            assignments.append({
                "truck_id": truck["truck_id"],
                "station_id": o["station_id"],
                "product": product,
                "load": vol,
                "capacity_used": f"{vol/cap*100:.0f}%",
                "type": "single",
            })
            available[truck_idx]["status"] = "assigned"
            truck_idx += 1
        else:
            # 大订单需要多车
            remaining = vol
            while remaining > 0 and truck_idx < len(available):
                truck = available[truck_idx]
                cap = truck.get("capacity", 0)
                load = min(remaining, cap)
                assignments.append({
                    "truck_id": truck["truck_id"],
                    "station_id": o["station_id"],
                    "product": product,
                    "load": load,
                    "capacity_used": f"{load/cap*100:.0f}%",
                    "type": "multi",
                })
                remaining -= load
                available[truck_idx]["status"] = "assigned"
                truck_idx += 1
            if remaining > 0:
                unassigned.append({**o, "unfullfilled": remaining})

    return {
        "status": "ok",
        "assignments": assignments,
        "unassigned_orders": unassigned,
        "trucks_used": len(assignments),
        "trucks_available": len([t for t in trucks if t.get("status") == "idle"]),
    }


# ══════════════════════════════════════════════
#  装车排程
# ══════════════════════════════════════════════

def schedule_loading(assignments: list[dict], N_arm_out: int = 6,
                     load_time_per_truck: float = 0.75) -> dict:
    """装车排程 - 鹤位分配与排队

    Args:
        assignments: [{truck_id, product, load, ...}]
        N_arm_out: 可用鹤位数
        load_time_per_truck: 单车装车时长 (h)
    Returns:
        装车计划
    """
    # 同品号集中装车（减少鹤位清洗）
    sorted_assign = sorted(assignments,
                           key=lambda a: a.get("product", ""))

    schedule = []
    arm_slots = {f"ARM{i+1:02d}": {"current_product": None,
                                    "busy_until": None}
                 for i in range(N_arm_out)}

    now = datetime.now()
    current_time = now

    for a in sorted_assign:
        product = a.get("product", "")
        loaded = False

        # 找同品号可用鹤位
        for arm_id, slot in arm_slots.items():
            if slot["busy_until"] is None or slot["busy_until"] <= current_time:
                if slot["current_product"] is None or slot["current_product"] == product:
                    # 分配鹤位
                    start = max(current_time, slot["busy_until"] or current_time)
                    # 如需切换品号，加清洗时间
                    changeover = 0
                    if slot["current_product"] and slot["current_product"] != product:
                        changeover = 0.25  # 15min 清洗
                    end = start + timedelta(hours=load_time_per_truck + changeover)

                    schedule.append({
                        "truck_id": a["truck_id"],
                        "station_id": a.get("station_id", ""),
                        "product": product,
                        "load": a.get("load"),
                        "arm_id": arm_id,
                        "start_time": start.isoformat(),
                        "end_time": end.isoformat(),
                        "changeover_h": changeover,
                    })
                    slot["current_product"] = product
                    slot["busy_until"] = end
                    loaded = True
                    break

        if not loaded:
            # 所有鹤位都忙，排队到最早空闲的
            earliest = min(arm_slots.items(),
                           key=lambda x: x[1]["busy_until"] or now)
            arm_id, slot = earliest
            start = slot["busy_until"]
            end = start + timedelta(hours=load_time_per_truck)
            schedule.append({
                "truck_id": a["truck_id"],
                "station_id": a.get("station_id", ""),
                "product": product,
                "load": a.get("load"),
                "arm_id": arm_id,
                "start_time": start.isoformat(),
                "end_time": end.isoformat(),
                "changeover_h": 0,
                "note": "排队等待",
            })
            slot["busy_until"] = end

    completion_time = max(s["end_time"] for s in schedule)

    return {
        "status": "ok",
        "planning_time": now.isoformat(),
        "estimated_completion": completion_time,
        "总车次数": len(schedule),
        "鹤位利用率": f"{len(schedule) / (N_arm_out * 8) * 100:.0f}%" if schedule else "0%",
        "schedule": sorted(schedule, key=lambda s: s["start_time"]),
    }


# ══════════════════════════════════════════════
#  发运方案汇总
# ══════════════════════════════════════════════

def generate_dispatch_plan(depot: dict, data: dict) -> dict:
    """生成完整发运方案

    Args:
        depot: 油库信息
        data: {orders, trucks, distance_matrix, biz_params}
    Returns:
        发运方案
    """
    orders = prioritize_orders(data.get("orders", []))
    trucks = data.get("trucks", [])
    dist = data.get("distance_matrix", {})
    biz = data.get("biz_params", {})

    # 1. 运力匹配
    fleet = match_fleet(orders, trucks)

    # 2. 路径规划（多站拼车）
    stops = [{"station_id": a["station_id"],
              "demand": a.get("load", 0),
              "distance_from_depot": _dist(dist, "depot", a["station_id"], 50)}
             for a in fleet["assignments"]
             if a.get("type") == "single"]

    route = calc_multi_stop_route(stops, dist)

    # 3. 装车排程
    loading = schedule_loading(
        fleet["assignments"],
        N_arm_out=depot.get("equipment", {}).get("N_arm_out", 6),
    )

    # 4. 成本估算
    total_cost = 0
    for a in fleet["assignments"]:
        dist_km = _dist(dist, "depot", a["station_id"], 50)
        total_cost += calc_transport_cost(
            dist_km, a.get("load", 0),
            C_trans=biz.get("C_trans", 0.5),
            C_fixed=biz.get("C_fixed", 500),
        )

    return {
        "status": "ok",
        "plan_id": f"DSP-{datetime.now().strftime('%Y%m%d-%H%M%S')}",
        "generated_at": datetime.now().isoformat(),
        "summary": {
            "总订单数": len(orders),
            "已分配": len(fleet["assignments"]),
            "未分配": len(fleet["unassigned_orders"]),
            "使用车辆": fleet["trucks_used"],
            "总运输成本": round(total_cost, 2),
            "总配送里程": round(route.get("total_distance_km", 0), 1),
            "预计完成时间": loading.get("estimated_completion", "N/A"),
        },
        "fleet_assignment": fleet,
        "route_plan": route,
        "loading_schedule": loading,
    }


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    input_data = sys.argv[2] if len(sys.argv) > 2 else "{}"
    data = json.loads(input_data)

    depot = {
        "depot_id": data.get("depot_id", "DK001"),
        "equipment": {"N_arm_out": 6, "R_arm_out": 120},
    }

    if mode == "plan":
        result = generate_dispatch_plan(depot, data)
    elif mode == "prioritize":
        result = {"orders": prioritize_orders(data.get("orders", []))}
    elif mode == "match":
        result = match_fleet(data.get("orders", []), data.get("trucks", []))
    elif mode == "route":
        result = calc_multi_stop_route(
            data.get("stops", []), data.get("distance_matrix", {}))
    elif mode == "loading":
        result = schedule_loading(
            data.get("assignments", []),
            N_arm_out=depot["equipment"]["N_arm_out"])
    else:
        result = {"error": f"未知子命令: {mode}"}

    print(json.dumps(result, ensure_ascii=False, indent=2))
