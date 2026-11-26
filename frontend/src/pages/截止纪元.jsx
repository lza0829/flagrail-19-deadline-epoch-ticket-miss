import React, { useEffect, useState } from "react";

export default function 核证截止纪元() {
  const [rows, setRows] = useState(null);
  const [票号, set票号] = useState("");
  const [单票, set单票] = useState(null);
  const [err, setErr] = useState("");
  const 取 = async (路径) => {
    const r = await fetch(`/api${路径}`);
    if (!r.ok) throw new Error(await r.text());
    return r.json();
  };
  const reload = () => {
    取("/核证/截止纪元").then(setRows).catch((e) => setErr(String(e.message || e)));
  };
  useEffect(() => { reload(); }, []);
  const 核单票 = async () => {
    if (!票号) return;
    try {
      set单票(await 取(`/核证/截止纪元?票号=${encodeURIComponent(票号)}`));
      setErr("");
    } catch (e) { setErr(String(e.message || e)); }
  };
  const 徽 = (b) => (b ? "通" : "败");
  return (
    <div>
      <h1 className="题">截止纪元核证</h1>
      <p className="述">
        截止纪元票只读核证：纪元号、旧截止、新截止、重发新票号、旧票正式增量、valid。
        延期必须有纪元票（延期多于纪元即半截）；纪元过期仍按可升即 valid=false。
      </p>

      <h2 className="题">按票核证</h2>
      <div className="行">
        <input
          className="入"
          placeholder="票号"
          value={票号}
          onChange={(e) => set票号(e.target.value)}
        />
        <button onClick={核单票}>核证</button>
      </div>
      {单票 && (
        <table>
          <thead><tr><th>票号</th><th>纪元号</th><th>口径</th><th>旧截止</th><th>新截止</th><th>重发新票号</th><th>旧票正式增量</th><th>纪元态</th><th>valid</th><th>说明</th></tr></thead>
          <tbody><tr>
            <td>{单票.票号}</td><td className="mono">{单票.纪元号 || "—"}</td><td>{单票.口径 || "—"}</td>
            <td>{单票.旧截止 || "—"}</td><td>{单票.新截止 || "—"}</td>
            <td className="mono">{单票.新票号 || "—"}</td><td>{单票.旧票正式增量}</td>
            <td>{单票.纪元态 || "—"}</td>
            <td><span className={"徽章 " + 徽(单票.valid)}>{String(单票.valid)}</span></td>
            <td>{单票.说明}</td>
          </tr></tbody>
        </table>
      )}

      <h2 className="题">全场纪元</h2>
      <div className="行">
        <button className="次" onClick={reload}>刷新</button>
      </div>
      {err && <pre className="码">{err}</pre>}
      {!rows ? <div className="空态">（读中）</div> : (
        !rows.证明?.length ? <div className="空态">尚无纪元票（书面延期才开纪元票）</div> : (
          <table>
            <thead><tr><th>纪元号</th><th>票号</th><th>口径</th><th>旧截止</th><th>新截止</th><th>重发新票号</th><th>旧票正式增量</th><th>纪元态</th><th>过期</th><th>valid</th></tr></thead>
            <tbody>{rows.证明.map((r) => (
              <tr key={r.纪元号}>
                <td className="mono">{r.纪元号}</td><td>{r.票号}</td><td>{r.口径}</td>
                <td>{r.旧截止 || "—"}</td><td>{r.新截止 || "—"}</td>
                <td className="mono">{r.重发票号 || "—"}</td><td>{r.旧票正式增量}</td>
                <td><span className={"徽章 " + (r.状态 === "生效" ? "通" : r.状态 === "被续" ? "信" : "败")}>{r.状态}</span></td>
                <td>{String(r.过期)}</td>
                <td><span className={"徽章 " + 徽(r.valid)}>{String(r.valid)}</span></td>
              </tr>
            ))}</tbody>
          </table>
        )
      )}
      {rows && (
        <p className="讯">纪元数 {rows.纪元数} · 全场 valid {String(rows.valid)}</p>
      )}
    </div>
  );
}
