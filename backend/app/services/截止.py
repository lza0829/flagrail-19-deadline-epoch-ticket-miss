"""回读截止收口：截止扫描 / 书面延期 / 截止核证 / 晋升闸。

口径（两分叉取并集，可区分点在「过原截止、延期未耗尽」）：
- 无书面延期 → 以超时收口为准：扫描把票打进「超时收口」，晋升拒绝，
  迟到确认不得把票拉回可升（回读写入侧同样失败闭）。
- 有书面延期且未耗尽 → 票保持「已下发」待确认，有效截止物化为延期截止；
  延期耗尽（有效截止也过期）才收口。
- 原截止瞬间不得直接当可升：晋升须 票态已下发 + 未过有效截止 + 边缘名册齐套。

截止纪元票（全链路同票同事务）：
- 每次书面延期必须同票开一条纪元票（票号、旧截止、新截止、纪元号、口径）；
  延期成功而纪元票空 = 半截，禁止。
- 纪元口径在延期时择定并落库，之后回读 / 晋升 / 下发 / 扫描 / 贯验 一律按该口径：
  「直延」持未过期纪元票可把确认记入原票正式窗并保持可升；
  「重发」同事务作废旧下发、开新已下发票，迟到确认只记入新票，旧票正式集冻结。
- 纪元过期不得再收确认、不得晋升（禁止纪元过期仍按可升）。

硬约束：截止扫描、回读写入、延期、晋升、命运条同票同事务（写事务 BEGIN IMMEDIATE）；
延期与迟到确认抢锁失败闭；扫描整体原子，不得半截。
"""

import json
from datetime import datetime, timezone

from app.db import 写事务, 连接
from app.modules import 截止纪元票 as 纪元
from fastapi import HTTPException


def 此刻() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _站规(conn, 键: str, 默认: str) -> str:
    row = conn.execute("SELECT 值 FROM 站规 WHERE 键=?", (键,)).fetchone()
    return row["值"] if row else 默认


def _最新延期截止(conn, 票号: str) -> str:
    row = conn.execute(
        "SELECT MAX(延期截止) AS d FROM 回读延期 WHERE 票号=?", (票号,)
    ).fetchone()
    return (row["d"] or "") if row else ""


def _齐套(conn, 票号: str, 名册: list) -> list:
    """返回缺口边缘：名册中还没有「确认」回读的边缘。"""
    已确认 = {
        r["边缘键"]
        for r in conn.execute(
            "SELECT DISTINCT 边缘键 FROM 回读证 WHERE 票号=? AND 结果='确认'", (票号,)
        )
    }
    return [e for e in 名册 if e not in 已确认]


