// 스마트폰: 기법 연구소(/m/lab). 편집 상태·초안·저장은 PC 화면과 같은 훅(useLab)이고, 설명·조건·미리보기·저장을 한 부분씩 본다.
import { useState } from "react";
import { techGuide } from "../learn/techguide";
import { IndGuide, LabEdit, LabGuide, LabSave, LabVersions, LivePanel, SHORT, useLab } from "../pages/Lab";
import { ErrorBox, GuestNote, Loading, Pill } from "../ui";
import { Chips, MCard, Row, Sheet } from "./parts";

type Part = "guide" | "edit" | "preview" | "save";
const PARTS: [Part, string][] = [["guide", "설명"], ["edit", "조건 고치기"], ["preview", "미리보기"], ["save", "저장·실행"]];

export function MLab() {
  const x = useLab();
  const { S, spec, sid, set, go, list } = x;
  const [part, setPart] = useState<Part>("guide");
  const [open, setOpen] = useState(false);
  const FROM = { from: "기법 연구소" };
  const nick = S && techGuide(S.strategy_id, S.version)?.nick;
  const to = (p: Part) => { setPart(p); window.scrollTo(0, 0); };
  return (
    <div className="m-col m-stack">
      <button type="button" className="m-wcard m-choose" aria-haspopup="dialog" onClick={() => setOpen(true)}><span className="m-w1"><b>{S?.name || "기법 고르기"}</b><span className="link">다른 기법 ›</span></span>{nick && <span className="small muted">{nick}</span>}</button>
      {x.sq.error && <ErrorBox error={x.sq.error} what="기법" onRetry={x.sq.reload} />}
      {!S || !spec ? !x.sq.error && <Loading /> : <>
        <Chips label="보기" value={part} onChange={to} options={PARTS} />
        {x.dirty && part !== "edit" && <div className="notice notice-warn" role="status">저장하지 않은 고친 조건이 있습니다. {part !== "save" && <button type="button" className="ghost small-btn" onClick={() => to("save")}>저장하러 가기</button>}</div>}
        {part === "guide" && <><LabGuide x={x} /><IndGuide inds={x.inds.data || []} />
          <MCard title="이어서 보기"><ul className="m-list">
            <Row name="종목 실험" sub="이 기법을 지난 날에 가상으로 실험하기" onClick={() => go("/experiment", { sid, v: String(S.version) }, FROM)} />
            <Row name="추세 백테스트" sub="추세 조건을 지난 분봉으로 시험하기" onClick={() => go("/trend-lab", {}, FROM)} /></ul></MCard></>}
        {part === "edit" && <><LabEdit x={x} /><button type="button" className="m-wide" onClick={() => to("preview")}>고친 조건 미리보기</button></>}
        {part === "preview" && <LivePanel compact spec={spec} chk={x.chk} sid={sid} symbol={x.sel.symbol} timeParams={x.timeParams} />}
        {part === "save" && <><LabSave x={x} /><LabVersions x={x} /></>}
      </>}
      {open && <Sheet title="기법 고르기" close={() => setOpen(false)}>
        {x.guest && <GuestNote>로그인 없이 보기에서는 조건을 고쳐 볼 수는 있지만 저장은 안 돼요.</GuestNote>}
        {list.error && <ErrorBox error={list.error} what="기법 목록" onRetry={list.reload} />}
        <ul className="m-list">{(list.data || []).map((s) => <Row key={s.strategy_id} name={s.name} tag={s.strategy_id === sid ? <Pill s="보는 중" /> : undefined} sub={techGuide(s.strategy_id, s.latest)?.nick} value={s.status === "valid" ? undefined : <Pill s={SHORT[s.status] || s.label} />} onClick={() => { setOpen(false); set({ sid: s.strategy_id, v: undefined }, { replace: true }); to("guide"); }} />)}</ul></Sheet>}
    </div>
  );
}
