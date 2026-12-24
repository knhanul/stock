// 저장공간 관리 > 보관·검증·정리(STOCK-08, 관리자 전용).
// 조회와 미리보기는 NAS 에 접속하지 않는다. 상세 대조·다시 보내기·정리는 버튼을 눌렀을 때만 서버가 백그라운드로 실행한다.
// 정리는 OVH 의 토스 1분봉만 대상이고(NAS 는 지우지 않음), 서버 설정이 꺼져 있으면 실행 버튼이 나오지 않는다.
import { useEffect, useState } from "react";
import { api } from "../api";
import { useApi } from "../hooks";
import { Card, ErrorBox, KV, Loading, Pill, Table } from "../ui";
import { bytes, kst, num } from "./DataStorage";

const P = "/api/data/storage/manage";
const NAS_KO: Record<string, string> = { verified: "이관·대조 완료", mismatch: "대조 불일치", none: "이관 기록 없음" };
const TASK_KO: Record<string, string> = { running: "실행 중", done: "완료", failed: "실패", interrupted: "중단됨" };
const DAY_KO: Record<string, string> = { ok: "일치", fixable: "불일치", mismatch: "불일치", changing: "검증 중 변경", blocked: "대조 불일치로 제외", done: "정리 완료", failed: "실패", stopped: "멈춤", empty_local: "OVH 에 없음" };

