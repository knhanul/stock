// 화면 문구 도우미: 받침에 맞는 조사. 숫자·영문 끝은 읽는 소리로 고른다(서버의 stockapp/josa.py 와 같은 규칙).
export function josa(word: string, withFinal: string, without: string): string {
  const c = word.replace(/[)\s'"]+$/, "").slice(-1), k = c.charCodeAt(0);
  if (k >= 0xac00 && k <= 0xd7a3) {
    const f = (k - 0xac00) % 28;
    return word + (f && !(withFinal === "으로" && f === 8) ? withFinal : without);   // 'ㄹ' 받침 뒤에는 '로'
  }
  return word + ("013678LMNRlmnr".includes(c) && !(withFinal === "으로" && "178Ll".includes(c)) ? withFinal : without);
}

/** 앞말을 따로 그릴 때 쓰는 조사만 */
export const josaOf = (word: string, withFinal: string, without: string) => josa(word, withFinal, without).slice(word.length);
