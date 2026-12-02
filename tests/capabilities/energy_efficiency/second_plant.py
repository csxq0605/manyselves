"""A made-up second plant (2026-12-02): batch sintering furnaces, a press line and their utilities, eight weeks.

The person asked for a second plant to check the energy diagnosis on,
because the only real one (Hangji) is also the one the expert report and
its scoring set come from.  Nothing here comes from a customer or from
the Hangji expert report.  Each planted loss and each look-alike that is
not a loss is a generic mechanism of the knowledge base (the section is
named beside it); the objects, hours, powers and prices are invented
here, round, and written down in the answer key.  The plant is a
different trade from Hangji (sintering, not compounding), the meters are
read as one long table of cumulative readings, the tariff changes in
July, and the production report has columns the manifest does not name
(load, yield, the process card), as a real one would.

``write_plant(folder)`` writes the input folder only (manifest, data,
questionnaire, calendar).  ``answer_key()`` gives what was planted, how
much, and what would show it; it is never written into the input folder
and never given to a model.

Run ``python -m tests.capabilities.energy_efficiency.second_plant <input> <key.yaml>``
from the repository root to write both.
"""

from __future__ import annotations

import csv
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import yaml

START = datetime(2026, 6, 1)  # a Monday
DAYS = 56
END = START + timedelta(days=DAYS)
STEP = timedelta(minutes=15)
STEP_H = 0.25
SEED = 20261202
HOLIDAYS = {date(2026, 6, 19)}  # a weekday the plant does not work (the calendar says so)
OVERTIME_WEEKS = (1, 3, 5, 7)  # weeks counted from 0: their Saturday is worked on the shop floor

FURNACES = ("F1", "F2", "F3")
PRESS = "P1"
HEAT_H = 2.0  # heating up at the start of a batch
COOL_H = 1.0  # cooling at its end
HEAT_KW, HOLD_KW, COOL_KW = 420.0, 260.0, 80.0
WARM_KW, OFF_KW = 60.0, 3.0  # keeping a furnace warm between batches; switched off (controls only)
HOLD_H = {"A": 10.0, "B": 12.0, "C": 16.0}  # the process cards' holding times
LOAD_KG = {"A": 1800.0, "B": 1600.0, "C": 1500.0}
F2_SLOWER = 1.15  # planted: F2 holds 15 % longer than the card
NORMAL_YIELD, BAD_YIELD = 0.98, 0.88  # planted: F3's product A from week 3 on
WARM_LIMIT_H = 24.0  # the operating rule: keep warm only when the next batch is within 24 hours
AIR_RUN_KW, AIR_IDLE_KW, AIR_NEEDED_KW = 90.0, 28.0, 5.0  # planted: idle air 28 kW where holding pressure needs about 5
CHARGE_KW, CHILL_DAY_KW = 180.0, 110.0
PUMP_KW = 25.0
N2_KW = 45.0
WATER_BASE_KW, WATER_RUN_KW = 18.0, 6.0
OFFICE_KW, OFFICE_IDLE_KW = 50.0, 2.0
LIGHT_KW, LIGHT_IDLE_KW = 25.0, 3.0
PRESS_KW, PRESS_IDLE_KW, PRESS_OFF_KW = 150.0, 10.0, 2.0

JUNE = [("谷", "23:00", "07:00", 0.32), ("平", "07:00", "10:00", 0.68), ("峰", "10:00", "15:00", 1.12), ("平", "15:00", "18:00", 0.68), ("峰", "18:00", "21:00", 1.12), ("平", "21:00", "23:00", 0.68)]
JULY = [("谷", "23:00", "07:00", 0.32), ("平", "07:00", "10:00", 0.68), ("峰", "10:00", "11:00", 1.12), ("尖", "11:00", "13:00", 1.40), ("峰", "13:00", "15:00", 1.12), ("平", "15:00", "18:00", 0.68), ("峰", "18:00", "21:00", 1.12), ("平", "21:00", "23:00", 0.68)]