def 核证(conn, 票号: str) -> dict:
    """截止核证：返回 截止、延期截止、票态、可否晋升、valid，并带纪元号/增量/新票号。

    valid=False 即账实不符：已下发却已过有效截止（假已下发可升）、
    超时收口/已晋升却缺命运条（半截）、延期无纪元、纪元过期仍按可升。
    """
    t = conn.execute("SELECT * FROM 下发票 WHERE 票号=?", (票号,)).fetchone()
    if not t:
        raise HTTPException(404, f"下发票不存在:{票号}")
    回读截止 = t["回读截止"] or ""
    延期截止 = _最新延期截止(conn, 票号)
    有效截止 = max(回读截止, 延期截止, t["有效截止"] or "")
    try:
        名册 = json.loads(t["边缘名册"] or "[]")
    except Exception:
        名册 = []
    缺口 = _齐套(conn, 票号, 名册)
    齐套 = bool(名册) and not 缺口
    过期 = bool(有效截止) and 此刻() > 有效截止
    票态 = t["状态"]

    E = 纪元.纪元For票(conn, 票号)
    纪元问题 = 纪元.校晋升(conn, 票号, 此刻(), 票态)
    增量 = 纪元.旧票正式增量(conn, E) if E else 0
    是承接票 = bool(E and E["重发票号"] == 票号)
    新票号 = "" if 是承接票 else (E["重发票号"] if E else "")

    可否晋升 = (
        票态 == "已下发" and not 过期 and 齐套 and not 纪元问题
    )
    问题 = []
    if 票态 == "已下发" and 过期:
        问题.append("假已下发可升：已过有效截止仍未收口")
    问题.extend(纪元问题)
    if 票态 == "超时收口" and not conn.execute(
        "SELECT 1 FROM 命运账 WHERE 对象类型='下发票' AND 对象键=? AND 命运='超时收口'",
        (票号,),
    ).fetchone():
        问题.append("超时收口缺命运条（半截）")
    if 票态 == "已晋升" and not conn.execute(
        "SELECT 1 FROM 命运账 WHERE 对象类型='下发票' AND 对象键=? AND 命运='晋升'",
        (票号,),
    ).fetchone():
        问题.append("已晋升缺命运条（半截）")
    if not 名册:
        问题.append("未约定边缘名册")
    elif 缺口:
        问题.append(f"缺口边缘:{','.join(缺口)}")

    return {
        "票号": 票号,
        "截止": 回读截止,
        "延期截止": 延期截止,
        "有效截止": 有效截止,
        "票态": 票态,
        "齐套": 齐套,
        "缺口边缘": 缺口,
        "可否晋升": 可否晋升,
        "纪元号": E["纪元号"] if E else "",
        "纪元口径": E["口径"] if E else "",
        "纪元态": E["状态"] if E else "",
        "新票号": 新票号,
        "重发票号": 新票号,
        "承接旧票号": E["票号"] if 是承接票 else "",
        "旧票正式增量": 增量,
        "valid": not any(
            "假已下发" in p or "半截" in p or "纪元" in p or "重发" in p for p in 问题
        ),
        "说明": "；".join(问题) if 问题 else "齐",
    }


def 核证票(票号: str) -> dict:
    conn = 连接()
    try:
        return 核证(conn, 票号)
    finally:
        conn.close()


def 核证纪元票(票号: str) -> dict:
    conn = 连接()
    try:
        return 纪元.核证纪元(conn, 票号)
    finally:
        conn.close()


def 列纪元(票号: str = "") -> list:
    conn = 连接()
    try:
        return 纪元.纪元清单(conn, 票号)
    finally:
        conn.close()


def 跑扫描(体: dict | None = None) -> dict:
    """截止扫描：每张已下发票——过有效截止则收口（同票写命运条、纪元结清/过期），
    有未耗尽书面延期则物化新有效截止。整体一个写事务，不得半截。"""
    现在 = 此刻()
    收口 = []
    物化 = []
    纪元过期 = []
    with 写事务() as conn:
        rows = conn.execute(
            "SELECT 票号, 回读截止, 有效截止 FROM 下发票 WHERE 状态='已下发'"
        ).fetchall()
        for r in rows:
            票号 = r["票号"]
            回读截止 = r["回读截止"] or ""
            if not 回读截止:
                continue
            延期截止 = _最新延期截止(conn, 票号)
            # 延期必须有纪元票；延期多于纪元即半截，扫描不得替它兜底
            if 纪元.延期数(conn, 票号) > 纪元.纪元数(conn, 票号):
                continue
            有效截止 = max(回读截止, 延期截止)
            if 现在 > 有效截止:
                conn.execute(
                    "UPDATE 下发票 SET 状态='超时收口', 有效截止=? WHERE 票号=?",
                    (有效截止, 票号),
                )
                conn.execute(
                    "INSERT INTO 命运账(对象类型, 对象键, 命运, 时刻, 说明) VALUES (?,?,?,?,?)",
                    ("下发票", 票号, "超时收口", 现在, "回读截止收口：过有效截止未齐套"),
                )
                纪元.结清纪元(conn, 票号, "过期")
                收口.append(票号)
            elif 有效截止 != (r["有效截止"] or ""):
                conn.execute(
                    "UPDATE 下发票 SET 有效截止=? WHERE 票号=?", (有效截止, 票号)
                )
                物化.append({"票号": 票号, "有效截止": 有效截止})
        for e in conn.execute(
            "SELECT 编号, 纪元号 FROM 截止纪元票表 WHERE 状态='生效' AND 新截止!='' AND 新截止 < ?",
            (现在,),
        ).fetchall():
            conn.execute("UPDATE 截止纪元票表 SET 状态='过期' WHERE 编号=?", (e["编号"],))
            纪元过期.append(e["纪元号"])
    return {
        "扫描时": 现在,
        "收口": 收口,
        "物化": 物化,
        "纪元过期": 纪元过期,
        "扫描数": len(rows),
    }


