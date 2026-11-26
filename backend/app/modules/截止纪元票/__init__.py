"""截止纪元票：书面延期的纪元账与重发链。

一次书面延期 = 一条 回读延期 + 一条 截止纪元票，同票同事务（禁止延期成功而纪元票空）。
纪元票记载：票号、纪元号、旧截止、新截止、重发票号、口径、旧票确认基线。

两口径（票面无口径时取站规「纪元口径」，默认直延），落库后全程一致：

- 直延：旧票保持已下发，有效截止物化为新截止；持未过期纪元票可把确认记入
  原票正式窗并保持可升，不强制新票。旧票正式增量可 > 0。
- 重发：同事务作废旧下发并开新已下发票（重发票号，回读截止 = 新截止）；
  迟到确认一律记入新票，旧票正式确认集冻结不得再增（增量恒 0）。

过期纪元不得再收确认、不得晋升；纪元过期仍按可升即 valid=False。
无纪元票的迟到确认（票已过有效截止）一律失败闭，不得改可升。
"""

from datetime import datetime, timezone

口径集合 = ("直延", "重发")
生效状态 = ("生效", "被续")


def 此刻() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def 表名() -> str:
    return "截止纪元票表"


def 校验口径(口径: str) -> str:
    if 口径 not in 口径集合:
        raise ValueError(f"未知纪元口径:{口径}")
    return 口径


def 最新纪元(conn, 票号: str):
    """该票作为「旧下发」开出的最新纪元票。"""
    return conn.execute(
        "SELECT * FROM 截止纪元票表 WHERE 票号=? ORDER BY 编号 DESC LIMIT 1", (票号,)
    ).fetchone()


def 纪元By新票(conn, 新票号: str):
    """该票作为「重发新票」承接的纪元票。"""
    return conn.execute(
        "SELECT * FROM 截止纪元票表 WHERE 重发票号=? ORDER BY 编号 DESC LIMIT 1",
        (新票号,),
    ).fetchone()


def 纪元For票(conn, 票号: str):
    """票对应的纪元：优先自己开出的，其次承接的重发纪元。"""
    return 最新纪元(conn, 票号) or 纪元By新票(conn, 票号)


def 纪元数(conn, 票号: str) -> int:
    return conn.execute(
        "SELECT COUNT(*) AS c FROM 截止纪元票表 WHERE 票号=?", (票号,)
    ).fetchone()["c"]


def 延期数(conn, 票号: str) -> int:
    return conn.execute(
        "SELECT COUNT(*) AS c FROM 回读延期 WHERE 票号=?", (票号,)
    ).fetchone()["c"]


def 正式确认数(conn, 票号: str) -> int:
    return conn.execute(
        "SELECT COUNT(*) AS c FROM 回读证 WHERE 票号=? AND 结果='确认'", (票号,)
    ).fetchone()["c"]


def 旧票正式增量(conn, 纪元) -> int:
    if not 纪元:
        return 0
    基线 = int(纪元["旧票确认基线"] or 0)
    return max(0, 正式确认数(conn, 纪元["票号"]) - 基线)


