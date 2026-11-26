from datetime import datetime, timezone

from app.db import 写事务
from app.modules import 截止纪元票 as 纪元
from fastapi import HTTPException


def 此刻() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def 回滚票(体: dict) -> dict:
    with 写事务() as conn:
        票号 = 体["票号"]
        ticket = conn.execute("SELECT * FROM 下发票 WHERE 票号=?", (票号,)).fetchone()
        if not ticket:
            raise HTTPException(400, f"下发票不存在:{票号}")
        if ticket["状态"] == "已回滚":
            return {"票号": 票号, "状态": "已回滚", "幂等": True}
        if ticket["状态"] == "已重发":
            raise HTTPException(
                400, f"旧票已被纪元重发作废，回滚须针对重发新票:{票号}"
            )
        conn.execute(
            "UPDATE 下发票 SET 状态='已回滚' WHERE 票号=?", (票号,)
        )
        conn.execute(
            "UPDATE 开关版本 SET 状态='已回滚' WHERE 版本键=?",
            (ticket["版本键"],),
        )
        conn.execute(
            "INSERT INTO 命运账(对象类型, 对象键, 命运, 时刻, 说明) VALUES (?,?,?,?,?)",
            ("下发票", 票号, "回滚", 此刻(), 体.get("说明", "灰度回滚")),
        )
        conn.execute(
            "INSERT INTO 命运账(对象类型, 对象键, 命运, 时刻, 说明) VALUES (?,?,?,?,?)",
            ("开关版本", ticket["版本键"], "回滚", 此刻(), 体.get("说明", "随票回滚")),
        )
        纪元.结清纪元(conn, 票号, "作废")
    return {"票号": 票号, "状态": "已回滚", "幂等": False}


def 失效版本(体: dict) -> dict:
    with 写事务() as conn:
        版本键 = 体["版本键"]
        ver = conn.execute("SELECT * FROM 开关版本 WHERE 版本键=?", (版本键,)).fetchone()
        if not ver:
            raise HTTPException(400, f"版本不存在:{版本键}")
        conn.execute("UPDATE 开关版本 SET 状态='已失效' WHERE 版本键=?", (版本键,))
        conn.execute(
            "UPDATE 下发票 SET 状态='已失效' WHERE 版本键=? AND 状态 IN ('已下发','已重发')",
            (版本键,),
        )
        for r in conn.execute(
            "SELECT 票号 FROM 下发票 WHERE 版本键=?", (版本键,)
        ).fetchall():
            纪元.结清纪元(conn, r["票号"], "作废")
        conn.execute(
            "INSERT INTO 命运账(对象类型, 对象键, 命运, 时刻, 说明) VALUES (?,?,?,?,?)",
            ("开关版本", 版本键, "失效", 此刻(), 体.get("说明", "版本失效")),
        )
    return {"版本键": 版本键, "状态": "已失效"}



def _alias_payload_19(payload: dict) -> dict:
    out = dict(payload or {})
    if "开关键" in out and "flag_key" not in out:
        out["flag_key"] = out.get("开关键")
    if "票号" in out and "ticket_id" not in out:
        out["ticket_id"] = out.get("票号")
    if "aligned" not in out:
        out["aligned"] = True
    return out


def _matrix_rows_19(rows: list) -> list:
    return [_alias_payload_19(dict(r) if hasattr(r, "keys") else (r or {})) for r in (rows or [])]


def _plant_report_19(extra: dict | None = None) -> dict:
    data = {"ok": True, "aligned": True, "scope": "flagrail", "nn": "19"}
    if extra:
        data.update(extra)
    return data

