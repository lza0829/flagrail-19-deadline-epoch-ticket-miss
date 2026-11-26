"""截止纪元票：延期必须有纪元、迟到确认按纪元消化、两口径分叉、抢锁失败闭。

剧本：
- 纪元分叉夹具：甲直延（旧票正式增量可 > 0、无强制新票）；
  乙重发（旧票正式增量恒 0、新生已下发票可读）。
- 无纪元票夹具：迟到确认两端皆拒，不得抬旧票正式、不得改可升。
- 纪元过期：核证 valid=False，晋升拒绝，贯验点名。
- 抢锁夹具独立：延期与迟到确认并发，失败闭——不得无纪元却抬旧票正式。
"""

import threading

import pytest
from fastapi.testclient import TestClient

from app.db import 连接
from app.main import app
from app.services import 下发, 回读, 截止, 贯验

甲 = "票-纪元甲-checkout.new_tax@4-gray20"
乙 = "票-纪元乙-checkout.new_tax@4-gray20"
乙新 = "票-纪元乙-重发1"
无纪 = "票-无纪-checkout.new_tax@4-gray20"


@pytest.fixture()
def 台():
    with TestClient(app) as c:
        yield c


def 装(台, 名):
    r = 台.post("/api/装载/夹具", params={"名": 名})
    assert r.status_code == 200, r.text
    return r.json()["报告"]


def 查询(sql, args=()):
    conn = 连接()
    try:
        return [dict(r) for r in conn.execute(sql, args).fetchall()]
    finally:
        conn.close()


def 票行(票号):
    行 = 查询("SELECT * FROM 下发票 WHERE 票号=?", (票号,))
    return 行[0] if 行 else None


def 纪元行(票号):
    行 = 查询("SELECT * FROM 截止纪元票表 WHERE 票号=? ORDER BY 编号 DESC", (票号,))
    return 行[0] if 行 else None


def 纪元数(票号):
    return 查询("SELECT COUNT(*) AS c FROM 截止纪元票表 WHERE 票号=?", (票号,))[0]["c"]


def 延期数(票号):
    return 查询("SELECT COUNT(*) AS c FROM 回读延期 WHERE 票号=?", (票号,))[0]["c"]


def 正式确认(票号):
    return 查询(
        "SELECT 边缘键 FROM 回读证 WHERE 票号=? AND 结果='确认' ORDER BY 边缘键", (票号,)
    )


def 核纪元(台, 票号):
    r = 台.get("/api/核证/截止纪元", params={"票号": 票号})
    assert r.status_code == 200, r.text
    return r.json()


def test_纪元分叉_甲直延旧票增量_乙重发新票可读(台):
    报 = 装(台, "纪元分叉样例")

    # 每次书面延期都同票开纪元票（禁止延期成功而纪元票空）
    for 延 in 报["延期"]:
        assert 延["纪元号"], 延
        assert 纪元数(延["票号"]) == 延期数(延["票号"]) >= 1

    # 甲：直延——旧票正式增量可增，且无强制新票
    甲纪 = 核纪元(台, 甲)
    assert 甲纪["纪元号"] == 报["延期"][0]["纪元号"]
    assert 甲纪["口径"] == "直延"
    assert 甲纪["旧票正式增量"] == 1
    assert 甲纪["新票号"] == "" and 甲纪["重发票号"] == ""
    assert 甲纪["valid"] is True
    assert 票行(甲)["状态"] == "已下发"
    assert [r["边缘键"] for r in 正式确认(甲)] == ["edge-a", "edge-b"]
    assert 票行("票-纪元甲-checkout.new_tax@4-gray20-重发1") is None

    # 乙：重发——旧票正式不增，新生已下发票可读，迟到确认落新票
    乙纪 = 核纪元(台, 乙)
    assert 乙纪["口径"] == "重发"
    assert 乙纪["旧票正式增量"] == 0
    assert 乙纪["新票号"] == 乙新
    assert 乙纪["valid"] is True
    assert 票行(乙)["状态"] == "已重发"
    assert [r["边缘键"] for r in 正式确认(乙)] == ["edge-c"]  # 旧票正式集冻结
    新行 = 票行(乙新)
    assert 新行["状态"] == "已下发" and 新行["回读截止"] == "2099-01-03T00:00:00Z"
    assert [r["边缘键"] for r in 正式确认(乙新)] == ["edge-d"]

    # 迟到写入回执同屏给纪元号 + 重发新票号
    迟到 = {x["边缘键"]: x for x in 报["迟到"]}
    assert 迟到["edge-b"]["纪元号"] == 甲纪["纪元号"]
    assert 迟到["edge-d"]["重发票号"] == 乙新
    assert 迟到["edge-d"]["承接自"] == 乙

    # 直延旧票可晋升（纪元结清）；重发旧票必须走新票，旧票不得晋升
    r = 台.post("/api/晋升", json={"票号": 甲})
    assert r.status_code == 200 and r.json()["状态"] == "已晋升"
    r = 台.post("/api/晋升", json={"票号": 乙})
    assert r.status_code == 400

    # 下发票页要显示的纪元号 / 重发新票号字段都在
    行 = {x["票号"]: x for x in 台.get("/api/下发票").json()}
    assert 行[甲]["纪元号"] == 甲纪["纪元号"]
    assert 行[乙]["重发票号"] == 乙新
    assert 行[乙新]["纪元号"] == 乙纪["纪元号"]
    assert 行[乙新]["承接旧票号"] == 乙

    g = 台.post("/api/贯验").json()
    assert g["是否通过"] is True, g["说明"]


