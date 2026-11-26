from datetime import datetime, timedelta, timezone

from app.db import 连接

建表 = """
CREATE TABLE IF NOT EXISTS 截止纪元票表 (
  编号 INTEGER PRIMARY KEY AUTOINCREMENT,
  票号 TEXT NOT NULL,
  纪元号 TEXT NOT NULL DEFAULT '',
  旧截止 TEXT NOT NULL DEFAULT '',
  新截止 TEXT NOT NULL DEFAULT '',
  重发票号 TEXT NOT NULL DEFAULT '',
  口径 TEXT NOT NULL DEFAULT '直延',
  旧票确认基线 INTEGER NOT NULL DEFAULT 0,
  状态 TEXT NOT NULL DEFAULT '生效',
  时刻 TEXT NOT NULL DEFAULT '',
  载荷 TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS 站规 (
  键 TEXT PRIMARY KEY,
  值 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS 开关版本 (
  版本键 TEXT PRIMARY KEY,
  开关键 TEXT NOT NULL,
  版本号 INTEGER NOT NULL,
  载荷 TEXT NOT NULL DEFAULT '{}',
  状态 TEXT NOT NULL DEFAULT '已入轨',
  入轨时 TEXT NOT NULL,
  说明 TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS 分桶规 (
  桶键 TEXT PRIMARY KEY,
  开关键 TEXT NOT NULL,
  桶类型 TEXT NOT NULL,
  规则 TEXT NOT NULL DEFAULT '{}',
  状态 TEXT NOT NULL DEFAULT '生效',
  更新时 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS 下发票 (
  票号 TEXT PRIMARY KEY,
  开关键 TEXT NOT NULL,
  版本键 TEXT NOT NULL,
  桶键 TEXT NOT NULL,
  状态 TEXT NOT NULL DEFAULT '待下发',
  下发时 TEXT NOT NULL DEFAULT '',
  世代 INTEGER NOT NULL DEFAULT 1,
  说明 TEXT NOT NULL DEFAULT '',
  回读截止 TEXT NOT NULL DEFAULT '',
  有效截止 TEXT NOT NULL DEFAULT '',
  边缘名册 TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS 回读证 (
  证号 TEXT PRIMARY KEY,
  票号 TEXT NOT NULL,
  边缘键 TEXT NOT NULL,
  所见版本键 TEXT NOT NULL DEFAULT '',
  结果 TEXT NOT NULL,
  回读时 TEXT NOT NULL,
  说明 TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS 回读延期 (
  编号 INTEGER PRIMARY KEY AUTOINCREMENT,
  票号 TEXT NOT NULL,
  延期截止 TEXT NOT NULL,
  记时 TEXT NOT NULL,
  说明 TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS 命运账 (
  编号 INTEGER PRIMARY KEY AUTOINCREMENT,
  对象类型 TEXT NOT NULL,
  对象键 TEXT NOT NULL,
  命运 TEXT NOT NULL,
  时刻 TEXT NOT NULL,
  说明 TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS 装载批次 (
  编号 TEXT PRIMARY KEY,
  时刻 TEXT NOT NULL,
  报告 TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS 轨贯验 (
  编号 INTEGER PRIMARY KEY AUTOINCREMENT,
  时刻 TEXT NOT NULL,
  版本数 INTEGER NOT NULL,
  下发数 INTEGER NOT NULL,
  回读数 INTEGER NOT NULL,
  命运数 INTEGER NOT NULL,
  是否通过 INTEGER NOT NULL,
  说明 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS 空桩 (
  名 TEXT PRIMARY KEY,
  状态 TEXT NOT NULL DEFAULT '空桩'
);
"""

默认站规 = {
    "站名": "灰度轨",
    "领域": "基础设施",
    "子方向": "中间件",
    "默认灰度比": "10",
    "回读齐套策略": "全边缘确认才可晋升",
    "回读截止秒": "86400",
    "最大延期次数": "1",
    "纪元口径": "直延",
    "骨架": "开关版本入轨→分桶灰度下发→回读确认→失效/回滚互证",
}