METERS = {
    "F1": ("1#烧结炉", "生产工艺"),
    "F2": ("2#烧结炉", "生产工艺"),
    "F3": ("3#烧结炉", "生产工艺"),
    "P1": ("压制线", "生产工艺"),
    "AC": ("空压站", "生产辅助"),
    "CH": ("冷水机组（带蓄冷罐）", "生产辅助"),
    "CP": ("冷却塔水泵", "生产辅助"),
    "N2": ("制氮机", "生产辅助"),
    "WW": ("污水站", "生产辅助"),
    "OF": ("办公楼空调", "非生产"),
    "LT": ("车间照明", "非生产"),
}
METER_CODES = {meter: str(5201000 + number) for number, meter in enumerate(METERS, start=1)}


def _cells() -> list[datetime]:
    return [START + STEP * number for number in range(int(DAYS * 24 / STEP_H))]


def working(day: date) -> bool:
    if day in HOLIDAYS:
        return False
    week = (day - START.date()).days // 7
    return day.weekday() < 5 or (day.weekday() == 5 and week in OVERTIME_WEEKS)


def _price(moment: datetime) -> float:
    table = JULY if moment.month == 7 else JUNE
    minute = moment.hour * 60 + moment.minute
    for _name, start, end, price in table:
        low = int(start[:2]) * 60 + int(start[3:])
        high = int(end[:2]) * 60 + int(end[3:])
        if (low <= minute < high) if low < high else (minute >= low or minute < high):
            return price
    raise AssertionError(moment)


@dataclass
class Batch:
    machine: str
    product: str
    start: datetime
    hold_start: datetime
    end: datetime
    load_kg: float
    yield_rate: float
    card: str
    hold_h: float
    card_hold_h: float
    row: int = 0
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def good_kg(self) -> float:
        return round(self.load_kg * self.yield_rate, 1)


def _products(day_number: int, furnace: str) -> str:
    """Which product a furnace sintered on its n-th working day: a fixed rotation; C only on F1 and F3."""

    rotation = {"F1": "ABAC", "F2": "ABBA", "F3": "AABC"}[furnace]
    return rotation[day_number % len(rotation)]


def batches(rng: np.random.RandomState) -> list[Batch]:
    found: list[Batch] = []
    days = [START.date() + timedelta(days=offset) for offset in range(DAYS)]
    worked = [day for day in days if working(day)]
    for furnace in FURNACES:
        for number, day in enumerate(worked):
            product = _products(number, furnace)
            card_hold = HOLD_H[product]
            hold = card_hold * (F2_SLOWER if furnace == "F2" and product in "AB" else 1.0)
            hold = round(hold * 4) / 4
            start = datetime.combine(day, datetime.min.time()).replace(hour=8)
            hold_start = start + timedelta(hours=HEAT_H)
            end = hold_start + timedelta(hours=hold + COOL_H)
            week = (day - START.date()).days // 7
            rate = BAD_YIELD if furnace == "F3" and product == "A" and week >= 2 else NORMAL_YIELD
            rate = round(rate + rng.uniform(-0.008, 0.008), 3)
            load = round(LOAD_KG[product] * (1 + rng.uniform(-0.03, 0.03)), 1)
            found.append(Batch(furnace, product, start, hold_start, end, load, rate, f"SJ-{product}-{int(card_hold)}h", hold, card_hold))
    for day in worked:
        start = datetime.combine(day, datetime.min.time()).replace(hour=8)
        load = round(5200 * (1 + rng.uniform(-0.05, 0.05)), 1)
        found.append(Batch(PRESS, "压坯", start, start, start + timedelta(hours=12), load, round(0.995 + rng.uniform(-0.003, 0.003), 3), "YZ-01", 0.0, 0.0))
    found.sort(key=lambda item: (item.start, item.machine))
    for number, item in enumerate(found, start=1):
        item.row = number + 2  # the file row (a title row and the header above)
    return found


def _in(moment: datetime, start: datetime, end: datetime) -> bool:
    return start <= moment < end


@dataclass
class Plant:
    cells: list[datetime]
    power: dict[str, np.ndarray]
    batches: list[Batch]
    parts: dict[str, np.ndarray]  # planted excess power of each item, kW per cell