def 开纪元(
    conn,
    *,
    票号: str,
    旧截止: str,
    新截止: str,
    口径: str,
    重发票号: str = "",
    旧票确认基线: int = 0,
    说明: str = "",
    现在: str = "",
) -> str:
    """同事务写入纪元票，返回纪元号。失败即整体回滚（延期不会留下空纪元）。"""
    校验口径(口径)
    if not 票号 or not 新截止:
        raise ValueError("纪元票缺票号或新截止")
    序号 = 纪元数(conn, 票号) + 1
    纪元号 = f"纪-{票号}-{序号}"
    conn.execute(
        """INSERT INTO 截止纪元票表
           (票号, 纪元号, 旧截止, 新截止, 重发票号, 口径, 旧票确认基线, 状态, 时刻, 说明)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (
            票号,
            纪元号,
            旧截止,
            新截止,
            重发票号,
            口径,
            int(旧票确认基线),
            "生效",
            现在 or 此刻(),
            说明,
        ),
    )
    return 纪元号


def 续纪元(conn, 票号: str) -> None:
    """同一窗口再延期如下一段：该票既有生效纪元置「被续」，避免两个生效窗并存。

    既含本票作为旧下发开出的纪元，也含本票作为重发新票承接的纪元——
    重发新票再延期/再重发时，承接它的上一段窗口同样结束。
    """
    conn.execute(
        """UPDATE 截止纪元票表 SET 状态='被续'
           WHERE 状态='生效' AND (票号=? OR 重发票号=?)""",
        (票号, 票号),
    )


def 结清纪元(conn, 票号: str, 状态: str = "结清") -> int:
    """按票关闭相关纪元（晋升=结清 / 回滚失效=作废 / 扫描=过期）。"""
    cur = conn.execute(
        "UPDATE 截止纪元票表 SET 状态=? WHERE 状态='生效' AND (票号=? OR 重发票号=?)",
        (状态, 票号, 票号),
    )
    return cur.rowcount


def 纪元过期(纪元, 现在: str) -> bool:
    if not 纪元:
        return False
    return bool(纪元["新截止"]) and 现在 > 纪元["新截止"]


def 校回读(conn, 票号: str, 现在: str):
    """回读写闸：返回 (纪元行, 拒绝原因, 重发承接票号)。

    - 有延期却无纪元 → 半截，失败闭；
    - 纪元非生效或已过期 → 失败闭（禁止纪元过期仍按可升收确认）；
    - 纪元已重发作废本票 → 失败闭并把承接票号带出，确认只记入新票。
    """
    延 = 延期数(conn, 票号)
    纪 = 纪元数(conn, 票号)
    if 延 > 纪:
        return None, "延期无纪元票（半截），拒绝收确认", ""
    E = 最新纪元(conn, 票号)
    if E:
        if E["状态"] == "被续" and E["重发票号"]:
            # 本段窗口已被下一段接续：迟到确认顺链走到最新承接票
            return E, f"纪元已接续，确认须记入:{E['重发票号']}", E["重发票号"]
        if E["状态"] != "生效":
            return E, f"纪元不可收确认:{E['状态']}", ""
        if 纪元过期(E, 现在):
            return E, f"纪元已过期:{E['纪元号']} 新截止:{E['新截止']}", ""
        if E["重发票号"]:
            return E, f"纪元已重发作废旧票，确认须记入:{E['重发票号']}", E["重发票号"]
    return E, "", ""


def 选重发承接(conn, 票号: str, 现在: str):
    """旧票被纪元重发作废后，确认应改记到新票。返回 (新票号, 纪元, 原因)。"""
    E = 最新纪元(conn, 票号)
    if not E or not E["重发票号"]:
        return "", E, f"纪元无重发承接:{票号}"
    if E["状态"] != "生效":
        return "", E, f"纪元不可承接:{E['状态']}"
    if 纪元过期(E, 现在):
        return "", E, f"纪元已过期:{E['纪元号']}"
    新 = conn.execute("SELECT * FROM 下发票 WHERE 票号=?", (E["重发票号"],)).fetchone()
    if not 新:
        return "", E, f"纪元重发新票不存在:{E['重发票号']}"
    if 新["状态"] != "已下发":
        return "", E, f"重发新票状态不可回读:{新['状态']}"
    return E["重发票号"], E, ""


def 校验重发承接(conn, 票号: str, 现在: str):
    """重发新票自身的回读写闸：纪元须生效且未过期。

    新票若已开出自己的纪元（再次延期 / 再重发），它的窗口以自己那条为准，
    不再受旧票承接纪元约束。
    """
    if 最新纪元(conn, 票号):
        return None, ""
    E = 纪元By新票(conn, 票号)
    if not E:
        return None, ""
    if E["状态"] != "生效":
        return E, f"纪元不可收确认:{E['状态']}"
    if 纪元过期(E, 现在):
        return E, f"纪元已过期:{E['纪元号']} 新截止:{E['新截止']}"
    return E, ""


def 校晋升(conn, 票号: str, 现在: str, 票态: str = "已下发") -> list:
    """晋升闸的纪元核对：返回问题列表（空 = 纪元侧放行）。

    只对仍在途的已下发票核纪元状态；已晋升/已回滚/已重发/收口票的纪元
    已结清，不再拿「纪元非生效」去判它账实不符。
    """
    问题 = []
    延 = 延期数(conn, 票号)
    纪 = 纪元数(conn, 票号)
    if 延 > 纪:
        问题.append("延期无纪元票（半截）")
    E = 纪元For票(conn, 票号)
    if E:
        if 票态 == "已下发":
            if E["状态"] != "生效":
                问题.append(f"纪元非生效:{E['纪元号']}")
            elif 纪元过期(E, 现在):
                问题.append(f"纪元过期仍按可升:{E['纪元号']}")
        if E["重发票号"] and E["重发票号"] == 票号:
            # 重发新票自身晋升：要求旧票正式确认集未被追加
            if 旧票正式增量(conn, E) != 0:
                问题.append(f"重发旧票正式集被追加:{E['票号']}")
        elif E["重发票号"]:
            t = conn.execute(
                "SELECT 状态 FROM 下发票 WHERE 票号=?", (E["票号"],)
            ).fetchone()
            if t and t["状态"] not in ("已重发",):
                问题.append(f"旧票未作废却立纪元:{E['票号']}")
    return 问题


def 核证纪元(conn, 票号: str) -> dict:
    """只读核证：纪元号、旧票正式增量、重发新票号、valid。"""
    现在 = 此刻()
    t = conn.execute("SELECT * FROM 下发票 WHERE 票号=?", (票号,)).fetchone()
    E = 纪元For票(conn, 票号)
    延 = 延期数(conn, 票号)
    纪 = 纪元数(conn, 票号)
    增量 = 旧票正式增量(conn, E) if E else 0
    问题 = []
    if not t:
        问题.append(f"下发票不存在:{票号}")
    if 延 > 纪:
        问题.append("延期无纪元票（半截）")
    if not E:
        return {
            "票号": 票号,
            "纪元号": "",
            "旧截止": "",
            "新截止": "",
            "新票号": "",
            "重发票号": "",
            "口径": "",
            "旧票正式增量": 0,
            "纪元态": "",
            "过期": False,
            "valid": not 问题,
            "说明": "；".join(问题) if 问题 else "无纪元票",
        }
    if not E["纪元号"] or not E["新截止"]:
        问题.append(f"纪元票空:{E['编号']}")
    重发新票 = None
    if E["重发票号"]:
        重发新票 = conn.execute(
            "SELECT 票号, 状态, 回读截止, 有效截止 FROM 下发票 WHERE 票号=?",
            (E["重发票号"],),
        ).fetchone()
        if not 重发新票:
            问题.append(f"重发新票悬空:{E['重发票号']}")
        elif 增量 != 0:
            问题.append(f"旧票正式增量越界:{增量}")
    elif 增量 < 0:
        问题.append("旧票正式增量为负")
    if E["状态"] == "生效" and 纪元过期(E, 现在):
        问题.append(f"纪元过期仍生效:{E['纪元号']}")
    过期 = 纪元过期(E, 现在) or E["状态"] in ("过期", "作废")
    是承接票 = bool(E["重发票号"]) and E["重发票号"] == 票号
    新票号 = "" if 是承接票 else E["重发票号"]
    return {
        "票号": 票号,
        "纪元号": E["纪元号"],
        "旧截止": E["旧截止"],
        "新截止": E["新截止"],
        "新票号": 新票号,
        "重发票号": 新票号,
        "承接旧票号": E["票号"] if 是承接票 else "",
        "口径": E["口径"],
        "旧票正式增量": 增量,
        "纪元态": E["状态"],
        "过期": 过期,
        "新票态": (重发新票["状态"] if 重发新票 else ""),
        "valid": not 问题,
        "说明": "；".join(问题) if 问题 else "齐",
    }


def 纪元清单(conn, 票号: str = "") -> list:
    if 票号:
        # 沿重发链双向展开：本票开出的纪元 + 本票承接的纪元，再带出同链相邻票的纪元
        链 = {票号}
        for _ in range(8):
            增 = set()
            for 键 in 链:
                for r in conn.execute(
                    "SELECT 票号, 重发票号 FROM 截止纪元票表 WHERE 票号=? OR 重发票号=?",
                    (键, 键),
                ):
                    增.add(r["票号"])
                    if r["重发票号"]:
                        增.add(r["重发票号"])
            if 增 <= 链:
                break
            链 |= 增
        占位 = ",".join("?" * len(链))
        rows = conn.execute(
            f"""SELECT * FROM 截止纪元票表
                WHERE 票号 IN ({占位}) OR 重发票号 IN ({占位})
                ORDER BY 编号 DESC""",
            (*链, *链),
        )
    else:
        rows = conn.execute(
            "SELECT * FROM 截止纪元票表 ORDER BY 编号 DESC LIMIT 100"
        )
    out = []
    for r in rows:
        d = dict(r)
        d["新票号"] = d["重发票号"]
        d["旧票正式增量"] = 旧票正式增量(conn, r)
        d["过期"] = 纪元过期(r, 此刻()) or r["状态"] in ("过期", "作废", "结清")
        d["valid"] = bool(
            d["纪元号"]
            and d["新截止"]
            and not (r["状态"] == "生效" and d["过期"])
            and (not r["重发票号"] or d["旧票正式增量"] == 0)
            and (
                not r["重发票号"]
                or conn.execute(
                    "SELECT 1 FROM 下发票 WHERE 票号=?", (r["重发票号"],)
                ).fetchone()
            )
        )
        out.append(d)
    return out


def 查现场(conn, 键: str | None = None) -> dict:
    行 = 纪元清单(conn, 键 or "")
    if 键:
        行 = [r for r in 行 if 键 in str(r.values())]
    return {
        "证明": 行,
        "纪元数": len(行),
        "valid": all(r["valid"] for r in 行) if 行 else True,
        "nn": "19",
        "kind": "deadline-epoch",
    }


def 巡检包(payload: dict | None = None) -> dict:
    base = {
        "kind": "deadline-epoch",
        "nn": "19",
        "口径": list(口径集合),
        "linked": True,
        "enforce": True,
    }
    if payload:
        base.update(payload)
    return base


def 现场摘要() -> dict:
    return {
        "nn": "19",
        "mod": "截止纪元票",
        "table": "截止纪元票表",
        "口径": list(口径集合),
    }
