import json
from datetime import datetime, timezone

from app.db import 写事务, 连接
from app.modules import 截止纪元票 as 纪元
from fastapi import HTTPException


def 此刻() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _定票(conn, 票号: str, 现在: str):
    """沿纪元重发链定位真正该收确认的票。返回 (收证票号, 票行, 纪元行)。

    - 旧票被纪元「重发」作废 → 改记到重发新票（旧票正式集冻结）；
    - 有延期却无纪元（半截）/ 纪元非生效 / 纪元过期 → 失败闭，
      不得无纪元抬旧票正式、不得纪元过期仍按可升。
    """
    for _ in range(8):
        t = conn.execute("SELECT * FROM 下发票 WHERE 票号=?", (票号,)).fetchone()
        if not t:
            raise HTTPException(400, f"下发票不存在:{票号}")
        if t["状态"] not in ("已下发", "回滚中", "已重发"):
            raise HTTPException(400, f"票状态不可回读:{t['状态']}")
        E, 拒, 新票 = 纪元.校回读(conn, 票号, 现在)
        if 新票:
            票号 = 新票
            continue
        if 拒:
            raise HTTPException(400, 拒)
        if t["状态"] == "已重发":
            新, _, 拒2 = 纪元.选重发承接(conn, 票号, 现在)
            if not 新:
                raise HTTPException(400, 拒2)
            票号 = 新
            continue
        E2, 拒 = 纪元.校验重发承接(conn, 票号, 现在)
        if 拒:
            raise HTTPException(400, 拒)
        return 票号, t, (E2 or E)
    raise HTTPException(400, f"纪元重发链过深:{票号}")


def _有效截止(conn, ticket) -> str:
    """有效截止与核证 / 扫描同口径：回读截止、已物化有效截止、最新延期取最大。

    只信票面字段会在延期未物化时把旧截止当可升窗——这里与截止链保持一致。
    """
    延期 = conn.execute(
        "SELECT MAX(延期截止) AS d FROM 回读延期 WHERE 票号=?", (ticket["票号"],)
    ).fetchone()
    return max(
        ticket["回读截止"] or "",
        ticket["有效截止"] or "",
        (延期["d"] or "") if 延期 else "",
    )


def 记回读(体: dict) -> dict:
    """回读写入：按架构消化纪元票。

    - 有延期必须有纪元（延期多于纪元 = 半截，失败闭）；
    - 纪元须生效且未过期，过期纪元不收确认（不得把票抬回可升）；
    - 「重发」口径的旧票：确认记录追到新票（重发票号），旧票正式集冻结；
    - 「直延」口径：确认照常记入原票正式窗，票保持可升。
    """
    with 写事务() as conn:
        现在 = 此刻()
        传入票号 = 体["票号"]
        票号, ticket, E = _定票(conn, 传入票号, 现在)
        有效截止 = _有效截止(conn, ticket)
        if 有效截止 and 现在 > 有效截止:
            raise HTTPException(400, f"回读已截止:{票号} 有效截止:{有效截止}")
        承接 = 传入票号 if 票号 != 传入票号 else ""
        纪元号 = E["纪元号"] if E else ""

        证号 = 体.get("证号") or f"证-{票号}-{体['边缘键']}"
        所见 = 体.get("所见版本键") or ticket["版本键"]
        结果 = 体.get("结果", "确认")
        if 结果 == "确认" and 所见 != ticket["版本键"]:
            结果 = "偏差"
        conn.execute(
            """INSERT INTO 回读证(证号, 票号, 边缘键, 所见版本键, 结果, 回读时, 说明)
               VALUES (?,?,?,?,?,?,?)
               ON CONFLICT(证号) DO UPDATE SET
                 所见版本键=excluded.所见版本键, 结果=excluded.结果,
                 回读时=excluded.回读时, 说明=excluded.说明""",
            (证号, 票号, 体["边缘键"], 所见, 结果, 现在, 体.get("说明", "")),
        )
        if 结果 == "确认" and (纪元号 or 承接):
            conn.execute(
                "INSERT INTO 命运账(对象类型, 对象键, 命运, 时刻, 说明) VALUES (?,?,?,?,?)",
                (
                    "下发票",
                    票号,
                    "确认",
                    现在,
                    (f"纪元{纪元号}窗内确认" if 纪元号 else "正式窗确认")
                    + (f"（承接自{承接}）" if 承接 else ""),
                ),
            )
    return {
        "证号": 证号,
        "票号": 票号,
        "边缘键": 体["边缘键"],
        "结果": 结果,
        "纪元号": 纪元号,
        "承接自": 承接,
        "重发票号": 票号 if 承接 else "",
    }


def 装回读夹具(体: dict) -> dict:
    批次 = 体.get("批次编号") or f"回读-{此刻()}"
    结果 = []
    for item in 体.get("回读") or []:
        try:
            结果.append(记回读(item))
        except HTTPException as e:
            结果.append(
                {
                    "票号": item.get("票号", ""),
                    "边缘键": item.get("边缘键", ""),
                    "结果": "拒绝",
                    "错误": str(e.detail),
                }
            )
    conn = 连接()
    try:
        报告 = {"类型": "回读", "结果": 结果}
        conn.execute(
            "INSERT OR REPLACE INTO 装载批次(编号, 时刻, 报告) VALUES (?,?,?)",
            (批次, 此刻(), json.dumps(报告, ensure_ascii=False)),
        )
        conn.commit()
    finally:
        conn.close()
    return {"批次编号": 批次, "报告": 报告}