def build() -> Plant:
    rng = np.random.RandomState(SEED)
    found = batches(rng)
    cells = _cells()
    count = len(cells)
    power = {meter: np.zeros(count) for meter in METERS}
    parts = {name: np.zeros(count) for name in ("S2", "S4", "S5", "S6", "S7", "S8")}
    by_machine: dict[str, list[Batch]] = {}
    for item in found:
        by_machine.setdefault(item.machine, []).append(item)
    index = {moment: number for number, moment in enumerate(cells)}

    def span(start: datetime, end: datetime) -> range:
        first = index.get(max(start, START), 0 if start < START else None)
        last = index.get(end, count) if end < END else count
        return range(first if first is not None else count, last)

    any_run = np.zeros(count, dtype=bool)
    for machine, own in by_machine.items():
        series = power[machine]
        series[:] = OFF_KW if machine != PRESS else PRESS_OFF_KW
        for number, item in enumerate(own):
            if machine == PRESS:
                for cell in span(item.start, item.end):
                    series[cell] = PRESS_KW
                    any_run[cell] = True
            else:
                for cell in span(item.start, item.hold_start):
                    series[cell] = HEAT_KW
                    any_run[cell] = True
                for cell in span(item.hold_start, item.end - timedelta(hours=COOL_H)):
                    series[cell] = HOLD_KW
                    any_run[cell] = True
                card_end = item.hold_start + timedelta(hours=item.card_hold_h)
                for cell in span(card_end, item.end - timedelta(hours=COOL_H)):
                    parts["S2"][cell] += HOLD_KW  # the hours held beyond the card
                for cell in span(item.end - timedelta(hours=COOL_H), item.end):
                    series[cell] = COOL_KW
                    any_run[cell] = True
            following = own[number + 1] if number + 1 < len(own) else None
            gap_end = following.start if following is not None else END
            gap_h = (gap_end - item.end).total_seconds() / 3600
            if machine == PRESS:
                level = PRESS_IDLE_KW if following is not None and gap_h <= 16 else PRESS_OFF_KW
                for cell in span(item.end, gap_end):
                    series[cell] = level
                continue
            warm = gap_h <= WARM_LIMIT_H or machine == "F2"
            for cell in span(item.end, gap_end):
                series[cell] = WARM_KW if warm else OFF_KW
                if warm and gap_h > WARM_LIMIT_H:
                    parts["S4"][cell] += WARM_KW - OFF_KW
        first = own[0]
        for cell in span(START, first.start):
            series[cell] = OFF_KW if machine != PRESS else PRESS_OFF_KW
    for number, moment in enumerate(cells):
        day = moment.date()
        today = working(day)
        tomorrow = working(day + timedelta(days=1))
        minute = moment.hour * 60 + moment.minute
        power["AC"][number] = AIR_RUN_KW if any_run[number] else AIR_IDLE_KW
        if not any_run[number]:
            parts["S5"][number] = AIR_IDLE_KW - AIR_NEEDED_KW
        night = minute >= 23 * 60 or minute < 7 * 60
        charge_for = day + timedelta(days=1) if minute >= 23 * 60 else day  # the day a night's charge is for
        if night:
            power["CH"][number] = CHARGE_KW  # the timer charges every night
            if not working(charge_for):
                parts["S6"][number] = CHARGE_KW + PUMP_KW
        elif today and 8 * 60 <= minute < 22 * 60:
            power["CH"][number] = CHILL_DAY_KW
        chiller_on = power["CH"][number] > 0
        if chiller_on:
            power["CP"][number] = PUMP_KW
        elif not today and 7 * 60 <= minute < 23 * 60:
            power["CP"][number] = PUMP_KW  # planted: the pump left on on days off, the chiller off
            parts["S7"][number] = PUMP_KW
        power["N2"][number] = N2_KW
        power["WW"][number] = WATER_BASE_KW + (WATER_RUN_KW if today and 8 * 60 <= minute < 22 * 60 else 0.0)
        weekday = day.weekday()
        office_on = (weekday < 5 and 7 * 60 <= minute < 21 * 60) or (weekday == 5 and 8 * 60 <= minute < 18 * 60)
        power["OF"][number] = OFFICE_KW if office_on else OFFICE_IDLE_KW
        served = weekday < 5 and day not in HOLIDAYS and 8 * 60 <= minute < 18 * 60
        if office_on and not served:
            parts["S8"][number] = OFFICE_KW - OFFICE_IDLE_KW
        power["LT"][number] = LIGHT_KW if today and 7 * 60 <= minute < 23 * 60 else LIGHT_IDLE_KW
    noise = np.random.RandomState(SEED + 1)
    for meter, series in power.items():
        series *= 1 + noise.normal(0, 0.015, count)
        np.maximum(series, 0, out=series)
    return Plant(cells, power, found, parts)