def 写延期(体: dict) -> dict:
    """书面延期：同票同事务落延期实体 + 纪元票（+ 重发新票），物化有效截止。

    已收口/已回滚票不可延期（不可复活）。纪元口径在延期时择定：
    直延（旧票继续收确认）或重发（旧票作废、新票承接迟到确认）。
    """
    票号 = 体["票号"]
    延期截止 = 体["延期截止"]
    with 写事务() as conn:
        t = conn.execute("SELECT * FROM 下发票 WHERE 票号=?", (票号,)).fetchone()
        if not t:
            raise HTTPException(400, f"下发票不存在:{票号}")
        try:
            口径 = 纪元.校验口径(体.get("口径") or _站规(conn, "纪元口径", "直延"))
        except ValueError as e:
            raise HTTPException(400, str(e))
        已有 = conn.execute(
            "SELECT 1 FROM 回读延期 WHERE 票号=? AND 延期截止=?", (票号, 延期截止)
        ).fetchone()
        if 已有:
            E = 纪元.最新纪元(conn, 票号)
            if E and E["新截止"] == 延期截止:
                return {
                    "票号": 票号,
                    "延期截止": 延期截止,
                    "有效截止": max(t["有效截止"] or "", 延期截止),
                    "纪元号": E["纪元号"],
                    "纪元口径": E["口径"],
                    "重发票号": E["重发票号"],
                    "幂等": True,
                }
            raise HTTPException(400, f"延期已存在但纪元票缺失或不一致（半截）:{票号}")
        if t["状态"] != "已下发":
            raise HTTPException(400, f"票状态不可延期:{t['状态']}")
        当前有效 = max(t["回读截止"] or "", _最新延期截止(conn, 票号))
        旧截止 = 当前有效 or (t["有效截止"] or "")
        if 当前有效 and 延期截止 <= 当前有效:
            raise HTTPException(400, f"延期截止须晚于当前有效截止:{当前有效}")
        上限 = int(_站规(conn, "最大延期次数", "1"))
        已次数 = 纪元.延期数(conn, 票号)
        if 已次数 >= 上限:
            raise HTTPException(400, f"延期耗尽:{票号} 已{已次数}次/上限{上限}")
        现在 = 此刻()

        # 同一旧票再延期：旧纪元置「被续」，保证同一时刻只有一个生效窗
        纪元.续纪元(conn, 票号)
        旧票基线 = 纪元.正式确认数(conn, 票号)
        重发票号 = ""
        if 口径 == "重发":
            重发票号 = 体.get("重发票号") or f"{票号}-重发{已次数 + 1}"
            if 重发票号 == 票号:
                raise HTTPException(400, f"重发票号不得等于旧票号:{票号}")
            已重 = conn.execute(
                "SELECT * FROM 下发票 WHERE 票号=?", (重发票号,)
            ).fetchone()
            if 已重 and 已重["状态"] != "已下发":
                raise HTTPException(400, f"重发目标票状态不可用:{已重['状态']}")
            if 已重 and (
                已重["版本键"] != t["版本键"] or 已重["桶键"] != t["桶键"]
            ):
                raise HTTPException(400, f"重发目标票非同一版本/桶:{重发票号}")
            if 已重 and 纪元.纪元For票(conn, 重发票号):
                raise HTTPException(400, f"重发目标票已挂纪元，不得复用:{重发票号}")
            if 已重 and (已重["回读截止"] or "") < 延期截止:
                raise HTTPException(
                    400, f"重发目标票回读截止早于延期截止，不得复用:{重发票号}"
                )
            if not 已重:
                conn.execute(
                    """INSERT INTO 下发票
                       (票号, 开关键, 版本键, 桶键, 状态, 下发时, 世代, 说明,
                        回读截止, 有效截止, 边缘名册)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        重发票号,
                        t["开关键"],
                        t["版本键"],
                        t["桶键"],
                        "已下发",
                        现在,
                        int(t["世代"] or 1) + 1,
                        f"纪元重发：承接{票号}延期窗口",
                        延期截止,
                        延期截止,
                        t["边缘名册"] or "[]",
                    ),
                )

        conn.execute(
            "INSERT INTO 回读延期(票号, 延期截止, 记时, 说明) VALUES (?,?,?,?)",
            (票号, 延期截止, 现在, 体.get("说明", "")),
        )
        if 口径 == "重发":
            conn.execute(
                "UPDATE 下发票 SET 状态='已重发', 有效截止=? WHERE 票号=?",
                (延期截止, 票号),
            )
        else:
            conn.execute(
                "UPDATE 下发票 SET 有效截止=? WHERE 票号=?", (延期截止, 票号)
            )
        纪元号 = 纪元.开纪元(
            conn,
            票号=票号,
            旧截止=旧截止,
            新截止=延期截止,
            口径=口径,
            重发票号=重发票号,
            旧票确认基线=旧票基线,
            说明=体.get("说明", ""),
            现在=现在,
        )
        conn.execute(
            "INSERT INTO 命运账(对象类型, 对象键, 命运, 时刻, 说明) VALUES (?,?,?,?,?)",
            (
                "下发票",
                票号,
                "延期",
                现在,
                f"书面延期至{延期截止}·纪元{纪元号}·{口径}"
                + (f"·重发{重发票号}" if 重发票号 else ""),
            ),
        )
        if 重发票号:
            conn.execute(
                "INSERT INTO 命运账(对象类型, 对象键, 命运, 时刻, 说明) VALUES (?,?,?,?,?)",
                ("下发票", 重发票号, "重发", 现在, f"纪元{纪元号}承接{票号}迟到确认"),
            )
    return {
        "票号": 票号,
        "延期截止": 延期截止,
        "有效截止": 延期截止,
        "次数": 已次数 + 1,
        "纪元号": 纪元号,
        "纪元口径": 口径,
        "重发票号": 重发票号,
    }


def 晋升票(体: dict) -> dict:
    """晋升闸：核证不过即拒（失败闭）。过了才同票落 票态+版本态+命运条+纪元结清。"""
    票号 = 体["票号"]
    with 写事务() as conn:
        t = conn.execute("SELECT * FROM 下发票 WHERE 票号=?", (票号,)).fetchone()
        if not t:
            raise HTTPException(400, f"下发票不存在:{票号}")
        if t["状态"] == "已晋升":
            return {"票号": 票号, "状态": "已晋升", "幂等": True}
        纪元问题 = 纪元.校晋升(conn, 票号, 此刻())
        if 纪元问题:
            raise HTTPException(400, f"不可晋升:{'；'.join(纪元问题)}")
        证 = 核证(conn, 票号)
        if not 证["可否晋升"]:
            raise HTTPException(400, f"不可晋升:{证['说明']}")
        现在 = 此刻()
        conn.execute("UPDATE 下发票 SET 状态='已晋升' WHERE 票号=?", (票号,))
        conn.execute(
            "UPDATE 开关版本 SET 状态='已晋升' WHERE 版本键=?", (t["版本键"],)
        )
        conn.execute(
            "INSERT INTO 命运账(对象类型, 对象键, 命运, 时刻, 说明) VALUES (?,?,?,?,?)",
            ("下发票", 票号, "晋升", 现在, 体.get("说明", "灰度晋升全量")),
        )
        conn.execute(
            "INSERT INTO 命运账(对象类型, 对象键, 命运, 时刻, 说明) VALUES (?,?,?,?,?)",
            ("开关版本", t["版本键"], "晋升", 现在, "随票晋升"),
        )
        纪元.结清纪元(conn, 票号, "结清")
    return {"票号": 票号, "状态": "已晋升", "幂等": False}


def 列延期(票号: str = "") -> list:
    conn = 连接()
    try:
        if 票号:
            rows = conn.execute(
                "SELECT * FROM 回读延期 WHERE 票号=? ORDER BY 编号 DESC", (票号,)
            )
        else:
            rows = conn.execute("SELECT * FROM 回读延期 ORDER BY 编号 DESC LIMIT 200")
        return [dict(r) for r in rows]
    finally:
        conn.close()


def 拨截止(票号们: list, 到: str) -> dict:
    """夹具专用：把票的回读截止/有效截止拨到指定时刻，模拟「截止到了」。"""
    with 写事务() as conn:
        for 票号 in 票号们:
            conn.execute(
                "UPDATE 下发票 SET 回读截止=?, 有效截止=? WHERE 票号=?",
                (到, 到, 票号),
            )
    return {"票号": 票号们, "拨到": 到}


def 装截止夹具(体: dict) -> dict:
    """截止 / 纪元演练夹具：入轨→分桶→下发→回读→拨截止→书面延期→扫描→迟到。

    延期条目可带「口径」（直延 / 重发）；迟到条目走正式回读写闸，
    被拒也记账，供断言「旧票增量 / 新票有无」分叉。
    """
    from app.services import 入轨, 分桶, 下发, 回读

    批次 = 体.get("批次编号") or f"截止-{此刻()}"
    报告 = {"类型": "截止演练"}
    if 体.get("版本"):
        报告["入轨"] = 入轨.入一批(
            {"批次编号": f"{批次}-入轨", "版本": 体["版本"]}
        )["报告"]
    if 体.get("分桶"):
        报告["分桶"] = [分桶.写桶(b) for b in 体["分桶"]]
    if 体.get("下发"):
        报告["下发"] = [下发.下一票(d) for d in 体["下发"]]
    if 体.get("回读"):
        报告["回读"] = _灌回读(回读, 体["回读"])
    if 体.get("拨截止"):
        拨 = 体["拨截止"]
        报告["拨截止"] = 拨截止(拨["票号"], 拨["到"])
    if 体.get("延期"):
        outs = []
        for e0 in 体["延期"]:
            try:
                outs.append(写延期(e0))
            except HTTPException as e:
                outs.append(
                    {"票号": e0.get("票号", ""), "结果": "拒绝", "错误": str(e.detail)}
                )
        报告["延期"] = outs
    if 体.get("迟到"):
        报告["迟到"] = _灌回读(回读, 体["迟到"])
    if 体.get("扫描"):
        报告["扫描"] = 跑扫描({})
    报告["纪元"] = _纪元快照(报告, 体)
    conn = 连接()
    try:
        conn.execute(
            "INSERT OR REPLACE INTO 装载批次(编号, 时刻, 报告) VALUES (?,?,?)",
            (批次, 此刻(), json.dumps(报告, ensure_ascii=False)),
        )
        conn.commit()
    finally:
        conn.close()
    return {"批次编号": 批次, "报告": 报告}


def _灌回读(回读模块, 条目们: list) -> list:
    outs = []
    for r0 in 条目们:
        try:
            outs.append(回读模块.记回读(r0))
        except HTTPException as e:
            outs.append(
                {
                    "票号": r0.get("票号", ""),
                    "边缘键": r0.get("边缘键", ""),
                    "结果": "拒绝",
                    "错误": str(e.detail),
                }
            )
    return outs


def _纪元快照(报告: dict, 体: dict) -> list:
    """报告附带每票纪元核证，供夹具断言直接读取。"""
    票号们 = []
    for k in ("下发", "延期"):
        for x in 体.get(k) or []:
            if x.get("票号") and x["票号"] not in 票号们:
                票号们.append(x["票号"])
    out = []
    for 票号 in 票号们:
        try:
            out.append(核证纪元票(票号))
        except HTTPException:
            continue
    return out
