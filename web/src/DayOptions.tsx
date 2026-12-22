// 날짜 선택 항목: 이 서버에 있는 최근 날과 NAS 에 보관된 지난 날(고르면 NAS 에서 읽음, STOCK-08)을 구분해 보여 준다.
export function DayOptions({ days, past }: { days?: string[]; past?: string[] }) {
  const near = (days || []).map((x) => <option key={x} value={x}>{x}</option>);
  if (!past?.length) return <>{near}</>;
  return (
    <>
      <optgroup label="최근(바로 열림)">{near}</optgroup>
      <optgroup label="NAS 보관(불러오는 데 시간이 걸림)">{[...past].reverse().map((x) => <option key={x} value={x}>{x}</option>)}</optgroup>
    </>
  );
}