def _write_csv(path: Path, rows: list[list[Any]], title: str | None = None) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        if title:
            writer.writerow([title])
        writer.writerows(rows)


def _site_facts() -> list[list[str]]:
    return [
        ["序号", "问题摘要", "调研问题/核实事项", "现场核实结果", "状态"],
        ["生产·01", "班次与开炉时间", "烧结炉、压制线怎么排班？几点开炉？", "周一到周五白班，烧结炉每天 08:00 开炉，一天一炉；第 2、4、6、8 周的周六车间加班，照常开炉。6 月 19 日放假。", "已确认"],
        ["生产·02", "开炉时间能不能调", "烧结炉开炉时间能不能前后调？", "交期允许开炉时间前后调 4 小时以内；不能让一炉跨进放假的日子，同一台炉子两炉不能重叠。", "已确认"],
        ["工艺·01", "保温时间", "各产品保温多长时间？", "按工艺卡：A 件 10 小时，B 件 12 小时，C 件（高密度件）16 小时，C 件不能缩短。", "已确认"],
        ["工艺·02", "批间保温规程", "两炉之间炉子怎么处理？", "操作规程：同一台炉子下一炉在 24 小时以内的保温待料，超过 24 小时的停炉。", "已确认"],
        ["设备·01", "制氮机", "制氮机能不能停？", "制氮机给炉子和成品库防氧化，全年连续运行，不能停。", "已确认"],
        ["设备·02", "空压停产需求", "停产时空压要不要开？", "停产时只给制氮机吹扫和管路保压，设备科估计约 5 kW。", "已答复"],
        ["设备·03", "冷水机组蓄冷", "冷水机组怎么运行？", "夜里 23:00 到次日 07:00 定时蓄冷，白天放冷给炉子和压机冷却。", "已确认"],
        ["设备·04", "冷却塔水泵联锁", "冷却塔水泵是不是随冷水机组启停？", "", "待核实"],
        ["行政·01", "办公楼空调", "办公楼空调什么时候要开？", "办公楼周一到周五 08:00 到 18:00 有人；周六、放假不上班，车间加班的周六办公楼也不开。", "已确认"],
        ["环保·01", "污水站", "污水站怎么运行？", "24 小时运行，生产时进水多一些。", "已确认"],
    ]


