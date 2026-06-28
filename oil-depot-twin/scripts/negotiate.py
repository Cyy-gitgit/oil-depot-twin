#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
协同磋商接口 - 与炼厂/加油站/车辆的信息交换和方案协商
"""
import json
import sys
from datetime import datetime


# ══════════════════════════════════════════════
#  与炼厂的协同
# ══════════════════════════════════════════════

def negotiate_with_refinery(depot: dict, data: dict) -> dict:
    """与炼厂发运调度孪生体协同磋商

    Args:
        data: {
            action: "confirm_window" | "adjust_window" | "quality_issue" | "emergency_request"
            ...
        }
    Returns:
        协同结果
    """
    action = data.get("action", "confirm_window")
    batch_id = data.get("batch_id", "")
    product = data.get("product", "")

    if action == "confirm_window":
        # 收油窗口确认
        return {
            "status": "response",
            "方向": "油库→炼厂",
            "batch_id": batch_id,
            "message": f"油库已确认接收 {product} 批次 {batch_id}，建议到达时间窗已返回",
            "window": data.get("suggested_window", {}),
            "response": "confirmed" if data.get("feasible", True) else "adjust_needed",
        }

    elif action == "adjust_window":
        # 调整窗口（因罐容紧张/设备检修等）
        reason = data.get("reason", "")
        suggested = data.get("suggested", {})
        return {
            "status": "response",
            "方向": "油库→炼厂",
            "batch_id": batch_id,
            "message": f"请求调整发运窗口。原因: {reason}",
            "suggested_new_window": suggested,
            "need_reply": True,
        }

    elif action == "quality_issue":
        return {
            "status": "response",
            "方向": "油库→炼厂",
            "batch_id": batch_id,
            "product": product,
            "message": f"批次 {batch_id} 质检不合格，标注隔离",
            "abnormal_items": data.get("abnormal_items", []),
            "severity": "high",
            "require_disposition": True,
        }

    elif action == "emergency_request":
        return {
            "status": "response",
            "方向": "油库→炼厂",
            "product": product,
            "message": f"紧急: {product} 库存告急，请求紧急调配",
            "current_inventory": data.get("current_inventory", 0),
            "urgent_volume": data.get("urgent_volume", 0),
            "latest_arrival_needed": data.get("latest_arrival", ""),
        }

    return {"status": "error", "message": f"未知 action: {action}"}


# ══════════════════════════════════════════════
#  与加油站的协同
# ══════════════════════════════════════════════

def negotiate_with_station(depot: dict, data: dict) -> dict:
    """与加油站数字孪生体协同

    Args:
        data: {
            action: "receive_order" | "delay_notice" | "adjust_plan"
            ...
        }
    Returns:
        协同结果
    """
    action = data.get("action", "receive_order")

    if action == "receive_order":
        # 接收加油站补货订单
        orders = data.get("orders", [])
        return {
            "status": "response",
            "方向": "加油站→油库",
            "received_orders": len(orders),
            "message": f"已接收 {len(orders)} 个站点的补货订单",
            "orders": [{
                "station_id": o.get("station_id"),
                "product": o.get("product"),
                "volume_tons": o.get("volume"),
                "time_window": o.get("time_window"),
                "urgency": o.get("urgency", "normal"),
                "status": "pending" if o.get("volume", 0) <= 20000 else "需拆分",
            } for o in orders],
        }

    elif action == "delay_notice":
        return {
            "status": "response",
            "方向": "油库→加油站",
            "station_id": data.get("station_id"),
            "message": (f"配送将延迟。原定 {data.get('original_time', '')} "
                        f"调整为 {data.get('new_time', '')}。原因: {data.get('reason', '')}"),
            "impact": {
                "delay_hours": data.get("delay_hours"),
                "预计到站": data.get("new_time"),
            },
            "suggestion": "请站端调整库存预期",
        }

    elif action == "adjust_plan":
        return {
            "status": "response",
            "方向": "加油站→油库",
            "station_id": data.get("station_id"),
            "message": (f"站点库存变化，请求调整配送计划。"
                        f"原计划 {data.get('original_volume')}吨 "
                        f"调整为 {data.get('adjusted_volume')}吨"),
        }

    return {"status": "error", "message": f"未知 action: {action}"}


# ══════════════════════════════════════════════
#  与车辆的协同
# ══════════════════════════════════════════════

def negotiate_with_truck(depot: dict, data: dict) -> dict:
    """与油罐车数字孪生体协同

    Args:
        data: {
            action: "assign" | "track" | "reroute" | "breakdown"
            ...
        }
    Returns:
        协同结果
    """
    action = data.get("action", "assign")

    if action == "assign":
        return {
            "status": "response",
            "方向": "油库→车辆",
            "truck_id": data.get("truck_id"),
            "message": f"车辆 {data.get('truck_id')} 已分配装车鹤位",
            "assignment": {
                "arm_id": data.get("arm_id"),
                "loading_time": data.get("loading_time"),
                "route": data.get("route", []),
                "stations": data.get("stations", []),
            },
        }

    elif action == "track":
        return {
            "status": "response",
            "方向": "车辆→油库",
            "truck_id": data.get("truck_id"),
            "position": data.get("position"),
            "speed": data.get("speed", 0),
            "eta": data.get("eta", ""),
            "status": data.get("status", "on_route"),
        }

    elif action == "reroute":
        return {
            "status": "response",
            "方向": "油库→车辆",
            "truck_id": data.get("truck_id"),
            "message": (f"线路调整: {data.get('original_route')} "
                        f"→ {data.get('new_route')}"),
            "reason": data.get("reason", ""),
            "new_eta": data.get("new_eta"),
        }

    elif action == "breakdown":
        return {
            "status": "response",
            "方向": "车辆→油库",
            "truck_id": data.get("truck_id"),
            "message": f"车辆故障: {data.get('fault_desc', '')}",
            "location": data.get("location"),
            "action_needed": "补派车辆" if data.get("need_backup") else "等待维修",
            "backup_truck": data.get("backup_truck_id") if data.get("need_backup") else None,
        }

    return {"status": "error", "message": f"未知 action: {action}"}


# ══════════════════════════════════════════════
#  多轮协商流程
# ══════════════════════════════════════════════

def multi_round_negotiation(depot: dict, data: dict) -> dict:
    """多轮协商 - 多个孪生体之间的冲突消解

    Args:
        data: {
            round: 当前轮次,
            conflicts: [{type, desc, parties, severity}],
            proposals: [{from_agent, content}],
        }
    Returns:
        本轮协商结果
    """
    round_n = data.get("round", 1)
    max_rounds = data.get("max_rounds", 5)
    conflicts = data.get("conflicts", [])
    proposals = data.get("proposals", [])

    # 冲突消解状态
    resolved = []
    remaining = []

    for c in conflicts:
        severity = c.get("severity", "medium")

        # 简单冲突规则：供需双方让步策略
        if severity == "high":
            # 高严重度：强制调整
            resolved.append({
                **c,
                "resolution": "强制调整",
                "由调度长决策": True,
            })
        elif severity == "medium":
            # 中严重度：各让一步
            resolved.append({
                **c,
                "resolution": "协商让步",
                "oil_depot_adjust": c.get("oil_depot_adjust", ""),
                "counterparty_adjust": c.get("counterparty_adjust", ""),
            })
        else:
            # 低严重度：记录，下一轮再议
            remaining.append(c)

    all_resolved = len(remaining) == 0 or round_n >= max_rounds

    return {
        "status": "ok",
        "round": round_n,
        "max_rounds": max_rounds,
        "total_conflicts": len(conflicts),
        "resolved": len(resolved),
        "remaining": len(remaining),
        "协商收敛": all_resolved,
        "message": (f"第{round_n}轮协商完成: "
                    f"解决{len(resolved)}个冲突, "
                    f"剩余{len(remaining)}个"),
        "resolved_conflicts": resolved,
        "remaining_conflicts": remaining,
        "consensus_proposals": proposals,
    }


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "negotiate"
    input_data = sys.argv[2] if len(sys.argv) > 2 else "{}"
    data = json.loads(input_data)

    depot = {"depot_id": data.get("depot_id", "DK001")}

    if mode == "refinery":
        result = negotiate_with_refinery(depot, data)
    elif mode == "station":
        result = negotiate_with_station(depot, data)
    elif mode == "truck":
        result = negotiate_with_truck(depot, data)
    elif mode == "multi_round":
        result = multi_round_negotiation(depot, data)
    else:
        result = {"error": f"未知子命令: {mode}"}

    print(json.dumps(result, ensure_ascii=False, indent=2))
