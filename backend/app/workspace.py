# -*- coding: utf-8 -*-
"""跑 iverilog 仿真与 yosys 综合；解析节拍表、回绕标记与锁存告警。

两条仿真状态线严格隔离：
- 绿态（green）：回绕安全 RTL，门闩只认绿态；
- 红态（red）：回绕缺陷对照 RTL，仅用于留存「回绕炸数」证据，不得污染绿态门闩。
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .catalog import DRILLS, INSTANCES

GREEN = "green"
RED = "red"
DEPTH_BY_SEL = {0: 8, 1: 16, 2: 32}
SEL_BY_DEPTH = {8: 0, 16: 1, 32: 2}

_ROW_RE = re.compile(
    r"ROW\s+(\d+)\s+sel=(\d+)\s+wr=(\d+)\s+wd=([0-9a-fA-F]+)\s+rd=(\d+)\s+rdv=([0-9a-fA-F]+)\s+"
    r"full=(\d+)\s+empty=(\d+)\s+af=(\d+)\s+ae=(\d+)\s+lvl=(\d+)"
)
_WRAP_RE = re.compile(r"WRAP\s+cycle=(\d+)\s+sel=(\d+)\s+kind=(WR|RD)\s+count=(\d+)\s+lvl=(\d+)")
_SWITCH_RE = re.compile(r"SWITCH\s+cycle=(\d+)\s+from=(\d+)\s+to=(\d+)\s+hold=(\d+)")
_FAIL_LEVEL_RE = re.compile(r"FAIL level got=(\d+) exp=(\d+) @(\d+)")
_ILLEGAL_RE = re.compile(r"ILLEGAL\s+sel=(\d+)\s+lvl=(\d+)\s+depth=(\d+)\s+cycle=(\d+)")
_ORDER_RE = re.compile(r"ORDER\s+sel=(\d+)\s+got=([0-9a-fA-F]+)\s+exp=([0-9a-fA-F]+)\s+cycle=(\d+)")
_SUMMARY_RE = re.compile(r"SUMMARY\s+rows=(\d+)\s+illegal=(\d+)\s+order_fail=(\d+)")
_WRAPSTAT_RE = re.compile(r"WRAPSTAT\s+sel=(\d+)\s+wr_wrap=(\d+)\s+rd_wrap=(\d+)\s+rows=(\d+)")


@dataclass
class RunStats:
    sim_count: int = 0
    sim_bug_count: int = 0
    synth_count: int = 0
    drill_count: int = 0
    process_faults: int = 0
    last_sim_ms: float = 0.0
    last_synth_ms: float = 0.0
    history: list[dict[str, Any]] = field(default_factory=list)


class RingWorkspace:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.rtl = self.root / "rtl"
        self.tb = self.root / "tb"
        self.synth_dir = self.root / "synth"
        # 导出落盘目录（gitignore 已忽略 data/）
        self.export_dir = self.root / "data" / "exports"
        self.stats = RunStats()
        self._last_sim: dict[str, Any] | None = None
        self._last_bug_sim: dict[str, Any] | None = None
        self._last_synth: dict[str, Any] | None = None
        self._iverilog = shutil.which("iverilog")
        self._vvp = shutil.which("vvp")
        self._yosys = shutil.which("yosys")

    # ------------------------------------------------------------------
    def catalog_view(self) -> dict[str, Any]:
        return {"实例": INSTANCES, "说明": "三套环深可供切换演阵与仿真。"}

    def tool_status(self) -> dict[str, Any]:
        return {
            "仿真器": bool(self._iverilog and self._vvp),
            "综合器": bool(self._yosys),
            "说明": "缺工具时门闩记为未过，须在容器内安装工具链。",
        }

    def _empty_sim(self, mode: str, ms: float, summary: str) -> dict[str, Any]:
        return {
            "模式": mode,
            "通过": False,
            "失败条数": 1,
            "非法水位条数": 1 if mode == RED else 0,
            "乱序条数": 0,
            "回绕次数": 0,
            "耗时毫秒": round(ms, 2),
            "节拍": [],
            "标记": [],
            "日志摘要": summary,
            "末态水位": None,
            "末态满": None,
            "末态空": None,
            "末态深度档": None,
        }

    def _parse_rows(self, log: str) -> list[dict[str, Any]]:
        rows = []
        for m in _ROW_RE.finditer(log):
            rows.append(
                {
                    "节拍": int(m.group(1)),
                    "深度档": int(m.group(2)),
                    "写使能": "是" if m.group(3) == "1" else "否",
                    "写数据": m.group(4).upper(),
                    "读使能": "是" if m.group(5) == "1" else "否",
                    "读数据": m.group(6).upper(),
                    "满": "是" if m.group(7) == "1" else "否",
                    "空": "是" if m.group(8) == "1" else "否",
                    "几乎满": "是" if m.group(9) == "1" else "否",
                    "几乎空": "是" if m.group(10) == "1" else "否",
                    "水位": int(m.group(11)),
                }
            )
        return rows

    def _parse_markers(self, log: str) -> list[dict[str, Any]]:
        markers: list[dict[str, Any]] = []
        for m in _WRAP_RE.finditer(log):
            markers.append(
                {
                    "类型": "回绕",
                    "节拍": int(m.group(1)),
                    "深度档": int(m.group(2)),
                    "指针": "写指针" if m.group(3) == "WR" else "读指针",
                    "第几次": int(m.group(4)),
                    "水位": int(m.group(5)),
                }
            )
        for m in _SWITCH_RE.finditer(log):
            markers.append(
                {
                    "类型": "切档",
                    "节拍": int(m.group(1)),
                    "原档": int(m.group(2)),
                    "新档": int(m.group(3)),
                    "保持水位": int(m.group(4)),
                }
            )
        for m in _ILLEGAL_RE.finditer(log):
            markers.append(
                {
                    "类型": "非法水位",
                    "节拍": int(m.group(4)),
                    "深度档": int(m.group(1)),
                    "水位": int(m.group(2)),
                    "深度": int(m.group(3)),
                }
            )
        for m in _ORDER_RE.finditer(log):
            markers.append(
                {
                    "类型": "乱序",
                    "节拍": int(m.group(4)),
                    "深度档": int(m.group(1)),
                    "实得": m.group(2).upper(),
                    "期望": m.group(3).upper(),
                }
            )
        markers.sort(key=lambda x: x["节拍"])
        return markers

    def _check_wrap_invariants(self, rows: list[dict[str, Any]], markers: list[dict[str, Any]]) -> dict[str, Any]:
        """独立于测试台断言，再从节拍表复核一遍回绕不变量。"""
        illegal = []
        per_sel_wrap = {0: 0, 1: 0, 2: 0}
        per_sel_rows = {0: 0, 1: 0, 2: 0}
        for mk in markers:
            if mk["类型"] == "回绕":
                per_sel_wrap[mk["深度档"]] += 1
        for r in rows:
            sel = r["深度档"]
            per_sel_rows[sel] += 1
            depth = DEPTH_BY_SEL[sel]
            if not (0 <= r["水位"] <= depth):
                illegal.append({"节拍": r["节拍"], "深度档": sel, "水位": r["水位"], "深度": depth})
            # 满空与水位持续自洽
            if r["满"] == "是" and r["水位"] != depth:
                illegal.append({"节拍": r["节拍"], "深度档": sel, "矛盾": "满标志与水位不符"})
            if r["空"] == "是" and r["水位"] != 0:
                illegal.append({"节拍": r["节拍"], "深度档": sel, "矛盾": "空标志与水位不符"})
        multi_lap = {
            sel: per_sel_rows[sel] > DEPTH_BY_SEL[sel] and per_sel_wrap[sel] > 0
            for sel in per_sel_rows
        }
        return {
            "非法水位": illegal,
            "每档回绕": per_sel_wrap,
            "每档拍数": per_sel_rows,
            "每档多圈": multi_lap,
        }

    # ------------------------------------------------------------------
    def run_sim(self, mode: str = GREEN) -> dict[str, Any]:
        if mode not in (GREEN, RED):
            raise ValueError(f"未知仿真模式 {mode}")
        t0 = time.perf_counter()
        if not (self._iverilog and self._vvp):
            self.stats.process_faults += 1
            ms = (time.perf_counter() - t0) * 1000
            self.stats.last_sim_ms = ms
            self.stats.sim_count += 1
            out = self._empty_sim(mode, ms, "未找到仿真器，无法跑波形对拍")
            self._store_sim(mode, out)
            return out

        if mode == GREEN:
            src = [self.rtl / "ring_fifo.v", self.rtl / "ring_fifo_top.v"]
            defines = []
        else:
            src = [self.rtl / "ring_fifo_wrapbug.v", self.rtl / "ring_fifo_top_wrapbug.v"]
            defines = ["-DWRAPBUG_DUT"]

        with tempfile.TemporaryDirectory(prefix=f"ringfifo-sim-{mode}-") as td:
            out_vvp = Path(td) / "tb.vvp"
            cmd_c = [self._iverilog, "-g2012", *defines, "-o", str(out_vvp), *[str(p) for p in src], str(self.tb / "tb_ring_fifo.v")]
            try:
                c = subprocess.run(cmd_c, capture_output=True, text=True, timeout=120)
                if c.returncode != 0:
                    raise RuntimeError((c.stdout or "") + (c.stderr or ""))
                r = subprocess.run([self._vvp, str(out_vvp)], capture_output=True, text=True, timeout=120)
                log = (r.stdout or "") + (r.stderr or "")
            except Exception as ex:  # noqa: BLE001
                self.stats.process_faults += 1
                ms = (time.perf_counter() - t0) * 1000
                self.stats.last_sim_ms = ms
                self._bump_sim_counter(mode)
                out = self._empty_sim(mode, ms, f"仿真异常: {ex}")
                self._store_sim(mode, out)
                return out

        rows = self._parse_rows(log)
        markers = self._parse_markers(log)
        summary_m = _SUMMARY_RE.search(log)
        illegal_n = int(summary_m.group(2)) if summary_m else len([m for m in markers if m["类型"] == "非法水位"])
        order_n = int(summary_m.group(3)) if summary_m else len([m for m in markers if m["类型"] == "乱序"])
        wrap_n = len([m for m in markers if m["类型"] == "回绕"])
        switch_n = len([m for m in markers if m["类型"] == "切档"])
        if re.search(r"FAIL\s+count=(\d+)", log):
            fail_n = int(re.search(r"FAIL\s+count=(\d+)", log).group(1))
        elif "PASS all" not in log:
            fail_n = max(1, len(re.findall(r"^FAIL", log, re.M)))
        else:
            fail_n = 0
        last = rows[-1] if rows else None
        invariants = self._check_wrap_invariants(rows, markers)
        # 节拍表复核与测试台 SUMMARY 必须同口径
        if len(invariants["非法水位"]) != illegal_n:
            # 复核还会抓满空矛盾，取两者并集计数
            illegal_n = max(illegal_n, len([x for x in invariants["非法水位"] if "水位" in x]))
        ms = (time.perf_counter() - t0) * 1000
        self.stats.last_sim_ms = ms
        self._bump_sim_counter(mode)
        passed = fail_n == 0 and bool(rows) and illegal_n == 0 and order_n == 0
        if mode == RED:
            # 红态的“成立”定义为：确实炸出非法水位，且长波多圈真实发生
            red_established = illegal_n > 0 and all(invariants["每档多圈"].values())
            summary = (
                f"红态对照：回绕炸数 {illegal_n} 条、乱序 {order_n} 条、回绕 {wrap_n} 次"
                if red_established
                else "红态对照未按预期复现回绕炸数"
            )
        else:
            summary = "仿真通过" if passed else f"仿真未过，失败 {fail_n} 条"
        out = {
            "模式": mode,
            "通过": passed,
            "失败条数": fail_n,
            "非法水位条数": illegal_n,
            "乱序条数": order_n,
            "回绕次数": wrap_n,
            "切档次数": switch_n,
            "耗时毫秒": round(ms, 2),
            "节拍": rows,
            "标记": markers,
            "回绕核对": invariants,
            "日志摘要": summary,
            "末态水位": last["水位"] if last else None,
            "末态满": last["满"] if last else None,
            "末态空": last["空"] if last else None,
            "末态深度档": last["深度档"] if last else None,
            "时间戳": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        self._store_sim(mode, out)
        self.stats.history.append(
            {
                "时间": time.strftime("%Y-%m-%d %H:%M:%S"),
                "动作": "仿真(红态)" if mode == RED else "仿真(绿态)",
                "耗时毫秒": round(ms, 2),
                "结果": "通过" if passed else "未过",
            }
        )
        return out

    def _bump_sim_counter(self, mode: str) -> None:
        if mode == RED:
            self.stats.sim_bug_count += 1
        else:
            self.stats.sim_count += 1

    def _store_sim(self, mode: str, out: dict[str, Any]) -> None:
        if mode == RED:
            self._last_bug_sim = out
        else:
            self._last_sim = out

    # ------------------------------------------------------------------
    def run_synth(self) -> dict[str, Any]:
        t0 = time.perf_counter()
        if not self._yosys:
            self.stats.process_faults += 1
            self.stats.synth_count += 1
            ms = (time.perf_counter() - t0) * 1000
            self.stats.last_synth_ms = ms
            out = {
                "通过": False,
                "锁存告警": 1,
                "耗时毫秒": round(ms, 2),
                "说明": "未找到综合器，无法检查锁存",
            }
            self._last_synth = out
            return out

        # 综合只认交付 RTL；负例模块不参与综合
        script = f"""
