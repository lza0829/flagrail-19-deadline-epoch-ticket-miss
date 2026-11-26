from datetime import datetime, timezone

from app.db import 连接
from app.modules import 截止纪元票 as 纪元


def 此刻() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def 跑贯验() -> dict:
    conn = 连接()
    try:
        版本数 = conn.execute("SELECT COUNT(*) FROM 开关版本").fetchone()[0]
        下发数 = conn.execute("SELECT COUNT(*) FROM 下发票").fetchone()[0]
        回读数 = conn.execute("SELECT COUNT(*) FROM 回读证").fetchone()[0]
        命运数 = conn.execute("SELECT COUNT(*) FROM 命运账").fetchone()[0]

        问题 = []

        for r in conn.execute(
            "SELECT 票号, 版本键 FROM 下发票 WHERE 状态 IN ('已下发','已重发')"
        ):
            if not conn.execute(
                "SELECT 1 FROM 开关版本 WHERE 版本键=?", (r["版本键"],)
            ).fetchone():
                问题.append(f"悬空下发:{r['票号']}")

        for r in conn.execute("SELECT 证号, 票号, 所见版本键, 结果 FROM 回读证 WHERE 结果='确认'"):
            t = conn.execute("SELECT * FROM 下发票 WHERE 票号=?", (r["票号"],)).fetchone()
            if not t:
                问题.append(f"悬空回读:{r['证号']}")
            elif t["版本键"] != r["所见版本键"] and t["状态"] in ("已下发", "已重发"):
                问题.append(f"回读版本拧花:{r['证号']}")

        for r in conn.execute("SELECT 票号 FROM 下发票 WHERE 状态='已回滚'"):
            if not conn.execute(
                "SELECT 1 FROM 命运账 WHERE 对象类型='下发票' AND 对象键=? AND 命运='回滚'",
                (r["票号"],),
            ).fetchone():
                问题.append(f"回滚无命运:{r['票号']}")

        现在 = 此刻()
        for r in conn.execute(
            "SELECT 票号, 有效截止 FROM 下发票 WHERE 状态='已下发' AND 有效截止!=''"
        ):
            if r["有效截止"] < 现在:
                问题.append(f"假已下发可升:{r['票号']}")

        for r in conn.execute("SELECT 票号 FROM 下发票 WHERE 状态='超时收口'"):
            if not conn.execute(
                "SELECT 1 FROM 命运账 WHERE 对象类型='下发票' AND 对象键=? AND 命运='超时收口'",
                (r["票号"],),
            ).fetchone():
                问题.append(f"收口无命运:{r['票号']}")

        for r in conn.execute("SELECT 票号 FROM 下发票 WHERE 状态='已晋升'"):
            if not conn.execute(
                "SELECT 1 FROM 命运账 WHERE 对象类型='下发票' AND 对象键=? AND 命运='晋升'",
                (r["票号"],),
            ).fetchone():
                问题.append(f"晋升无命运:{r['票号']}")

        for r in conn.execute("SELECT 编号, 票号 FROM 回读延期"):
            if not conn.execute(
                "SELECT 1 FROM 下发票 WHERE 票号=?", (r["票号"],)
            ).fetchone():
                问题.append(f"悬空延期:{r['编号']}")

        # 纪元协同：延期必有纪元、纪元不空、过期纪元不得仍按可升、
        # 重发旧票正式集不得被追加、重发新票不得悬空。
        for r in conn.execute("SELECT DISTINCT 票号 FROM 回读延期"):
            票号 = r["票号"]
            if 纪元.延期数(conn, 票号) > 纪元.纪元数(conn, 票号):
                问题.append(f"延期无纪元票:{票号}")
        for e in conn.execute("SELECT * FROM 截止纪元票表"):
            if not e["纪元号"] or not e["新截止"] or not e["旧截止"]:
                问题.append(f"纪元票空:{e['编号']}")
                continue
            if e["重发票号"]:
                if not conn.execute(
                    "SELECT 1 FROM 下发票 WHERE 票号=?", (e["重发票号"],)
                ).fetchone():
                    问题.append(f"重发新票悬空:{e['重发票号']}")
                if 纪元.旧票正式增量(conn, e) != 0:
                    问题.append(f"重发旧票正式集被追加:{e['票号']}")
            if e["状态"] == "生效" and 纪元.纪元过期(e, 现在):
                票 = conn.execute(
                    "SELECT 状态 FROM 下发票 WHERE 票号=?", (e["票号"],)
                ).fetchone()
                if 票 and 票["状态"] == "已下发":
                    问题.append(f"纪元过期仍按可升:{e['票号']}")

        通过 = 1 if not 问题 else 0
        说明 = "齐" if 通过 else "; ".join(问题)
        conn.execute(
            """INSERT INTO 轨贯验(时刻, 版本数, 下发数, 回读数, 命运数, 是否通过, 说明)
               VALUES (?,?,?,?,?,?,?)""",
            (此刻(), 版本数, 下发数, 回读数, 命运数, 通过, 说明),
        )
        conn.commit()
        return {
            "是否通过": bool(通过),
            "版本数": 版本数,
            "下发数": 下发数,
            "回读数": 回读数,
            "命运数": 命运数,
            "纪元数": conn.execute("SELECT COUNT(*) FROM 截止纪元票表").fetchone()[0],
            "说明": 说明,
        }
    finally:
        conn.close()
