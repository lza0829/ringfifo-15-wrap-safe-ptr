# -*- coding: utf-8 -*-
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .catalog import DRILLS, INSTANCES
from .workspace import GREEN, RED, RingWorkspace

ROOT = Path(
    os.environ.get("环队目录")
    or os.environ.get("RINGFIFO_ROOT")
    or str(Path(__file__).resolve().parents[2])
)
SIM_MS_LIMIT = float(os.environ.get("仿真耗时上限毫秒") or 15000)
SYNTH_MS_LIMIT = float(os.environ.get("综合耗时上限毫秒") or 20000)

app = FastAPI(title="环队")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

ws = RingWorkspace(ROOT)


class DrillBody(BaseModel):
    编号: str = Field(min_length=1)


class SimBody(BaseModel):
    模式: str = Field(default=GREEN, pattern="^(green|red)$")


class ExportBody(BaseModel):
    模式: str = Field(default=GREEN, pattern="^(green|red)$")


def _gates(extra: dict[str, Any] | None = None) -> dict[str, Any]:
    # 门闩只认绿态交付；红态炸数证据不得参与门闩判定
    sim = (extra or {}).get("仿真") or ws._last_sim
    synth = (extra or {}).get("综合") or ws._last_synth
    if sim is None:
        sim = {"通过": False, "失败条数": 1, "耗时毫秒": ws.stats.last_sim_ms}
    if synth is None:
        synth = {"通过": False, "锁存告警": 1, "耗时毫秒": ws.stats.last_synth_ms}
    fail_n = int((extra or {}).get("未过条数", sim.get("失败条数") or 0))
    faults = int((extra or {}).get("进程异常合计", ws.stats.process_faults))
    sim_ms = float(sim.get("耗时毫秒") or 0)
    synth_ms = float(synth.get("耗时毫秒") or 0)
    latch = int(synth.get("锁存告警") or 0)
    illegal = int(sim.get("非法水位条数") or 0)
    order_n = int(sim.get("乱序条数") or 0)
    return {
        "进程异常": {"通过": faults == 0, "实际": faults, "上限": 0, "说明": "仿真/综合不得异常退出"},
        "仿真对拍": {
            "通过": bool(sim.get("通过")) and fail_n == 0,
            "实际": fail_n,
            "上限": 0,
            "说明": "波形节拍与期望水位须一致（绿态口径）",
        },
        "回绕水位合法": {
            "通过": illegal == 0 and bool(sim.get("通过")),
            "实际": illegal,
            "上限": 0,
            "说明": "回绕后水位不得越界或下溢",
        },
        "回绕先进先出": {
            "通过": order_n == 0 and bool(sim.get("通过")),
            "实际": order_n,
            "上限": 0,
            "说明": "回绕后出队次序仍为先进先出",
        },
        "锁存告警": {
            "通过": latch == 0 and bool(synth.get("通过")),
            "实际": latch,
            "上限": 0,
            "说明": "综合不得推断锁存",
        },
        "仿真耗时": {
            "通过": sim_ms <= SIM_MS_LIMIT,
            "实际毫秒": round(sim_ms, 2),
            "上限毫秒": SIM_MS_LIMIT,
            "说明": "单次仿真耗时",
        },
        "综合耗时": {
            "通过": synth_ms <= SYNTH_MS_LIMIT,
            "实际毫秒": round(synth_ms, 2),
            "上限毫秒": SYNTH_MS_LIMIT,
            "说明": "单次综合耗时",
        },
    }


@app.get("/api/health")
def health():
    return {"状态": "正常", "服务": "环队"}


@app.get("/api/status")
def status():
    tools = ws.tool_status()
    return {
        "仿真次数": ws.stats.sim_count,
        "红态仿真次数": ws.stats.sim_bug_count,
        "综合次数": ws.stats.synth_count,
        "演阵次数": ws.stats.drill_count,
        "进程异常": ws.stats.process_faults,
        "实例数": len(INSTANCES),
        "仿真器就绪": tools["仿真器"],
        "综合器就绪": tools["综合器"],
        "说明": "环队观测台运行中。队册、水位、波迹与综合哨均可查看；红绿两态独立缓存。",
    }


@app.get("/api/catalog")
def catalog():
    return ws.catalog_view()


@app.get("/api/level")
def level():
    return ws.level_view()


@app.get("/api/wave")
def wave(模式: str = Query(default=GREEN, pattern="^(green|red)$")):
    return ws.wave_view(模式)


@app.post("/api/sim/run")
def sim_run(body: SimBody | None = None):
    mode = (body or SimBody()).模式
    sim = ws.run_sim(mode)
    gates = _gates({"仿真": ws._last_sim}) if mode == GREEN else _gates({})
    return {"仿真": sim, "门槛": gates}


@app.post("/api/synth/run")
def synth_run():
    synth = ws.run_synth()
    gates = _gates({"综合": synth})
    return {"综合": synth, "门槛": gates}


@app.get("/api/limits")
def limits():
    return {"门槛": _gates({}), "工具": ws.tool_status()}


@app.get("/api/drills")
def drills():
    return {"演阵": DRILLS}


@app.post("/api/drill/run")
def drill_run(body: DrillBody):
    try:
        row = ws.run_drill(body.编号)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    gates = _gates({"未过条数": 0 if row["核对通过"] else 1})
    return {"结果": row, "门槛": gates}


@app.post("/api/drill/run-all")
def drill_all():
    batch = ws.run_all_drills()
    # 整批前确保综合也跑过，各门可同轮看
    if ws._last_synth is None:
        ws.run_synth()
    gates = _gates(
        {
            "未过条数": batch["未过条数"],
            "进程异常合计": batch["进程异常合计"],
            "仿真": ws._last_sim,
            "综合": ws._last_synth,
        }
    )
    batch["门槛"] = gates
    batch["整批通过"] = all(g["通过"] for g in gates.values())
    return batch


@app.post("/api/export/summary")
def export_summary(body: ExportBody | None = None):
    mode = (body or ExportBody()).模式
    return ws.export_summary(mode)


@app.get("/api/export/list")
def export_list():
    return {"导出": ws.list_exports()}
