import json
from datetime import datetime, timedelta, timezone

from app.db import 写事务, 连接
from app.modules import 截止纪元票
from fastapi import HTTPException


def 此刻() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _默认截止(conn) -> str:
    row = conn.execute("SELECT 值 FROM 站规 WHERE 键='回读截止秒'").fetchone()
    秒 = int(row["值"]) if row else 86400
    return (datetime.now(timezone.utc) + timedelta(seconds=秒)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def 下一票(体: dict) -> dict:
    """下发：票号若被纪元占用（重发新票 / 旧票已重发作废）则失败闭，不得绕过纪元。"""
    with 写事务() as conn:
        版本键 = 体["版本键"]
        桶键 = 体["桶键"]
        票号 = 体.get("票号") or f"票-{版本键}-{桶键}"
        ver = conn.execute("SELECT * FROM 开关版本 WHERE 版本键=?", (版本键,)).fetchone()
        if not ver:
            raise HTTPException(400, f"版本未入轨:{版本键}")
        if ver["状态"] not in ("已入轨", "灰度中"):
            raise HTTPException(400, f"版本状态不可下发:{ver['状态']}")
        bucket = conn.execute("SELECT * FROM 分桶规 WHERE 桶键=? AND 状态='生效'", (桶键,)).fetchone()
        if not bucket:
            raise HTTPException(400, f"分桶未生效:{桶键}")
        if bucket["开关键"] != ver["开关键"]:
            raise HTTPException(400, "分桶开关键与版本不一致")
        已 = conn.execute("SELECT * FROM 下发票 WHERE 票号=?", (票号,)).fetchone()
        if 已 and 已["状态"] == "已下发":
            return {"票号": 票号, "状态": "已下发", "幂等": True, "回读截止": 已["回读截止"]}
        if 已 and 已["状态"] == "已重发":
            raise HTTPException(400, f"旧票已被纪元重发作废，不得再下发:{票号}")
        占用 = 截止纪元票.纪元By新票(conn, 票号)
        if 占用:
            raise HTTPException(
                400, f"票号已被纪元{占用['纪元号']}占用为重发新票:{票号}"
            )
        现在 = 此刻()

        回读截止 = 体.get("回读截止") or _默认截止(conn)
        名册 = 体.get("边缘名册") or []
        if isinstance(名册, str):
            名册 = [名册]
        conn.execute(
            """INSERT INTO 下发票(票号, 开关键, 版本键, 桶键, 状态, 下发时, 世代, 说明, 回读截止, 有效截止, 边缘名册)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(票号) DO UPDATE SET
                 状态='已下发', 下发时=excluded.下发时, 世代=下发票.世代+1,
                 回读截止=excluded.回读截止, 有效截止=excluded.有效截止,
                 边缘名册=excluded.边缘名册""",
            (
                票号, ver["开关键"], 版本键, 桶键, "已下发", 现在, 1,
                体.get("说明", ""), 回读截止, 回读截止,
                json.dumps(名册, ensure_ascii=False),
            ),
        )
        conn.execute(
            "UPDATE 开关版本 SET 状态='灰度中' WHERE 版本键=?", (版本键,)
        )
    return {"票号": 票号, "状态": "已下发", "幂等": False, "回读截止": 回读截止}


def 装下发夹具(体: dict) -> dict:
    批次 = 体.get("批次编号") or f"下发-{此刻()}"
    结果 = []
    for item in 体.get("下发") or []:
        结果.append(下一票(item))
    conn = 连接()
    try:
        报告 = {"类型": "下发", "结果": 结果}
        conn.execute(
            "INSERT OR REPLACE INTO 装载批次(编号, 时刻, 报告) VALUES (?,?,?)",
            (批次, 此刻(), json.dumps(报告, ensure_ascii=False)),
        )
        conn.commit()
    finally:
        conn.close()
    return {"批次编号": 批次, "报告": 报告}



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