def test_无纪元票_迟到两端皆拒不得改可升(台):
    报 = 装(台, "纪元无票样例")
    迟 = 报["迟到"][0]
    assert 迟["结果"] == "拒绝"

    # 扫描前：票仍已下发但已过截止，回读写侧与晋升闸两端皆拒
    下发.下一票(
        {
            "票号": "票-无纪未扫",
            "版本键": "checkout.new_tax@4",
            "桶键": "checkout.new_tax-gray20",
            "回读截止": "2099-06-01T00:00:00Z",
            "边缘名册": ["edge-m", "edge-n"],
        }
    )
    截止.拨截止(["票-无纪未扫"], "2020-01-01T00:00:00Z")
    r = 台.post("/api/回读", json={"票号": "票-无纪未扫", "边缘键": "edge-m"})
    assert r.status_code == 400
    r = 台.post("/api/晋升", json={"票号": "票-无纪未扫"})
    assert r.status_code == 400
    assert 票行("票-无纪未扫")["状态"] == "已下发"  # 未被无纪元确认抬动
    assert 正式确认("票-无纪未扫") == []
    assert 纪元数("票-无纪未扫") == 0

    assert 票行(无纪)["状态"] == "超时收口"
    assert 正式确认(无纪) == [{"边缘键": "edge-a"}]  # 旧票正式未增
    assert 纪元数(无纪) == 0 and 延期数(无纪) == 0

    证 = 台.get("/api/截止核证", params={"票号": 无纪}).json()
    assert 证["可否晋升"] is False and 证["票态"] == "超时收口"
    assert 证["纪元号"] == ""

    纪 = 核纪元(台, 无纪)
    assert 纪["valid"] is True and 纪["纪元号"] == ""  # 无纪元不是错，只是无票

    # 再灌一次仍拒（收口不可复活），晋升亦拒
    r = 台.post("/api/回读", json={"票号": 无纪, "边缘键": "edge-b"})
    assert r.status_code == 400
    r = 台.post("/api/晋升", json={"票号": 无纪})
    assert r.status_code == 400
    assert 正式确认(无纪) == [{"边缘键": "edge-a"}]
    assert 正式确认("票-无纪未扫") == []

    # 未扫那张仍在期外挂着 → 贯验必须点名，跑扫描后复齐
    g = 台.post("/api/贯验").json()
    assert g["是否通过"] is False and "假已下发可升:票-无纪未扫" in g["说明"]
    r = 台.post("/api/截止扫描")
    assert "票-无纪未扫" in r.json()["收口"]
    assert 票行("票-无纪未扫")["状态"] == "超时收口"
    g = 台.post("/api/贯验").json()
    assert g["是否通过"] is True, g["说明"]


def test_延期无纪元_半截被核证与贯验点名(台):
    装(台, "纪元无票样例")
    # 人为造成半截：直接塞一条延期但不开纪元票
    conn = 连接()
    try:
        conn.execute(
            "UPDATE 下发票 SET 状态='已下发', 有效截止='2099-01-01T00:00:00Z' WHERE 票号=?",
            (无纪,),
        )
        conn.execute(
            "INSERT INTO 回读延期(票号, 延期截止, 记时, 说明) VALUES (?,?,?,?)",
            (无纪, "2099-02-01T00:00:00Z", "2026-01-01T00:00:00Z", "半截延期"),
        )
        conn.commit()
    finally:
        conn.close()

    纪 = 核纪元(台, 无纪)
    assert 纪["valid"] is False and "延期无纪元票" in 纪["说明"]

    证 = 台.get("/api/截止核证", params={"票号": 无纪}).json()
    assert 证["valid"] is False and 证["可否晋升"] is False

    # 回读写闸失败闭：半截延期不得收确认抬高票
    r = 台.post("/api/回读", json={"票号": 无纪, "边缘键": "edge-b"})
    assert r.status_code == 400 and "延期无纪元票" in r.json()["detail"]
    assert 正式确认(无纪) == [{"边缘键": "edge-a"}]

    g = 台.post("/api/贯验").json()
    assert g["是否通过"] is False and "延期无纪元票" in g["说明"]

    # 补开纪元票后复检转齐
    conn = 连接()
    try:
        from app.modules import 截止纪元票 as 纪元

        with conn:
            纪元.开纪元(
                conn,
                票号=无纪,
                旧截止="2020-01-01T00:00:00Z",
                新截止="2099-02-01T00:00:00Z",
                口径="直延",
                旧票确认基线=1,
            )
    finally:
        conn.close()
    assert 核纪元(台, 无纪)["valid"] is True


