# 油库智能体数字孪生体 (Oil Depot Agent Twin)

为油库构建岗位级智能体数字孪生体，完整覆盖 **收油验收、仓储管理、发运调度** 三大岗位的业务决策，支持与炼厂（上游）和加油站（下游）的协同磋商机制。

基于智能体数字孪生体理论，将油库的每个业务岗位映射为可独立决策的智能体，通过局部优化→协同博弈→人机融合→动态校正的递进式闭环结构，实现油品物流调度从"单点最优"向"系统最优"的升级。

## 整体架构

```
┌─────────────────────────────────────────┐
│          油库数字孪生体                    │
│  ┌─────────┐ ┌─────────┐ ┌─────────┐  │
│  │收油验收  │ │仓储管理  │ │发运调度  │  │
│  │岗位孪生体│←→│岗位孪生体│←→│岗位孪生体│  │
│  └────┬────┘ └────┬────┘ └────┬────┘  │
│       │    协同接口层          │        │
│  ←───炼厂───   ←──加油站──   ←──车辆──  │
└─────────────────────────────────────────┘
```

## 功能模块

| 命令 | 功能 | 子模式 |
|------|------|--------|
| `init` | 油库初始化（配置储罐/设备/业务参数） | - |
| `receive` | 收油验收（罐容确认→窗口承诺→质检→异常处理） | `receive`, `quality_issue` |
| `store` | 仓储管理 | `check_inventory`, `replenish_judge`, `allocate`, `transfer`, `quality_check` |
| `dispatch` | 发运调度 | `plan`, `prioritize`, `match`, `route`, `loading` |
| `negotiate` | 协同磋商 | `refinery`, `station`, `truck`, `multi_round` |

## 核心公式

| 公式 | 说明 |
|------|------|
| `V_end = V_start + ∑V_in - ∑V_out` | 库存平衡方程（最基础约束） |
| `SS = Z × σ_d × √L` | 安全库存 |
| `ROP = d_avg × L + SS` | 补货点 |
| `EOQ = √(2DS/H)` | 经济订购批量 |
| `成本 = C_fixed + C_trans × 距离 × 吨数` | 运输成本 |
| `T_receive = V/R + T_prepare + T_qc` | 收油时长 |

## 快速开始

```bash
# 1. 初始化油库
python main.py init '{"depot_id":"DK001","name":"华东中心油库","tanks":[{"tank_id":"T01","product":"92#汽油","V_max":5000,"V_cur":2500},{"tank_id":"T02","product":"92#汽油","V_max":5000,"V_cur":1000}]}'

# 2. 库存检查
python main.py store '{"mode":"check_inventory"}'

# 3. 补货判断
python main.py store '{"mode":"replenish_judge"}'

# 4. 收油
python main.py receive '{"batch_id":"B001","product":"92#汽油","volume":3000,"arrival":"2026-06-28T14:00"}'

# 5. 发运调度
python main.py dispatch '{"orders":[{"station_id":"S001","product":"0#柴油","volume":12,"urgency":"emergency"}],"trucks":[{"truck_id":"TR01","capacity":20,"status":"idle"}],"distance_matrix":{"depot-S001":45}}'

# 6. 协同磋商
python main.py negotiate '{"mode":"multi_round","conflicts":[{"type":"资源冲突","severity":"high","desc":"..."}]}'
```

**注意**：`store`/`dispatch`/`negotiate` 的子模式通过参数中的 `"mode"` 字段指定。

## 文件结构

```
oil-depot-twin/
├── README.md
└── scripts/
    ├── main.py           # 统一入口
    ├── init_depot.py     # 油库初始化
    ├── receive_oil.py    # 收油验收
    ├── storage_mgmt.py   # 仓储管理
    ├── dispatch.py       # 发运调度
    └── negotiate.py      # 协同磋商
```

## 环境要求

- Python 3.8+

## 原理参考

详细理论背景见 [智能体数字孪生体报告](https://github.com/Cyy-gitgit/oil-depot-twin)。该 Skill 基于以下核心理论构建：

- **数字孪生体**：将物理油库的每个岗位映射为具备独立认知与决策能力的虚拟智能体
- **多智能体协同**：通过信息共享、任务协商和方案磋商实现全局优化的多智能体系统
- **LoRA 微调**：为大模型注入油品物流领域知识，使每个岗位孪生体具备专业业务能力
