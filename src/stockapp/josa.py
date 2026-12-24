"""받침에 맞는 조사 붙이기(화면 문구 공통). 숫자·영문 끝은 읽는 소리로 고른다."""

from __future__ import annotations


def josa(word: str, with_final: str, without: str) -> str:
    """josa("전일 고가", "을", "를") → "전일 고가를"."""
    c = word.rstrip(")%").split("(")[0][-1:] if word.endswith(")") else word[-1:]
    if "가" <= c <= "힣":
        f = (ord(c) - 0xAC00) % 28
        return word + (with_final if f and not (with_final == "으로" and f == 8) else without)   # 'ㄹ' 받침 뒤에는 '로'
    return word + (with_final if c in "013678LMNRlmnr" and not (with_final == "으로" and c in "178Ll") else without)