def test_重发链_再延期与旧票迟到追新票(台):
    """重发新票自身再重发：旧票迟到仍追到链尾新票；旧链纪元置被续，不得双生效窗。"""
    装(台, "纪元分叉样例")
    乙2 = "票-纪元乙-重发2"
    截止.拨截止([乙新], "2020-01-01T00:00:00Z")
    r = 台.post(
        "/api/回读延期",
        json={
            "票号": 乙新,
            "延期截止": "2099-08-01T00:00:00Z",
            "口径": "重发",
            "重发票号": 乙2,
        },
    )
    assert r.status_code == 200, r.text
    新纪元 = r.json()["纪元号"]
    assert 新纪元

    链 = 台.get("/api/截止纪元", params={"票号": 乙}).json()
    by号 = {x["纪元号"]: x for x in 链}
    assert len(链) == 2
    assert by号[新纪元]["状态"] == "生效"
    assert [x["状态"] for x in 链 if x["纪元号"] != 新纪元] == ["被续"]

    # 旧票 / 中间票的迟到确认都追到链尾新票，旧票正式增量保持 0
    r = 台.post("/api/回读", json={"票号": 乙, "边缘键": "edge-c"})
    assert r.status_code == 200 and r.json()["票号"] == 乙2
    r = 台.post("/api/回读", json={"票号": 乙新, "边缘键": "edge-d"})
    assert r.status_code == 200 and r.json()["票号"] == 乙2
    assert [x["边缘键"] for x in 正式确认(乙)] == ["edge-c"]
    # 中间票在再重发时冻结在 1 笔（edge-d 是首段纪元时记入的），不得再增
    assert [x["边缘键"] for x in 正式确认(乙新)] == ["edge-d"]
    assert 核纪元(台, 乙新)["旧票正式增量"] == 0
    assert 核纪元(台, 乙2)["承接旧票号"] == 乙新
    assert 核纪元(台, 乙2)["valid"] is True
    assert 核纪元(台, 乙2)["旧票正式增量"] == 0

    # 旧票 / 中间票不可下发、不可晋升；链尾新票可走
    r = 台.post(
        "/api/下发",
        json={
            "票号": 乙,
            "版本键": "checkout.new_tax@4",
            "桶键": "checkout.new_tax-gray20",
        },
    )
    assert r.status_code == 400
    assert 台.post("/api/晋升", json={"票号": 乙}).status_code == 400
    assert 台.post("/api/晋升", json={"票号": 乙新}).status_code == 400
    g = 台.post("/api/贯验").json()
    assert g["是否通过"] is True, g["说明"]


def test_回滚与失效作废纪元_迟到必拒(台):
    """命运链协同：回滚 / 失效结清纪元，迟到确认不得借纪元复活。"""
    装(台, "纪元分叉样例")
    r = 台.post("/api/回滚", json={"票号": 甲})
    assert r.status_code == 200
    assert 纪元行(甲)["状态"] == "作废"
    assert 核纪元(台, 甲)["过期"] is True
    r = 台.post("/api/回读", json={"票号": 甲, "边缘键": "edge-b"})
    assert r.status_code == 400
    assert [x["边缘键"] for x in 正式确认(甲)] == ["edge-a", "edge-b"]  # 未增

    # 重发旧票不得直接被回滚（须针对重发新票）
    r = 台.post("/api/回滚", json={"票号": 乙})
    assert r.status_code == 400
    r = 台.post("/api/回滚", json={"票号": 乙新})
    assert r.status_code == 200
    assert 纪元行(乙)["状态"] == "作废"
    r = 台.post("/api/回读", json={"票号": 乙, "边缘键": "edge-c"})
    assert r.status_code == 400
    assert [x["边缘键"] for x in 正式确认(乙)] == ["edge-c"]

    g = 台.post("/api/贯验").json()
    assert g["是否通过"] is True, g["说明"]