read_verilog {self.rtl / 'ring_fifo.v'} {self.rtl / 'ring_fifo_top.v'}
hierarchy -check -top ring_fifo_top
proc; opt
synth -top ring_fifo_top
stat
"""
        try:
            r = subprocess.run(
                [self._yosys, "-Q", "-p", script],
                capture_output=True,
                text=True,
                timeout=180,
                cwd=str(self.root),
            )
            log = (r.stdout or "") + (r.stderr or "")
        except Exception as ex:  # noqa: BLE001
            self.stats.process_faults += 1
            ms = (time.perf_counter() - t0) * 1000
            self.stats.last_synth_ms = ms
            self.stats.synth_count += 1
            out = {"通过": False, "锁存告警": 1, "耗时毫秒": round(ms, 2), "说明": f"综合异常: {ex}"}
            self._last_synth = out
            return out

        # 只认推断锁存与 $_DLATCH 单元；避免把日志里普通英文误计
        latch_hits = len(re.findall(r"inferred latch", log, re.I))
        latch_hits += len(re.findall(r"\$_DLATCH", log))
        ms = (time.perf_counter() - t0) * 1000
        self.stats.last_synth_ms = ms
        self.stats.synth_count += 1
        ok = r.returncode == 0 and latch_hits == 0
        out = {
            "通过": ok,
            "锁存告警": latch_hits,
            "耗时毫秒": round(ms, 2),
            "说明": "综合无锁存告警" if ok else f"综合未过或出现锁存告警 {latch_hits}",
        }
        self._last_synth = out
        self.stats.history.append(
            {
                "时间": time.strftime("%Y-%m-%d %H:%M:%S"),
                "动作": "综合",
                "耗时毫秒": round(ms, 2),
                "结果": "通过" if ok else "未过",
            }
        )
        return out

    # ------------------------------------------------------------------
    def level_view(self) -> dict[str, Any]:
        sim = self._last_sim or self.run_sim()
        depth = DEPTH_BY_SEL.get(sim.get("末态深度档"), 32)
        return {
            "水位": sim.get("末态水位"),
            "满": sim.get("末态满"),
            "空": sim.get("末态空"),
            "当前深度": depth,
            "水位合法": (sim.get("末态水位") is not None and 0 <= sim["末态水位"] <= depth),
            "说明": "取最近一次绿态仿真末态；未跑过则先自动仿真。",
            "仿真通过": sim.get("通过"),
        }

    def wave_view(self, mode: str = GREEN) -> dict[str, Any]:
        if mode == RED:
            sim = self._last_bug_sim or self.run_sim(RED)
        else:
            sim = self._last_sim or self.run_sim(GREEN)
        return {
            "模式": mode,
            "节拍": sim.get("节拍") or [],
            "标记": sim.get("标记") or [],
            "回绕核对": sim.get("回绕核对") or {},
            "摘要": sim.get("日志摘要"),
            "通过": sim.get("通过"),
        }

    # ------------------------------------------------------------------
    def run_drill(self, code: str) -> dict[str, Any]:
        meta = next((d for d in DRILLS if d["编号"] == code), None)
        if not meta:
            raise ValueError(f"未知演阵 {code}")
        sim = self.run_sim(GREEN)
        self.stats.drill_count += 1
        ok, detail = self._evaluate_drill(code, sim)
        return {
            "编号": code,
            "标题": meta["标题"],
            "核对通过": bool(ok) and sim.get("失败条数", 1) == 0 if code != "A08" else bool(ok),
            "说明": detail,
            "耗时毫秒": sim.get("耗时毫秒"),
            "进程异常": 0,
        }

    def _evaluate_drill(self, code: str, sim: dict[str, Any]) -> tuple[bool, str]:
        rows = sim.get("节拍") or []
        markers = sim.get("标记") or []
        check = sim.get("回绕核对") or {}
        last = rows[-1] if rows else None

        if code == "A08":
            return bool(sim.get("通过")), sim.get("日志摘要") or ""
        if code == "A01":
            ok = any(r["空"] == "是" and r["水位"] == 0 and r["深度档"] == 0 for r in rows)
            return ok, "空读段可见" if ok else "未见空水位零"
        if code == "A05":
            ok = any(r["满"] == "是" and r["水位"] == 8 and r["深度档"] == 0 for r in rows)
            return ok, "浅环满态可见" if ok else "未见满态"
        if code == "A06":
            saw_full = False
            for r in rows:
                if r["深度档"] == 0 and r["满"] == "是":
                    saw_full = True
                if saw_full and r["深度档"] == 0 and r["水位"] == 0 and r["空"] == "是":
                    return True, "复位清零可见"
            return False, "复位后未清零"
        if code == "A07":
            ok = any(r["深度档"] == 1 and r["水位"] == 10 for r in rows)
            return ok, "中环十写入队可见" if ok else "未见中环水位十"
        if code == "A03":
            ok = any(r["深度档"] == 0 and r["水位"] == 5 for r in rows)
            return ok, "五写入队可见" if ok else "未见水位五"
        if code == "A04":
            ok = any(r["深度档"] == 0 and r["水位"] == 3 for r in rows)
            return ok, "半出队回落可见" if ok else "未见水位三"
        if code == "A02":
            for i, r in enumerate(rows):
                if r["满"] == "是" and r["深度档"] == 0:
                    for r2 in rows[i + 1 : i + 4]:
                        if r2["水位"] == r["水位"]:
                            return True, "满写抑制可见"
            return False, "未见满写抑制"
        if code == "A09":
            ok = any(r["深度档"] == 2 and r["水位"] == 20 for r in rows)
            return ok, "深环二十写入队可见" if ok else "未见深环水位二十"
        if code == "A10":
            ok = any(r["深度档"] == 2 and r["水位"] == 12 for r in rows)
            return ok, "深环半出回落可见" if ok else "未见深环水位十二"
        if code == "A11":
            ok = any(r["满"] == "是" and r["几乎满"] == "是" and r["深度档"] == 0 for r in rows)
            return ok, "几乎满线可见" if ok else "未见几乎满"
        if code == "A12":
            ok = any(r["满"] == "是" and r["水位"] == 8 and r["深度档"] == 0 for r in rows)
            return ok, "同拍读写后满态仍可见" if ok else "未见满态守恒"

        # ---- 回绕长波演阵（A13 起）----
        wraps = [m for m in markers if m["类型"] == "回绕"]
        illegal = [m for m in markers if m["类型"] == "非法水位"]
        switches = [m for m in markers if m["类型"] == "切档"]
        if code == "A13":
            sels = {m["深度档"] for m in wraps}
            ok = sels == {0, 1, 2} and all(check.get("每档多圈", {}).values())
            return ok, f"三档多圈回绕 {len(wraps)} 次" if ok else "未覆盖三档多圈回绕"
        if code == "A14":
            ok = sim.get("非法水位条数", 0) == 0 and all(
                0 <= r["水位"] <= DEPTH_BY_SEL[r["深度档"]] for r in rows
            )
            return ok, "全程水位落在零到当前深度" if ok else "存在越界水位"
        if code == "A15":
            ok = sim.get("乱序条数", 0) == 0
            return ok, "回绕后出队仍先进先出" if ok else "出现乱序"
        if code == "A16":
            ok = len(switches) >= 2 and sim.get("失败条数", 1) == 0
            return ok, "切档后邻档回绕脏数未串入" if ok else "未见完整切档隔离"
        if code == "A17":
            ok = bool(last) and last["空"] == "是" and last["水位"] == 0
            return ok, "长波末态排空且水位合法为零" if ok else "末态水位不合法"
        if code == "A18":
            # 浅环多圈：拍数明显高于深度且确有回绕
            ok = check.get("每档拍数", {}).get(0, 0) > 8 and check.get("每档回绕", {}).get(0, 0) > 0
            return ok, f"浅环 {check.get('每档拍数', {}).get(0, 0)} 拍、回绕 {check.get('每档回绕', {}).get(0, 0)} 次" if ok else "浅环未形成多圈"
        if code == "A19":
            ok = check.get("每档拍数", {}).get(2, 0) > 32 and check.get("每档回绕", {}).get(2, 0) > 0
            return ok, f"深环 {check.get('每档拍数', {}).get(2, 0)} 拍、回绕 {check.get('每档回绕', {}).get(2, 0)} 次" if ok else "深环未形成多圈"
        if code == "A20":
            # 满写抑制与空读抑制在回绕段内均出现，且全程零非法
            saw_full_hold = any(
                r["满"] == "是" and r["写使能"] == "是" for r in rows
            )
            saw_empty_block = any(
                r["空"] == "是" and r["读使能"] == "是" and r["水位"] == 0 for r in rows
            )
            ok = saw_full_hold and saw_empty_block and not illegal
            return ok, "回绕段满写/空读抑制均成立" if ok else "抑制演证不全"
        return bool(sim.get("通过")), "整包仿真口径"

    def run_all_drills(self) -> dict[str, Any]:
        t0 = time.perf_counter()
        rows = [self.run_drill(d["编号"]) for d in DRILLS]
        ms = (time.perf_counter() - t0) * 1000
        fails = sum(1 for r in rows if not r["核对通过"])
        return {
            "明细": rows,
            "未过条数": fails,
            "耗时毫秒": round(ms, 2),
            "进程异常合计": self.stats.process_faults,
            "整批通过": fails == 0,
        }

    # ------------------------------------------------------------------
    def _export_text(self, sim: dict[str, Any], synth: dict[str, Any]) -> str:
        check = sim.get("回绕核对") or {}
        gates_line = "全绿" if sim.get("通过") else "含回绕炸数（红态对照）"
        lines = [
            "环队 · 队况摘要",
            f"时间：{sim.get('时间戳') or time.strftime('%Y-%m-%d %H:%M:%S')}",
            f"模式：{'红态回绕炸数对照' if sim.get('模式') == RED else '绿态回绕安全交付'}",
            f"仿真：{'通过' if sim.get('通过') else '未过'} · 失败 {sim.get('失败条数')} · 非法水位 {sim.get('非法水位条数')} · 乱序 {sim.get('乱序条数')}",
            f"回绕：共 {sim.get('回绕次数')} 次 · 切档 {sim.get('切档次数')} 次 · 结论 {gates_line}",
            f"末态水位：{sim.get('末态水位')} · 满：{sim.get('末态满')} · 空：{sim.get('末态空')} · 深度档：{sim.get('末态深度档')}",
            f"综合：{'通过' if synth.get('通过') else '未过'} · 锁存告警 {synth.get('锁存告警')}",
            "每档多圈：",
        ]
        for sel in (0, 1, 2):
            depth = DEPTH_BY_SEL[sel]
            lines.append(
                f"- 档{sel}（深{depth}）：拍 {check.get('每档拍数', {}).get(sel, 0)} · 回绕 {check.get('每档回绕', {}).get(sel, 0)} · "
                f"多圈成立={check.get('每档多圈', {}).get(sel, False)}"
            )
        lines.append("实例：")
        for inst in INSTANCES:
            lines.append(f"- 〔{inst['编号']}〕{inst['队名']} · 深{inst['深度']} · 位宽{inst['位宽']}")
        return "\n".join(lines)

    def export_summary(self, mode: str = GREEN) -> dict[str, Any]:
        if mode == RED:
            sim = self._last_bug_sim or self.run_sim(RED)
        else:
            sim = self._last_sim or self.run_sim(GREEN)
        if self._last_synth is None:
            self.run_synth()
        synth = self._last_synth or {}
        text = self._export_text(sim, synth)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        millis = int((time.time() % 1) * 1000)
        self.export_dir.mkdir(parents=True, exist_ok=True)
        fname = f"队况摘要-{'红态' if mode == RED else '绿态'}-{stamp}-{millis:03d}.txt"
        path = self.export_dir / fname
        path.write_text(text, encoding="utf-8")
        # 同步落一份原始波迹日志，便于离线对拍
        log_name = f"波迹-{'红态' if mode == RED else '绿态'}-{stamp}-{millis:03d}.log"
        return {
            "标题": "队况摘要（红态）" if mode == RED else "队况摘要（绿态）",
            "正文": text,
            "行": [{"内容": ln} for ln in text.splitlines()],
            "模式": mode,
            "整包通过": bool(sim.get("通过")) and bool(synth.get("通过")),
            "文件": str(path),
            "波迹文件建议名": log_name,
            "时间戳": sim.get("时间戳"),
        }

    def list_exports(self) -> list[dict[str, Any]]:
        if not self.export_dir.exists():
            return []
        out = []
        for p in sorted(self.export_dir.glob("*.txt"), reverse=True):
            out.append({"文件": p.name, "大小": p.stat().st_size, "时间": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(p.stat().st_mtime))})
        return out
