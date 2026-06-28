#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
油库初始化脚本 - 配置储罐、设备、业务参数，构建油库数字孪生体
"""
from __future__ import annotations
import json
import sys
from typing import Any


# ──────────────────────────────────────────────
#  数据结构定义
# ──────────────────────────────────────────────

class Tank:
    """储罐"""

    def __init__(self, tank_id: str, product: str, V_max: float,
                 R_in_max: float = 200, R_out_max: float = 150,
                 clean_level: int = 1, status: str = "idle",
                 V_cur: float = 0, T_oil: float = 25, rho: float = 745):
        self.tank_id = tank_id
        self.product = product
        self.V_max = V_max
        self.V_upper = V_max * 0.9  # 安全操作上限
        self.V_lower = V_max * 0.08  # 安全操作下限
        self.V_cur = V_cur
        self.R_in_max = R_in_max
        self.R_out_max = R_out_max
        self.T_oil = T_oil
        self.rho = rho
        self.clean_level = clean_level
        self.status = status

    @property
    def V_avail(self) -> float:
        """可用容量"""
        return self.V_upper - self.V_cur

    def can_receive(self, volume: float) -> tuple[bool, str]:
        """判断能否接收指定量油品"""
        if self.status in ("cleaning", "maintenance"):
            return False, f"储罐 {self.tank_id} 当前状态为 {self.status}，不可收油"
        if self.V_cur + volume > self.V_upper:
            return False, (f"储罐 {self.tank_id} 容量不足: "
                           f"当前 {self.V_cur:.1f} + 收入 {volume:.1f} > 上限 {self.V_upper:.1f}")
        return True, ""

    def can_send(self, volume: float) -> tuple[bool, str]:
        """判断能否发出指定量油品"""
        if self.V_cur - volume < self.V_lower:
            return False, (f"储罐 {self.tank_id} 出库后库存不足: "
                           f"当前 {self.V_cur:.1f} - 发出 {volume:.1f} < 下限 {self.V_lower:.1f}")
        return True, ""

    def to_dict(self) -> dict:
        return {
            "tank_id": self.tank_id,
            "product": self.product,
            "V_max": self.V_max,
            "V_upper": round(self.V_upper, 1),
            "V_lower": round(self.V_lower, 1),
            "V_cur": round(self.V_cur, 1),
            "V_avail": round(self.V_avail, 1),
            "R_in_max": self.R_in_max,
            "R_out_max": self.R_out_max,
            "T_oil": self.T_oil,
            "rho": self.rho,
            "clean_level": self.clean_level,
            "status": self.status,
        }


class Equipment:
    """设备资源"""

    def __init__(self, N_arm_in: int = 4, N_arm_out: int = 6,
                 R_arm_in: float = 180, R_arm_out: float = 120,
                 T_quality_check: float = 1.5, T_truck_load: float = 0.75,
                 T_tank_clean: float = 48):
        self.N_arm_in = N_arm_in          # 收油鹤管数
        self.N_arm_out = N_arm_out        # 发油鹤位数
        self.R_arm_in = R_arm_in          # 单管收油速率(m³/h)
        self.R_arm_out = R_arm_out        # 单鹤位发油速率(m³/h)
        self.T_quality_check = T_quality_check  # 质检时长(h)
        self.T_truck_load = T_truck_load        # 单车装车时长(h)
        self.T_tank_clean = T_tank_clean        # 单罐清洗时长(h)

    def to_dict(self) -> dict:
        return self.__dict__.copy()


class BusinessParams:
    """业务参数"""

    def __init__(self, SS_days: float = 7, L: float = 3,
                 Z: float = 1.65, d_avg: dict = None,
                 sigma_d: dict = None,
                 C_fixed: float = 500, C_trans: float = 0.5,
                 C_short: float = 200):
        self.SS_days = SS_days           # 安全库存天数
        self.L = L                       # 补货提前期(天)
        self.Z = Z                       # 服务水平系数
        self.d_avg = d_avg or {}         # {品号: 日均销量}
        self.sigma_d = sigma_d or {}     # {品号: 日销量标准差}
        self.C_fixed = C_fixed           # 单次发运固定费用
        self.C_trans = C_trans           # 元/吨·公里
        self.C_short = C_short           # 元/吨·天

    def to_dict(self) -> dict:
        return self.__dict__.copy()


class OilDepot:
    """油库数字孪生体"""

    def __init__(self, depot_id: str, name: str,
                 tanks: list[Tank], equipment: Equipment = None,
                 biz_params: BusinessParams = None):
        self.depot_id = depot_id
        self.name = name
        self.tanks: dict[str, Tank] = {t.tank_id: t for t in tanks}
        self.equipment = equipment or Equipment()
        self.biz_params = biz_params or BusinessParams()

    def get_tanks_by_product(self, product: str) -> list[Tank]:
        """获取指定品号的所有可用储罐"""
        return [t for t in self.tanks.values() if t.product == product
                and t.status not in ("cleaning", "maintenance")]

    def list_tanks(self) -> list[dict]:
        """列出所有储罐状态"""
        return [t.to_dict() for t in self.tanks.values()]

    def summary(self) -> dict:
        """油库概要"""
        total_cap = sum(t.V_max for t in self.tanks.values())
        total_cur = sum(t.V_cur for t in self.tanks.values())
        products = set(t.product for t in self.tanks.values())
        return {
            "depot_id": self.depot_id,
            "name": self.name,
            "总罐容": round(total_cap, 1),
            "当前库存": round(total_cur, 1),
            "库存占比": f"{total_cur / total_cap * 100:.1f}%",
            "储罐数": len(self.tanks),
            "油品种类": len(products),
            "收油鹤管": self.equipment.N_arm_in,
            "发油鹤位": self.equipment.N_arm_out,
        }


# ──────────────────────────────────────────────
#  初始化入口
# ──────────────────────────────────────────────

def init_from_json(json_str: str) -> dict:
    """从 JSON 字符串初始化油库"""
    data = json.loads(json_str) if isinstance(json_str, str) else json_str

    tanks = []
    for t in data.get("tanks", []):
        tanks.append(Tank(
            tank_id=t["tank_id"],
            product=t["product"],
            V_max=t["V_max"],
            R_in_max=t.get("R_in_max", 200),
            R_out_max=t.get("R_out_max", 150),
            clean_level=t.get("clean_level", 1),
            status=t.get("status", "idle"),
            V_cur=t.get("V_cur", 0),
            T_oil=t.get("T_oil", 25),
            rho=t.get("rho", 745),
        ))

    equip = Equipment(
        N_arm_in=data.get("N_arm_in", 4),
        N_arm_out=data.get("N_arm_out", 6),
        R_arm_in=data.get("R_arm_in", 180),
        R_arm_out=data.get("R_arm_out", 120),
        T_quality_check=data.get("T_quality_check", 1.5),
        T_truck_load=data.get("T_truck_load", 0.75),
    )

    biz = BusinessParams(
        SS_days=data.get("SS_days", 7),
        L=data.get("L", 3),
        Z=data.get("Z", 1.65),
        d_avg=data.get("d_avg", {}),
        sigma_d=data.get("sigma_d", {}),
        C_fixed=data.get("C_fixed", 500),
        C_trans=data.get("C_trans", 0.5),
        C_short=data.get("C_short", 200),
    )

    depot = OilDepot(
        depot_id=data["depot_id"],
        name=data.get("name", ""),
        tanks=tanks,
        equipment=equip,
        biz_params=biz,
    )

    return {
        "status": "ok",
        "depot_id": depot.depot_id,
        "summary": depot.summary(),
        "tanks": depot.list_tanks(),
    }


if __name__ == "__main__":
    # 兼容 main.py 调用（argv[1] = mode, argv[2] = JSON）
    json_arg = sys.argv[2] if len(sys.argv) > 2 else (sys.argv[1] if len(sys.argv) > 1 else "")
    if json_arg:
        result = init_from_json(json_arg)
    else:
        # 默认示例
        demo_json = json.dumps({
            "depot_id": "DK001",
            "name": "华东中心油库",
            "N_arm_in": 4,
            "N_arm_out": 6,
            "d_avg": {"92#汽油": 200, "95#汽油": 120, "0#柴油": 180},
            "sigma_d": {"92#汽油": 30, "95#汽油": 20, "0#柴油": 25},
            "tanks": [
                {"tank_id": "T01", "product": "92#汽油", "V_max": 5000, "V_cur": 2500},
                {"tank_id": "T02", "product": "92#汽油", "V_max": 5000, "V_cur": 1000},
                {"tank_id": "T03", "product": "95#汽油", "V_max": 3000, "V_cur": 1500},
                {"tank_id": "T04", "product": "0#柴油",  "V_max": 5000, "V_cur": 3000},
                {"tank_id": "T05", "product": "0#柴油",  "V_max": 5000, "V_cur": 800},
            ],
        })
        result = init_from_json(demo_json)

    print(json.dumps(result, ensure_ascii=False, indent=2))