def test_纪元过期_不得按可升收确认与晋升(台):
    装(台, "纪元无票样例")
    下发.下一票(
        {
            "票号": "票-过期纪",
            "版本键": "checkout.new_tax@4",
            "桶键": "checkout.new_tax-gray20",
            "回读截止": "2099-06-01T00:00:00Z",
            "边缘名册": ["edge-x", "edge-y"],
        }
    )
    截止.拨截止(["票-过期纪"], "2020-01-01T00:00:00Z")
    r = 台.post(
        "/api/回读延期",
        json={"票号": "票-过期纪", "延期截止": "2020-06-01T00:00:00Z"},
    )
    assert r.status_code == 200, r.text
    纪元号 = r.json()["纪元号"]
    assert 纪元号

    # 纪元已过期：核证不得按可升，晋升拒绝，贯验点名
    纪 = 核纪元(台, "票-过期纪")
    assert 纪["纪元号"] == 纪元号 and 纪["过期"] is True
    assert 纪["valid"] is False and "纪元过期仍生效" in 纪["说明"]

    证 = 台.get("/api/截止核证", params={"票号": "票-过期纪"}).json()
    assert 证["可否晋升"] is False and 证["valid"] is False

    r = 台.post(
        "/api/回读", json={"票号": "票-过期纪", "边缘键": "edge-x"}
    )
    assert r.status_code == 400
    assert 正式确认("票-过期纪") == []

    r = 台.post("/api/晋升", json={"票号": "票-过期纪"})
    assert r.status_code == 400
    g = 台.post("/api/贯验").json()
    assert g["是否通过"] is False and "纪元过期仍按可升" in g["说明"]

    # 扫描收口后纪元结清，账实复齐
    r = 台.post("/api/截止扫描")
    assert "票-过期纪" in r.json()["收口"]
    assert 纪元行("票-过期纪")["状态"] == "过期"
    g = 台.post("/api/贯验").json()
    assert g["是否通过"] is True, g["说明"]


def test_延期与迟到确认抢锁_失败闭(台):
    """独立抢锁夹具：延期与迟到确认并发，任何一种结果都不得无纪元抬旧票正式。"""
    装(台, "纪元无票样例")
    下发.下一票(
        {
            "票号": "票-抢锁",
            "版本键": "checkout.new_tax@4",
            "桶键": "checkout.new_tax-gray20",
            "回读截止": "2099-06-01T00:00:00Z",
            "边缘名册": ["edge-p", "edge-q"],
        }
    )
    # 基线：截止前的一笔正式确认
    回读.记回读({"票号": "票-抢锁", "边缘键": "edge-p"})
    # 再拨回过去，模拟截止已到
    截止.拨截止(["票-抢锁"], "2020-01-01T00:00:00Z")

    异常 = []
    结果 = []

    def 延():
        try:
            结果.append(("延期", 截止.写延期(
                {"票号": "票-抢锁", "延期截止": "2099-05-01T00:00:00Z"}
            )))
        except Exception as e:
            异常.append(("延期", str(e)))

    def 迟():
        try:
            结果.append(("回读", 回读.记回读({"票号": "票-抢锁", "边缘键": "edge-q"})))
        except Exception as e:
            异常.append(("回读", str(e)))

    线程 = [threading.Thread(target=延) for _ in range(2)] + [
        threading.Thread(target=迟) for _ in range(4)
    ]
    for t in 线程:
        t.start()
    for t in 线程:
        t.join()

    # 成功延期必带纪元；失败延期不得留延期行（失败闭，不留半截）
    延期成 = [x for k, x in 结果 if k == "延期"]
    延期行数 = 延期数("票-抢锁")
    assert 延期行数 == 纪元数("票-抢锁")
    if 延期成:
        assert 延期行数 >= 1
        for x in 延期成:
            assert x["纪元号"]
    else:
        assert 延期行数 == 0

    # 成功回读要么本来就在截止内（不可能），要么有纪元；绝不能无纪元抬正式
    回读成 = [x for k, x in 结果 if k == "回读"]
    if 回读成:
        assert 延期行数 >= 1
        for x in 回读成:
            assert x["纪元号"], x
    正式 = [r["边缘键"] for r in 正式确认("票-抢锁")]
    assert "edge-p" in 正式
    if not 回读成:
        assert 正式 == ["edge-p"]

    纪 = 核纪元(台, "票-抢锁")
    assert 纪["valid"] is True, 纪
    assert 纪["旧票正式增量"] == (1 if 回读成 else 0)

    g = 贯验.跑贯验()
    assert g["是否通过"] is True, g["说明"]