export function StorageManage() {
  const q = useApi<any>(P);
  const d = q.data;
  const [sel, setSel] = useState<string[]>([]);
  const [keep, setKeep] = useState<number | null>(null);
  const [custom, setCustom] = useState(false);
  const [pv, setPv] = useState<any>(null);
  const [pick, setPick] = useState<string[]>([]);
  const [confirm, setConfirm] = useState("");
  const [err, setErr] = useState<Error | null>(null);
  const [busy, setBusy] = useState(false);
  const running = d?.tasks?.[0]?.state === "running";
  useEffect(() => {
    if (!running) return;
    const t = setInterval(q.reload, 3000);
    return () => clearInterval(t);
  }, [running, q.reload]);

  const call = async (path: string, method: "POST" | "PUT", body: any) => {
    setBusy(true);
    setErr(null);
    try {
      return (await api<any>(P + path, { method, body })).data;
    } catch (e) {
      setErr(e as Error);
      return null;
    } finally {
      setBusy(false);
    }
  };
  if (!d) return q.error ? <ErrorBox error={q.error} what="보관·검증·정리" onRetry={q.reload} /> : <Loading />;
  const k = keep ?? d.policy.keep_days;
  const task = async (kind: string, body: any) => { if (await call("/" + kind, "POST", body)) { setSel([]); setPv(null); setPick([]); setConfirm(""); q.reload(); } };
  const preview = async () => { const r = await call("/preview", "POST", { keep_days: k }); setPv(r); setPick([]); setConfirm(""); };
  const savePolicy = async () => { if (await call("/policy", "PUT", { keep_days: k })) q.reload(); };
  const toggle = (xs: string[], x: string) => (xs.includes(x) ? xs.filter((y) => y !== x) : [...xs, x]);
  const t = d.trend, ex = t.exhaustion, gatesOk = d.gates.every((g: any) => g.ok);
  const phrase = `정리 ${pick.length}일`;
  const per = (n: string) => (t.series[n]?.per_day != null ? `하루 평균 ${t.series[n].per_day < 0 ? "-" : "+"}${bytes(Math.abs(t.series[n].per_day))} (${t.series[n].note})` : t.series[n]?.note || "기록 없음");

  return (
    <>
      <ErrorBox error={err} what="요청" />
      <div className="grid g2">
        <Card title="용량 추이와 대기량" sub="NAS 상태를 확인할 때마다 하루 한 번 기록">
          <KV items={[
            ["디스크 사용 추이", per("disk.used")],
            ["예상 소진", ex.days_left != null ? <span>약 {num(ex.days_left)}일 뒤 <span className="muted xs">{ex.note}</span></span> : <span className="muted small">{ex.note}</span>],
            ["스톡 파일 추이", per("ovh.total")],
            ["NAS 금융데이터 추이", per("nas.total")],
            ["이관·대조 대기", d.waiting.known ? <span>{d.waiting.dates.length}일 · {bytes(d.waiting.est_bytes)} <span className="muted xs">{d.waiting.note}</span></span> : "미확인(NAS 상태 확인 필요)"],
            ["3년 백필 임시 파일", bytes(d.waiting.deep_bytes)],
            ["대조 실패 구간", d.failed_dates.length ? <span><Pill s="주의" /> {d.failed_dates.join(", ")}</span> : "없음"],
            ["NAS 디스크 전체·잔여", <span className="muted small">{d.nas_volume.note}</span>],
          ]} />
        </Card>
        <Card title="NAS 자료 종류별 용량" sub={d.nas_checked_at ? `마지막 확인 ${kst(d.nas_checked_at)} · 추정치` : "NAS 확인 기록 없음"}>
          <Table caption="NAS 종류별 용량" rows={d.nas_groups} rowKey={(x: any) => x.name} empty="NAS 연결 상태 탭에서 지금 확인을 누르면 표시됩니다" cols={[
            { k: "name", h: "종류" },
            { k: "bytes", h: "용량", num: true, r: (x: any) => bytes(x.bytes) },
            { k: "rows", h: "행 수(추정)", num: true, r: (x: any) => num(x.rows) },
          ]} />
        </Card>
      </div>

      <Card title="보관기간 미리보기(토스 1분봉)" sub="고른 기간으로 정리하면 무엇이 달라지는지 계산만 합니다. 저장해도 자동으로 지우지 않습니다">
        <div className="fixed-ctrl">
          <select aria-label="보관기간" value={custom ? "custom" : String(k)} onChange={(e) => { if (e.target.value === "custom") setCustom(true); else { setCustom(false); setKeep(Number(e.target.value)); } setPv(null); }}>
            {[...new Set([...d.policy.options, k])].sort((a: any, b: any) => a - b).map((n: any) => <option key={n} value={n}>{n}거래일{n === d.policy.default_days ? " (기본)" : ""}</option>)}
            <option value="custom">직접 입력</option>
          </select>
          {custom && <input aria-label="보관기간 직접 입력" type="number" min={d.policy.min_days} max={d.policy.max_days} value={k} onChange={(e) => { setKeep(Number(e.target.value)); setPv(null); }} />}
          <button className="small-btn" disabled={busy} onClick={preview}>미리보기</button>
          <button className="ghost small-btn" disabled={busy || k === d.policy.keep_days} onClick={savePolicy}>이 기간을 기준으로 저장</button>
          <span className="muted small">지금 기준 {d.policy.keep_days}거래일</span>
        </div>
        <p className="muted xs">{d.policy.note}</p>
        {pv && (
          <>
            <KV items={[
              ["현재 자료", <span>{num(pv.current_rows)}건 · {pv.held_days}거래일({pv.held_from} ~ {pv.held_to}) {pv.current_rows_note && <span className="muted xs">{pv.current_rows_note}</span>}</span>],
              ["정리 후보", `${num(pv.candidate_rows)}건 · ${pv.candidates.length}일(${pv.window_from} 앞)`],
              ["논리적 절감", <span>{bytes(pv.logical_bytes)} <span className="muted xs">{pv.basis}</span></span>],
              ["실제 디스크 회수", <span>지금 {bytes(pv.os_reclaim_now)} · 유지보수(VACUUM) 뒤 약 {bytes(pv.os_reclaim_after_vacuum)} <span className="muted xs">{pv.os_note}</span></span>],
              ["정리할 수 없는 날", pv.blocked.length ? <>{[...new Set(pv.blocked.map((x: any) => x.reason))].map((r: any) => { const ds = pv.blocked.filter((x: any) => x.reason === r).map((x: any) => x.date); return <div key={r} className="small" title={ds.join(", ")}>{r}: {ds.length}일({ds[0]}{ds.length > 1 ? ` ~ ${ds[ds.length - 1]}` : ""})</div>; })}</> : "없음"],
              ["필요한 NAS 자료", <span>{pv.nas_required.dates.length ? `토스 1분봉 ${pv.nas_required.dates.length}일` : "없음"} <span className="muted xs">{pv.nas_required.note}</span></span>],
            ]} />
            <Table caption="영향받는 기능" rows={pv.features} rowKey={(x: any) => x.feature} cols={[
              { k: "feature", h: "기능", r: (x: any) => <b className="small">{x.feature}</b> },
              { k: "affected", h: "영향", r: (x: any) => <Pill s={!x.affected ? "영향 없음" : x.nas ? "NAS 필요" : "보완됨"} /> },
              { k: "how", h: "정리한 뒤 동작", r: (x: any) => <span className="small">{x.how}</span> },
            ]} />
          </>
        )}
      </Card>

      {pv && pv.candidates.length > 0 && (
        <Card title="로컬 정리 실행" sub={`OVH 토스 1분봉만 지웁니다. 지우기 직전에 다시 대조하고, NAS 자료는 지우지 않습니다. 한 번에 ${pv.max_days_per_run}일까지`}>
          <ul className="small">
            {d.gates.map((g: any) => <li key={g.key}><Pill s={g.ok ? "충족" : "미충족"} /> {g.label}{!g.ok && <span className="muted"> — {g.help}</span>}</li>)}
          </ul>
          <Table caption="정리 후보" rows={pv.candidates} rowKey={(x: any) => x.date} cols={[
            { k: "c", h: "선택", r: (x: any) => <input type="checkbox" aria-label={`${x.date} 선택`} checked={pick.includes(x.date)} disabled={!gatesOk || (!pick.includes(x.date) && pick.length >= pv.max_days_per_run)} onChange={() => setPick(toggle(pick, x.date))} /> },
            { k: "date", h: "날짜" },
            { k: "rows", h: "건수", num: true, r: (x: any) => <span title={x.rows_basis}>{num(x.rows)}</span> },
            { k: "est_bytes", h: "용량(추정)", num: true, r: (x: any) => bytes(x.est_bytes) },
            { k: "ready", h: "대조", r: (x: any) => (x.resume ? <Pill s="이어서 정리" /> : x.ready ? <span className="small">상세 대조 일치 {kst(x.verified_at)}</span> : <span className="small">이관 기록 일치(실행할 때 상세 대조)</span>) },
          ]} />
          {gatesOk ? (
            <div className="fixed-ctrl">
              <label className="small">확인 문구 <input value={confirm} placeholder={phrase} onChange={(e) => setConfirm(e.target.value)} /></label>
              <button className="small-btn" disabled={busy || running || !pick.length || confirm !== phrase}
                onClick={() => task("cleanup", { keep_days: pv.keep_days, dates: pick, token: pv.token, confirm })}>고른 {pick.length}일 정리</button>
              <span className="muted small">실행하려면 확인 문구 "{phrase}" 를 그대로 입력하세요</span>
            </div>
          ) : <p className="muted small">위 조건이 모두 충족되면 실행할 수 있습니다.</p>}
        </Card>
      )}

      <Card title="날짜별 이관·대조" sub="상세 대조는 NAS 를 읽기만 합니다. 다시 보내기는 차이 난 종목만 보내고 그날 전체를 다시 대조합니다(한 번에 10일까지)"
        right={<>
          <button className="small-btn" disabled={busy || running || !sel.length || sel.length > 10} onClick={() => task("verify", { dates: sel })}>상세 대조{sel.length ? ` ${sel.length}일` : ""}</button>{" "}
          <button className="ghost small-btn" disabled={busy || running || !sel.length || sel.length > 10} onClick={() => task("resend", { dates: sel })}>다시 보내기</button>
        </>}>
        <Table caption="날짜별 이관·대조" rows={d.days} rowKey={(x: any) => x.date} cols={[
          { k: "c", h: "선택", r: (x: any) => <input type="checkbox" aria-label={`${x.date} 선택`} checked={sel.includes(x.date)} disabled={x.where === "NAS"} onChange={() => setSel(toggle(sel, x.date))} /> },
          { k: "date", h: "날짜" },
          { k: "where", h: "보관 위치" },
          { k: "nas", h: "이관 기록", r: (x: any) => <span title={x.nas_message || ""}><Pill s={x.nas_status ? NAS_KO[x.nas_status] || x.nas_status : "미확인"} /> <span className="muted xs">{num(x.nas_rows)}</span></span> },
          { k: "v", h: "상세 대조", r: (x: any) => x.verify ? <span className="small"><Pill s={DAY_KO[x.verify.state] || x.verify.state} /> OVH {num(x.verify.local_rows)} · NAS {num(x.verify.nas_rows)} <span className="muted xs">{kst(x.verify.verified_at)}</span></span> : <span className="muted small">안 함</span> },
          { k: "diff", h: "차이", r: (x: any) => x.verify?.counts.length ? (
            <details className="small"><summary>{x.verify.counts.map((c: any) => `${c.label} ${num(c.n)}`).join(" · ")}</summary>
              {x.verify.samples.map((s: any, i: number) => <div key={i} className="xs muted">{s.symbol} {s.t != null ? `${String(Math.floor(s.t / 60)).padStart(2, "0")}:${String(s.t % 60).padStart(2, "0")}` : ""} {s.note || `${s.column}: OVH ${s.ovh ?? "빈 값"} / NAS ${s.nas ?? "빈 값"}`}</div>)}
              {x.verify.counts.some((c: any) => c.kind === "extra") && <div className="xs">NAS 에만 있는 행은 다시 보내도 없어지지 않습니다. 자동으로 지우지 않으며 이 날은 정리 대상에서 빠집니다.</div>}
            </details>) : "—" },
        ]} />
      </Card>

      <Card title="작업 기록" sub="한 번에 하나씩 실행">
        <Table caption="작업 기록" rows={d.tasks} rowKey={(x: any) => String(x.id)} empty="실행한 작업이 없습니다" cols={[
          { k: "kind_ko", h: "작업" },
          { k: "dates", h: "날짜", r: (x: any) => <span className="small">{(x.params.dates || []).join(", ")}</span> },
          { k: "state", h: "상태", r: (x: any) => <Pill s={TASK_KO[x.state] || x.state} /> },
          { k: "r", h: "결과", r: (x: any) => <span className="small">{x.error || (x.state === "running" ? x.progress : (x.result?.days || []).map((y: any) => `${y.date} ${DAY_KO[y.state] || y.state}${y.sent_rows ? ` · ${num(y.sent_rows)}행 다시 보냄` : ""}${y.rows ? ` · ${num(y.rows)}행` : ""}${y.note ? ` (${y.note})` : ""}`).join(", "))}</span> },
          { k: "at", h: "시작", r: (x: any) => <span className="small nowrap">{kst(x.created_at)}</span> },
        ]} />
      </Card>

      <>
        <Card title="정리 이력" sub="이 화면에서 실행한 정리만. 기존 이관 작업의 정리는 날짜별 표의 이관 기록 참고">
          <Table caption="정리 이력" rows={d.history} rowKey={(x: any) => String(x.id)} empty="정리한 적이 없습니다" cols={[
            { k: "date", h: "날짜" },
            { k: "rows", h: "지운 행", num: true, r: (x: any) => num(x.rows) },
            { k: "est_bytes", h: "용량(추정)", num: true, r: (x: any) => bytes(x.est_bytes) },
            { k: "state", h: "상태", r: (x: any) => <span title={x.note || ""}><Pill s={TASK_KO[x.state] || x.state} /></span> },
            { k: "at", h: "끝난 시각", r: (x: any) => <span className="small nowrap">{kst(x.finished_at)}</span> },
          ]} />
        </Card>
        <Card title="SQLite 물리 공간" sub="VACUUM 은 수집기를 세우고 서버에서 실행하는 별도 유지보수입니다(stockapp storage vacuum). 여기서는 가능 여부만 확인">
          <Table caption="SQLite 물리 공간" rows={d.files} rowKey={(x: any) => x.name} cols={[
            { k: "name", h: "파일", r: (x: any) => <b>{x.name}</b> },
            { k: "main_bytes", h: "파일", num: true, r: (x: any) => bytes(x.main_bytes) },
            { k: "used_page_bytes", h: "사용", num: true, r: (x: any) => bytes(x.used_page_bytes) },
            { k: "reusable_bytes", h: "재사용 가능", num: true, r: (x: any) => bytes(x.reusable_bytes) },
            { k: "wal_bytes", h: "WAL", num: true, r: (x: any) => bytes(x.wal_bytes) },
            { k: "last", h: "마지막 정리", r: (x: any) => <span className="small">{x.last_cleanup_at ? kst(x.last_cleanup_at) : x.last_archive_purge ? `기존 작업 ${x.last_archive_purge}분` : "—"}</span> },
            { k: "vac", h: "VACUUM", r: (x: any) => <span className="small" title={x.vacuum.impact}>{x.vacuum.ok ? `필요 여유 ${bytes(x.vacuum.need_bytes)} 충족` : x.vacuum.why.join(", ")}</span> },
          ]} />
        </Card>
      </>
    </>
  );
}
