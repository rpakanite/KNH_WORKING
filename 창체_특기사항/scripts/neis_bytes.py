"""NEIS 입력 기준 글자 수·바이트 수 계산.

UTF-8 기준(한글 3바이트, 영문·숫자·공백 1바이트)으로 세고 줄바꿈은 2바이트로 센다.

사용법: python3 neis_bytes.py 문구파일 [--max-a 250 --max-c 150]
문구파일 형식: 한 줄에 `이름<TAB>문구` (예: `1-A<TAB>…함.`)
"""
import argparse
import sys


def neis_bytes(text: str) -> int:
    body = text.replace("\r\n", "\n")
    return len(body.replace("\n", "").encode("utf-8")) + 2 * body.count("\n")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("path")
    p.add_argument("--max-a", type=int)
    p.add_argument("--max-b", type=int)
    p.add_argument("--max-c", type=int)
    args = p.parse_args()
    limits = {"A": args.max_a, "B": args.max_b, "C": args.max_c}
    with open(args.path, encoding="utf-8") as f:
        for line in f:
            line = line.rstrip("\n")
            if not line.strip() or "\t" not in line:
                continue
            name, text = line.split("\t", 1)
            b = neis_bytes(text)
            tier = name.rsplit("-", 1)[-1]
            limit = limits.get(tier)
            flag = " 초과" if limit and b > limit else ""
            print(f"{name}\t{len(text)}자\t{b}B{flag}")


if __name__ == "__main__":
    sys.exit(main())
