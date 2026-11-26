import React, { useEffect, useState } from "react";
import { get, postFixture } from "../api.js";

export default function 下发票() {
  const [rows, setRows] = useState([]);
  const [讯, set讯] = useState("");
  const 刷 = async () => setRows(await get("/下发票"));
  useEffect(() => { 刷().catch((e) => set讯(String(e))); }, []);
  const 徽章 = (s) =>
    s === "已下发" ? "信" : s === "已晋升" ? "通" : s === "已重发" ? "信" : "败";
  return (
    <div>
      <h1 className="题">下发票</h1>
      <p className="述">
        版本对分桶的一次灰度下发。票号幂等；成功后版本态变「灰度中」。
        纪元「重发」口径会作废旧票并开重发新票——旧票正式确认集冻结，迟到确认只记入新票。
      </p>
      <div className="行">
        <button onClick={async () => { await postFixture("下发样例"); await 刷(); set讯("已灌下发样例"); }}>灌下发样例</button>
        <button className="次" onClick={() => 刷()}>刷新</button>
      </div>
      {讯 && <p className="讯">{讯}</p>}
      {!rows.length ? <div className="空态">尚无下发票（需先入轨+分桶）</div> : (
        <table>
          <thead><tr><th>票号</th><th>版本键</th><th>桶键</th><th>状态</th><th>下发时</th><th>回读截止</th><th>有效截止</th><th>纪元号</th><th>纪元口径</th><th>重发新票号</th><th>承接旧票</th></tr></thead>
          <tbody>{rows.map((r) => (
            <tr key={r.票号}><td>{r.票号}</td><td>{r.版本键}</td><td>{r.桶键}</td>
            <td><span className={"徽章 " + 徽章(r.状态)}>{r.状态}</span></td><td>{r.下发时}</td>
            <td>{r.回读截止 || "—"}</td><td>{r.有效截止 || "—"}</td>
            <td className="mono">{r.纪元号 || "—"}</td><td>{r.纪元口径 || "—"}</td>
            <td className="mono">{r.重发票号 || "—"}</td>
            <td className="mono">{r.承接旧票号 || "—"}</td></tr>
          ))}</tbody>
        </table>
      )}
    </div>
  );
}
