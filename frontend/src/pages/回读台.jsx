import React, { useEffect, useState } from "react";
import { get, post, postFixture } from "../api.js";

export default function 回读台() {
  const [rows, setRows] = useState([]);
  const [票们, set票们] = useState([]);
  const [纪元们, set纪元们] = useState([]);
  const [讯, set讯] = useState("");
  const [证, set证] = useState(null);
  const [纪证, set纪证] = useState(null);
  const [延票, set延票] = useState("");
  const [延截止, set延截止] = useState("");
  const [延口径, set延口径] = useState("直延");
  const [延新票, set延新票] = useState("");
  const 刷 = async () => {
    const [a, b, e] = await Promise.all([
      get("/回读证"),
      get("/下发票"),
      get("/截止纪元"),
    ]);
    setRows(a);
    set票们(b);
    set纪元们(e);
  };
  useEffect(() => { 刷().catch((e) => set讯(String(e))); }, []);
  const 灌 = async (名, 话) => {
    try {
      const r = await postFixture(名);
      const 结果 = r?.报告?.结果 || r?.报告?.迟到;
      const 拒 = 结果 ? 结果.filter((x) => x.结果 === "拒绝").length : 0;
      await 刷();
      set讯(拒 ? `${话}（拒 ${拒} 笔）` : 话);
    } catch (e) { set讯(String(e)); }
  };
  const 扫 = async () => {
    try {
      const r = await post("/截止扫描");
      await 刷();
      set讯(`扫描毕：收口 ${r.收口.length} 票，物化延期 ${r.物化.length} 票，纪元过期 ${(r.纪元过期 || []).length} 条`);
    } catch (e) { set讯(String(e)); }
  };
  const 核 = async (票号) => {
    try {
      const [a, b] = await Promise.all([
        get(`/截止核证?票号=${encodeURIComponent(票号)}`),
        get(`/核证/截止纪元?票号=${encodeURIComponent(票号)}`),
      ]);
      set证(a);
      set纪证(b);
    } catch (e) { set讯(String(e)); }
  };
  const 徽章 = (s) =>
    s === "已下发" ? "信" : s === "已晋升" ? "通" : s === "已重发" ? "信" : "败";
  const 纪元徽 = (s) => (s === "生效" ? "通" : s === "被续" ? "信" : "败");
  const 提请延期 = async () => {
    if (!延票 || !延截止) { set讯("延期需票号与延期截止"); return; }
    try {
      const r = await post("/回读延期", {
        票号: 延票,
        延期截止: 延截止,
        口径: 延口径,
        重发票号: 延口径 === "重发" ? 延新票 : "",
      });
      await 刷();
      set讯(
        `已书面延期 ${r.票号} → ${r.延期截止} · 纪元号 ${r.纪元号}` +
          (r.重发票号 ? ` · 重发新票 ${r.重发票号}` : "")
      );
    } catch (e) { set讯(String(e)); }
  };
  return (
    <div>
      <h1 className="题">回读台</h1>
      <p className="述">
        边缘对下发票的确认。所见版本与票面不一致 → 记「偏差」；过有效截止的迟到确认失败闭。
        每次书面延期同票开纪元票：直延口径确认记回原票正式窗；重发口径旧票作废、确认只记入新票。
        纪元过期不收确认、不可晋升。
      </p>
      <div className="行">
        <button onClick={() => 灌("回读样例", "已灌回读样例")}>灌回读样例</button>
        <button onClick={() => 灌("回读截止样例", "已灌截止样例：甲收口·乙延期")}>灌截止样例</button>
        <button onClick={() => 灌("回读迟到样例", "已灌迟到确认")}>灌迟到确认</button>
        <button onClick={() => 灌("纪元分叉样例", "已灌纪元分叉：甲直延·乙重发")}>灌纪元分叉样例</button>
        <button onClick={() => 灌("纪元无票样例", "已灌无纪元迟到（应拒）")}>灌无纪元样例</button>
        <button className="焰" onClick={扫}>跑截止扫描</button>
        <button className="次" onClick={() => 刷()}>刷新</button>
      </div>
      {讯 && <p className="讯">{讯}</p>}
      <h2 className="题">书面延期（同票开纪元票）</h2>
      <div className="行">
        <input className="入" placeholder="票号" value={延票} onChange={(e) => set延票(e.target.value)} />
        <input className="入" placeholder="延期截止 ISO" value={延截止} onChange={(e) => set延截止(e.target.value)} />
        <select className="入" value={延口径} onChange={(e) => set延口径(e.target.value)}>
          <option value="直延">直延（旧票继续收确认）</option>
          <option value="重发">重发（旧票作废、开新票）</option>
        </select>
        {延口径 === "重发" && (
          <input className="入" placeholder="重发新票号（留空自动）" value={延新票} onChange={(e) => set延新票(e.target.value)} />
        )}
        <button onClick={提请延期}>书面延期</button>
      </div>
      {证 && (
        <p className="讯">
          核证 {证.票号}：票态 {证.票态} · 截止 {证.截止 || "—"} · 延期截止 {证.延期截止 || "—"} ·
          有效截止 {证.有效截止 || "—"} · 可否晋升 {证.可否晋升 ? "可" : "否"} · valid {String(证.valid)} · {证.说明}
        </p>
      )}
      {纪证 && (
        <p className="讯">
          纪元核证 {纪证.票号}：纪元号 {纪证.纪元号 || "—"} · 口径 {纪证.口径 || "—"} ·
          旧截止 {纪证.旧截止 || "—"} · 新截止 {纪证.新截止 || "—"} ·
          重发新票号 {纪证.新票号 || "—"} · 旧票正式增量 {纪证.旧票正式增量} ·
          纪元态 {纪证.纪元态 || "—"} · valid {String(纪证.valid)}
        </p>
      )}
      <h2 className="题">票截止与纪元</h2>
      {!票们.length ? <div className="空态">尚无下发票</div> : (
        <table>
          <thead><tr><th>票号</th><th>票态</th><th>回读截止</th><th>延期截止</th><th>有效截止</th><th>纪元号</th><th>重发新票号</th><th></th></tr></thead>
          <tbody>{票们.map((r) => (
            <tr key={r.票号}><td>{r.票号}</td>
            <td><span className={"徽章 " + 徽章(r.状态)}>{r.状态}</span></td>
            <td>{r.回读截止 || "—"}</td><td>{r.延期截止 || "—"}</td><td>{r.有效截止 || "—"}</td>
            <td className="mono">{r.纪元号 || "—"}</td>
            <td className="mono">{r.重发票号 || "—"}</td>
            <td><button className="次" onClick={() => 核(r.票号)}>核证</button></td></tr>
          ))}</tbody>
        </table>
      )}
      <h2 className="题">截止纪元票</h2>
      {!纪元们.length ? <div className="空态">尚无纪元票（书面延期才开纪元票）</div> : (
        <table>
          <thead><tr><th>纪元号</th><th>票号</th><th>口径</th><th>旧截止</th><th>新截止</th><th>重发新票号</th><th>旧票正式增量</th><th>纪元态</th><th>valid</th></tr></thead>
          <tbody>{纪元们.map((r) => (
            <tr key={r.纪元号}><td className="mono">{r.纪元号}</td><td>{r.票号}</td><td>{r.口径}</td>
            <td>{r.旧截止 || "—"}</td><td>{r.新截止 || "—"}</td><td className="mono">{r.重发票号 || "—"}</td>
            <td>{r.旧票正式增量}</td>
            <td><span className={"徽章 " + 纪元徽(r.状态)}>{r.状态}{r.过期 ? "·过期" : ""}</span></td>
            <td><span className={"徽章 " + (r.valid ? "通" : "败")}>{String(r.valid)}</span></td></tr>
          ))}</tbody>
        </table>
      )}
      <h2 className="题">回读证</h2>
      {!rows.length ? <div className="空态">尚无回读证</div> : (
        <table>
          <thead><tr><th>证号</th><th>票号</th><th>边缘</th><th>所见版本</th><th>结果</th></tr></thead>
          <tbody>{rows.map((r) => (
            <tr key={r.证号}><td>{r.证号}</td><td>{r.票号}</td><td>{r.边缘键}</td>
            <td>{r.所见版本键}</td>
            <td><span className={"徽章 " + (r.结果 === "确认" ? "通" : "败")}>{r.结果}</span></td></tr>
          ))}</tbody>
        </table>
      )}
    </div>
  );
}