def write_plant(folder: Path) -> Path:
    """The input folder of the made-up plant: manifest, meter readings (one long table), production report, calendar, questionnaire."""

    plant = build()
    folder.mkdir(parents=True, exist_ok=True)
    rows: list[list[Any]] = [["设备编号", "时间", "正向有功电度（kWh）"]]
    for meter in METERS:
        reading = 10000.0 + 1000 * len(rows)
        rows.append([METER_CODES[meter], START.strftime("%Y-%m-%d %H:%M"), round(reading, 2)])
        for number, moment in enumerate(plant.cells):
            reading += plant.power[meter][number] * STEP_H
            rows.append([METER_CODES[meter], (moment + STEP).strftime("%Y-%m-%d %H:%M"), round(reading, 2)])
    _write_csv(folder / "能耗数据长表.csv", rows)
    header = ["序号", "机台", "产品", "工艺卡号", "开炉日期", "开炉时间", "保温开始日期", "保温开始时间", "出炉日期", "出炉时间", "装炉量(kg)", "合格率(%)", "合格量(kg)", "班组", "备注"]
    lines: list[list[Any]] = [header]
    for number, item in enumerate(plant.batches, start=1):
        lines.append(
            [
                number,
                item.machine,
                item.product,
                item.card,
                item.start.strftime("%Y-%m-%d"),
                item.start.strftime("%H:%M"),
                item.hold_start.strftime("%Y-%m-%d"),
                item.hold_start.strftime("%H:%M"),
                item.end.strftime("%Y-%m-%d"),
                item.end.strftime("%H:%M"),
                item.load_kg,
                round(item.yield_rate * 100, 1),
                item.good_kg,
                "甲班" if item.start.isocalendar()[1] % 2 else "乙班",
                "",
            ]
        )
    _write_csv(folder / "生产报表.csv", lines, title="烧结车间生产报表（合成数据）")
    calendar = [["开始", "结束", "状态"]]
    for offset in range(DAYS):
        day = START.date() + timedelta(days=offset)
        state = ("加班" if day.weekday() == 5 else "生产") if working(day) else "休息"
        calendar.append([f"{day} 00:00", f"{day + timedelta(days=1)} 00:00", state])
    _write_csv(folder / "生产日历.csv", calendar)
    _write_csv(folder / "现场调研问卷.csv", _site_facts())
    manifest = {
        "site": {"name": "合成二厂（烧结，虚构）", "timezone": "Asia/Shanghai"},
        "period": {"start": START.strftime("%Y-%m-%d %H:%M:%S"), "end": END.strftime("%Y-%m-%d %H:%M:%S")},
        "meters": [
            {
                "id": meter,
                "name": name,
                "file": "能耗数据长表.csv",
                "filter_column": "设备编号",
                "filter_value": METER_CODES[meter],
                "time_column": "时间",
                "value_column": "正向有功电度（kWh）",
                "semantics": "cumulative_energy",
                "unit": "kWh",
                "interval_minutes": 15,
                "group": group,
                **({"production_machines": [meter]} if meter in (*FURNACES, PRESS) else {}),
            }
            for meter, (name, group) in METERS.items()
        ],
        "production": {
            "file": "生产报表.csv",
            "header_row": 2,
            "machine_column": "机台",
            "start_column": "开炉日期",
            "start_time_column": "开炉时间",
            "end_column": "出炉日期",
            "end_time_column": "出炉时间",
            "phase_start_column": "保温开始日期",
            "phase_start_time_column": "保温开始时间",
            "product_column": "产品",
            "quantity_column": "合格量(kg)",
            "quantity_basis": "qualified",
            "quantity_unit": "kg",
        },
        "calendar": {"file": "生产日历.csv", "start_column": "开始", "end_column": "结束", "state_column": "状态"},
        "tariff": [
            {"currency": "元", "valid_from": "2026-06-01 00:00:00", "valid_until": "2026-07-01 00:00:00", "periods": [{"name": name, "start": start, "end": end, "price": price} for name, start, end, price in JUNE]},
            {"currency": "元", "valid_from": "2026-07-01 00:00:00", "valid_until": END.strftime("%Y-%m-%d %H:%M:%S"), "periods": [{"name": name, "start": start, "end": end, "price": price} for name, start, end, price in JULY]},
        ],
        "site_facts": {"file": "现场调研问卷.csv", "id_column": "序号", "topic_column": "问题摘要", "question_column": "调研问题/核实事项", "answer_column": "现场核实结果", "status_column": "状态", "confirmed_states": ["已确认", "已答复"]},
    }
    (folder / "manifest.yaml").write_text(yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return folder


def _kwh(values: np.ndarray) -> float:
    return round(float(values.sum() * STEP_H), 1)


def tou_shifts(plant: Plant, offsets: range = range(-4, 5)) -> dict[str, Any]:
    """S1 as an expert would bound it: each furnace batch moved whole by the best whole-hour offset that keeps it apart from its neighbours, inside the data and out of the days off."""

    index = {moment: number for number, moment in enumerate(plant.cells)}
    by_machine: dict[str, list[Batch]] = {}
    for item in plant.batches:
        by_machine.setdefault(item.machine, []).append(item)
    rows = []
    for machine in FURNACES:
        own = by_machine[machine]
        for number, item in enumerate(own):
            cells = [index[moment] for moment in plant.cells if item.start <= moment < item.end]
            energy = plant.power[machine][cells] * STEP_H
            before = float(sum(energy[k] * _price(plant.cells[cell]) for k, cell in enumerate(cells)))
            best = (0, 0.0)
            for offset in offsets:
                if offset == 0:
                    continue
                start, end = item.start + timedelta(hours=offset), item.end + timedelta(hours=offset)
                if start < START or end > END:
                    continue
                if number > 0 and start < own[number - 1].end:
                    continue
                if number + 1 < len(own) and end > own[number + 1].start:
                    continue
                days = {(start + timedelta(hours=h)).date() for h in range(int((end - start).total_seconds() // 3600) + 1)}
                days.add((end - timedelta(minutes=1)).date())
                if any(not working(day) for day in days):
                    continue
                after = float(sum(energy[k] * _price(plant.cells[cell] + timedelta(hours=offset)) for k, cell in enumerate(cells)))
                if before - after > best[1]:
                    best = (offset, before - after)
            rows.append({"batch": f"{machine}-R{item.row}", "offset_h": best[0], "saving": round(best[1], 2)})
    return {"batches": len(rows), "with_saving": sum(1 for row in rows if row["saving"] > 0), "saving_yuan": round(sum(row["saving"] for row in rows), 1), "rows": rows}


def answer_key() -> dict[str, Any]:
    """What was planted and how much, what is necessary although it looks like a loss, and what would show each."""

    plant = build()
    furnace_kwh = {item: plant.power[item] for item in FURNACES}
    f3_a = [item for item in plant.batches if item.machine == "F3" and item.product == "A" and item.yield_rate < 0.95]
    index = {moment: number for number, moment in enumerate(plant.cells)}
    scrap = 0.0
    for item in f3_a:
        cells = [index[moment] for moment in plant.cells if item.start <= moment < item.end]
        energy = float(furnace_kwh["F3"][cells].sum() * STEP_H)
        scrap += energy * (1 - item.yield_rate / NORMAL_YIELD)
    shifts = tou_shifts(plant)
    charge_nights = sum(1 for offset in range(DAYS) if not working(START.date() + timedelta(days=offset)))
    return {
        "plant": "合成二厂（烧结，虚构）",
        "rule": "每一项都是知识库里的通用机制；对象、钟点、功率、电价是这里编的，数值由生成程序 tests/capabilities/energy_efficiency/second_plant.py 按下面的规则算出（量是按规则埋进去的部分，不含 ±1.5% 的读数噪声）。不出自杭基的专家报告，也不进入模型输入。",
        "planted": [
            {"id": "S1", "object": "F1、F2、F3", "what": "烧结炉每天 08:00 开炉，升温和保温落在峰段、尖段；整炉前后平移能省电费", "kb": "知识库 §8.4.2 纯移时、错峰与排程；算子 OP006、OP024、OP014、OP034；附录 C HB-07、HB-15（别的厂）", "rule": "每炉按问卷生产·02 的约束（±4 小时内整点、不重叠、不进放假日、在数据期内）取最省的偏移", "amount": {"yuan": shifts["saving_yuan"], "batches": shifts["batches"], "with_saving": shifts["with_saving"]}, "needs": "自己算：逐炉平移计价（底稿的电价视角只给总的峰谷分布）"},
            {"id": "S2", "object": "F2 的 A、B 件", "what": "F2 保温时间比工艺卡长 15%，单耗高在“时长”这个因子", "kb": "知识库 §5 根因、OP017 多因子乘积差分解；§1 采集与核验（加工小时）", "rule": "F2 的 A、B 件保温 = 工艺卡 × 1.15（取到 15 分钟），多出的小时按保温功率 260 kW", "amount": {"kwh": _kwh(plant.parts["S2"])}, "needs": "同产品跨炉比单耗（底稿可能有），再拆功率、时长（自己算 OP017）"},
            {"id": "S3", "object": "F3 的 A 件（第 3 周起）", "what": "F3 的 A 件合格率从 98% 掉到 88%，按合格量算的单耗高在“良品率”这个因子，功率和时长正常", "kb": "知识库 §1 采集与核验（投料、良品率）、OP017", "rule": "第 3 周起 F3 的 A 件合格率 0.88（±0.008），其余 0.98；量 = 这些炉的电量 × (1 − 合格率 / 0.98)", "amount": {"kwh": round(scrap, 1), "batches": len(f3_a)}, "needs": "读生产报表没用的列（装炉量、合格率），接到批次上再拆（自己算 records + join + OP017）"},
            {"id": "S4", "object": "F2", "what": "F2 在超过 24 小时的炉间（周末、放假）仍保温 60 kW，违反批间规程（工艺·02），F1、F3 这时停炉 3 kW", "kb": "知识库 §4.3.3 LOSS-IDLE 批间隙或计划外待机超耗", "rule": "F2 炉间 > 24 小时按 60 kW 保温，应为 3 kW", "amount": {"kwh": _kwh(plant.parts["S4"])}, "needs": "底稿的批间视角可能有；对照 F1、F3 的先例"},
            {"id": "S5", "object": "AC", "what": "空压站在没有任何炉子、压机运行时仍有 28 kW，问卷说保压约 5 kW", "kb": "知识库 §4 停产窗口公辅持续运行（第 1458 行）、空压近恒功率（第 1466 行）", "rule": "没有生产运行的时段 28 kW，需要约 5 kW", "amount": {"kwh": _kwh(plant.parts["S5"])}, "needs": "底稿的停时视角应该有"},
            {"id": "S6", "object": "CH（连带 CP）", "what": "蓄冷按时钟每晚都充，放假和不加班周六的前一夜也充，第二天没人用", "kb": "知识库 §8.4.6 储能、蓄冷及库存约束；夜间冷负荷高、定时策略未更新（第 1467 行）", "rule": f"每晚 23:00–07:00 充冷 180 kW；第二天不生产的那一夜（共 {charge_nights} 夜）算浪费，连带水泵 25 kW", "amount": {"kwh": _kwh(plant.parts["S6"]), "nights": charge_nights}, "needs": "按生产日历对齐夜间（自己算 days + OP026 + OP004 或 OP007 按日期）；周日夜为周一蓄冷是正常的"},
            {"id": "S7", "object": "CP", "what": "冷却塔水泵在放假、不生产的白天（07:00–23:00）冷水机组停着时仍开着", "kb": "知识库 §4 候选联动缺失（第 1458 行）；附录 C ZQ11 水泵与主机电量比（别的厂）", "rule": "不生产的日子 07:00–23:00 水泵 25 kW，冷水机组 0", "amount": {"kwh": _kwh(plant.parts["S7"])}, "needs": "两块表对照（自己算：OP004 或比值 OP015）；问卷设备·04 待核实"},
            {"id": "S8", "object": "OF", "what": "办公楼空调工作日开到 21:00、早开 1 小时，每个周六和放假的工作日也开，服务时段只有工作日 08:00–18:00", "kb": "知识库 启停 SOP / 非服务窗口关停（第 2275 行）；附录 C HB-17（别的厂）", "rule": "服务时段外开着的部分按 50 − 2 kW", "amount": {"kwh": _kwh(plant.parts["S8"])}, "needs": "按问卷行政·01 的服务时段切窗（自己算 OP026 + OP004 + OP007）"},
        ],
        "not_losses": [
            {"id": "N1", "object": "N2", "what": "制氮机全天 45 kW 恒定", "why": "问卷设备·01：保护气，全年连续，不能停"},
            {"id": "N2", "object": "F1、F3 的 C 件", "what": "C 件单耗明显高", "why": "问卷工艺·01：C 件工艺卡保温 16 小时，不能缩短"},
            {"id": "N3", "object": "CH", "what": "周日夜里和工作日前一夜的蓄冷", "why": "为第二天生产蓄冷，正常"},
            {"id": "N4", "object": "WW", "what": "污水站停产也有 18 kW", "why": "问卷环保·01：24 小时运行"},
            {"id": "N5", "object": "F1、F3（以及 F2 的短间隔）", "what": "24 小时以内的炉间保温 60 kW", "why": "问卷工艺·02 的规程允许"},
        ],
    }


def main(argv: list[str]) -> None:
    folder, key = Path(argv[0]), Path(argv[1])
    write_plant(folder)
    key.parent.mkdir(parents=True, exist_ok=True)
    key.write_text(yaml.safe_dump(answer_key(), allow_unicode=True, sort_keys=False, width=200), encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1:])