def 此刻() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _迁移下发票(conn) -> None:
    """老库补列：回读计划截止字段 + 边缘名册；已下发票回填截止，禁止无截止挂着。"""
    已有 = {r["name"] for r in conn.execute("PRAGMA table_info(下发票)")}
    if "回读截止" not in 已有:
        conn.execute("ALTER TABLE 下发票 ADD COLUMN 回读截止 TEXT NOT NULL DEFAULT ''")
    if "有效截止" not in 已有:
        conn.execute("ALTER TABLE 下发票 ADD COLUMN 有效截止 TEXT NOT NULL DEFAULT ''")
    if "边缘名册" not in 已有:
        conn.execute("ALTER TABLE 下发票 ADD COLUMN 边缘名册 TEXT NOT NULL DEFAULT '[]'")
    秒 = int(默认站规["回读截止秒"])
    for r in conn.execute(
        "SELECT 票号, 下发时 FROM 下发票 WHERE 回读截止='' AND 下发时!=''"
    ).fetchall():
        try:
            止 = datetime.strptime(r["下发时"], "%Y-%m-%dT%H:%M:%SZ").replace(
                tzinfo=timezone.utc
            ) + timedelta(seconds=秒)
            止s = 止.strftime("%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            continue
        conn.execute(
            "UPDATE 下发票 SET 回读截止=?, 有效截止=? WHERE 票号=?", (止s, 止s, r["票号"])
        )
    conn.execute("UPDATE 下发票 SET 有效截止=回读截止 WHERE 有效截止='' AND 回读截止!=''")


def _迁移纪元票(conn) -> None:
    """老库补列 + 为存量延期回填纪元票。

    上一版只有 `回读延期` 没有纪元账；升级后这些延期若无纪元票即被判半截。
    以「直延」口径按延期先后回填：旧截止取前一段有效截止，新截止取该延期截止，
    旧票确认基线取当下正式确认数。只对完全没有纪元的票回填，幂等。
    """
    已有 = {r["name"] for r in conn.execute("PRAGMA table_info(截止纪元票表)")}
    补 = [
        ("纪元号", "TEXT NOT NULL DEFAULT ''"),
        ("旧截止", "TEXT NOT NULL DEFAULT ''"),
        ("新截止", "TEXT NOT NULL DEFAULT ''"),
        ("重发票号", "TEXT NOT NULL DEFAULT ''"),
        ("口径", "TEXT NOT NULL DEFAULT '直延'"),
        ("旧票确认基线", "INTEGER NOT NULL DEFAULT 0"),
        ("状态", "TEXT NOT NULL DEFAULT '生效'"),
        ("时刻", "TEXT NOT NULL DEFAULT ''"),
        ("载荷", "TEXT NOT NULL DEFAULT '{}'"),
        ("说明", "TEXT NOT NULL DEFAULT ''"),
    ]
    for 列, 型 in 补:
        if 列 not in 已有:
            conn.execute(f"ALTER TABLE 截止纪元票表 ADD COLUMN {列} {型}")

    口径 = (conn.execute("SELECT 值 FROM 站规 WHERE 键='纪元口径'").fetchone() or ["直延"])[0]
    if 口径 not in ("直延", "重发"):
        口径 = "直延"
    for r in conn.execute(
        """SELECT DISTINCT 回读延期.票号 FROM 回读延期
           WHERE NOT EXISTS (SELECT 1 FROM 截止纪元票表 WHERE 截止纪元票表.票号=回读延期.票号)"""
    ).fetchall():
        票号 = r["票号"]
        票 = conn.execute("SELECT * FROM 下发票 WHERE 票号=?", (票号,)).fetchone()
        if not 票:
            continue
        基线 = conn.execute(
            "SELECT COUNT(*) FROM 回读证 WHERE 票号=? AND 结果='确认'", (票号,)
        ).fetchone()[0]
        截止段 = 票["回读截止"] or ""
        延们 = conn.execute(
            "SELECT 延期截止, 记时 FROM 回读延期 WHERE 票号=? ORDER BY 编号", (票号,)
        ).fetchall()
        现在 = 此刻()
        for i, 延 in enumerate(延们):
            新截止 = 延["延期截止"] or ""
            if not 新截止:
                continue
            末段 = i == len(延们) - 1
            状态 = "生效"
            if not 末段:
                状态 = "被续"
            elif 票["状态"] != "已下发" or (新截止 and 现在 > 新截止):
                状态 = "过期"
            序号 = i + 1
            conn.execute(
                """INSERT INTO 截止纪元票表
                   (票号, 纪元号, 旧截止, 新截止, 重发票号, 口径, 旧票确认基线, 状态, 时刻, 说明)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (
                    票号,
                    f"纪-{票号}-{序号}",
                    截止段,
                    新截止,
                    "",
                    口径,
                    基线,
                    状态,
                    延["记时"] or 现在,
                    "升级回填：存量延期补纪元票",
                ),
            )
            截止段 = 新截止

    # 回填后把有效截止物化到最新延期截止，避免升级瞬间出现「假已下发可升」
    conn.execute(
        """UPDATE 下发票 SET 有效截止 = (
             SELECT MAX(延期截止) FROM 回读延期 WHERE 回读延期.票号 = 下发票.票号
           )
           WHERE 状态='已下发'
             AND EXISTS (SELECT 1 FROM 回读延期 WHERE 回读延期.票号 = 下发票.票号)
             AND 有效截止 < (
             SELECT MAX(延期截止) FROM 回读延期 WHERE 回读延期.票号 = 下发票.票号
           )"""
    )


def 初始化库() -> None:
    conn = 连接()
    conn.executescript(建表)
    _迁移下发票(conn)
    _迁移纪元票(conn)
    for k, v in 默认站规.items():
        conn.execute("INSERT OR IGNORE INTO 站规(键, 值) VALUES (?, ?)", (k, v))
    for name in [
        "分桶比例冲突", "名单与百分比互斥", "回读超时旁置", "半截下发回滚",
        "双版本同键并发", "回读偏差拒升全量", "环境桶隔离", "失效后幽灵回读",
        "下发票幂等键", "回滚窗互斥", "变体载荷契约", "边缘时钟漂移",
        "分桶重切", "全量晋升闸", "影子轨对照", "配置世代戳",
        "回读仲裁策略", "失效写闸", "跨环境串扰", "轨贯验三联",
    ]:
        conn.execute(
            "INSERT OR IGNORE INTO 空桩(名, 状态) VALUES (?, '空桩')", (name,)
        )
    
    conn.execute(
        "INSERT OR IGNORE INTO 空桩(名, 状态) VALUES (?, '已落地')", ("回读截止收口",)
    )
    conn.execute(
        "INSERT OR IGNORE INTO 空桩(名, 状态) VALUES (?, '已落地')", ("截止纪元票",)
    )
    conn.commit()
    conn.close()
