// 스마트폰: 과거 유사 시장(/m/similar). 조건·실행·계산 결과는 PC 화면과 같은 조각이고, 결과를 한 부분씩 본다.
import { useState } from "react";
import { Controls, Result, useSimilar, type SimPart } from "../pages/SimilarMarket";
import { MemberOnly } from "../storyparts";
import { Empty, ErrorBox, Loading } from "../ui";
import { Chips } from "./parts";

const PARTS: [SimPart, string][] = [["cases", "닮은 날"], ["now", "지금 시장"], ["after", "그 뒤 흐름"], ["compare", "나란히 비교"], ["basis", "계산 기준"]];

export function MSimilar() {
  return <MemberOnly title="과거 유사 시장"><Main /></MemberOnly>;
}

function Main() {
  const { f, setF, o, opt, busy, run, err, fail, shown, saved, last, pick, setPick } = useSimilar();
  // 시장 이야기에서 날을 골라 넘어왔으면 그날과의 비교부터
  const [part, setPart] = useState<SimPart>(pick ? "compare" : "cases");
  const to = (p: SimPart) => { setPart(p); window.scrollTo(0, 0); };
  if (!shown && last.loading) return <Loading />;
  return (
    <div className="m-col m-stack sim">
      <details className="m-card more" open={!shown || undefined}><summary>{shown ? "다른 조건으로 찾기" : "닮은 과거 찾기"}</summary><Controls f={f} setF={setF} o={o} busy={busy} run={run} /></details>
      <ErrorBox error={err || opt.error} what="과거 유사 시장" />
      {fail && <div className="notice notice-warn" role="status"><b>분석하지 못했습니다.</b> {fail}{shown && " 아래는 마지막으로 저장된 결과입니다."}</div>}
      {!shown ? <Empty>{last.data?.reason || "아직 분석한 결과가 없습니다."}</Empty> : <>
        <Chips label="보기" value={part} onChange={to} options={PARTS} />
        <Result r={shown} saved={saved} count={f.count} pick={pick} setPick={setPick} only={part} onOpen={() => to("compare")} /></>}
    </div>
  );
}
