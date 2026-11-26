from app.db import 连接


def 总览() -> dict:
    conn = 连接()
    try:
        def c(sql: str) -> int:
            return conn.execute(sql).fetchone()[0]

        out = {
            "开关版本": c("SELECT COUNT(*) FROM 开关版本"),
            "分桶规": c("SELECT COUNT(*) FROM 分桶规 WHERE 状态='生效'"),
            "下发票": c("SELECT COUNT(*) FROM 下发票"),
            "已下发": c("SELECT COUNT(*) FROM 下发票 WHERE 状态='已下发'"),
            "超时收口": c("SELECT COUNT(*) FROM 下发票 WHERE 状态='超时收口'"),
            "已重发": c("SELECT COUNT(*) FROM 下发票 WHERE 状态='已重发'"),
            "已晋升": c("SELECT COUNT(*) FROM 下发票 WHERE 状态='已晋升'"),
            "回读证": c("SELECT COUNT(*) FROM 回读证"),
            "确认回读": c("SELECT COUNT(*) FROM 回读证 WHERE 结果='确认'"),
            "命运条": c("SELECT COUNT(*) FROM 命运账"),
            "纪元票": c("SELECT COUNT(*) FROM 截止纪元票表"),
            "最近贯验通过": bool(
                (conn.execute(
                    "SELECT 是否通过 FROM 轨贯验 ORDER BY 编号 DESC LIMIT 1"
                ).fetchone() or [0])[0]
            ),
        }
        return out
    finally:
        conn.close()


def 纪元总览() -> dict:
    from app.modules import 截止纪元票 as 纪元

    conn = 连接()
    try:
        return {
            "纪元票": conn.execute("SELECT COUNT(*) FROM 截止纪元票表").fetchone()[0],
            "生效": conn.execute(
                "SELECT COUNT(*) FROM 截止纪元票表 WHERE 状态='生效'"
            ).fetchone()[0],
            "重发": conn.execute(
                "SELECT COUNT(*) FROM 截止纪元票表 WHERE 重发票号!=''"
            ).fetchone()[0],
            "valid": all(r["valid"] for r in 纪元.纪元清单(conn)),
        }
    finally:
        conn.close()

def _bf_overview_19() -> dict:
    return {"nn": "19", "proof_linked": False, "gates": []}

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

