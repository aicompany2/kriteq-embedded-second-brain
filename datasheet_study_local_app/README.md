# Kriteq 데이터시트 학습 (내 컴퓨터에서 도는 프로그램)

데이터시트·레퍼런스 매뉴얼 PDF를 넣으면 Claude가 레지스터·제약·절차·에라타 쪽으로 정리하고 문제를 만들어, **옵시디언 보관함 폴더에 바로** 써 주는 로컬 프로그램입니다. 각자 자기 Anthropic API 키로 돌리고, 비용은 그 키의 계정에 청구됩니다.

- API 키는 **이 컴퓨터의 프로그램이 읽습니다.** 브라우저에 키를 넣지 않고, 화면으로도 키가 오지 않습니다.
- 브라우저는 화면만 맡습니다. PDF 읽기, API 호출, 파일 쓰기는 모두 이 프로그램이 합니다.
- 프로그램은 `127.0.0.1`에만 열립니다. 다른 컴퓨터나 다른 웹사이트는 이 프로그램을 부를 수 없습니다(Host 검사 + 실행마다 바뀌는 토큰).

## 시작

```bash
pip install -r requirements.txt          # anthropic, pypdf, pyyaml
python3 local_app.py --set-key           # 한 번: 키를 붙여 넣으면 ~/.config/kriteq-datasheet-study/api_key 에 권한 600으로 저장
python3 local_app.py --vault ~/Documents/datasheet-study
# 브라우저가 http://127.0.0.1:8420 으로 열립니다
```

키는 이 순서로 찾습니다.

1. 환경변수 `ANTHROPIC_API_KEY`
2. 키 파일 `~/.config/kriteq-datasheet-study/api_key` (`--set-key`로 저장)
3. Anthropic CLI의 `ant auth login` 로그인

키는 console.anthropic.com → Settings → API Keys 에서 만듭니다. Settings → Limits 에서 월 지출 한도를 낮게 걸어 두기를 권합니다. 이 프로그램 전용 키를 따로 만드세요.

선택 사항: `pdftotext`(poppler)가 있으면 레지스터 표 정렬이 더 잘 살아납니다.

## 한글 규칙

데이터시트 전체를 번역하지 않습니다.

| 한국어로 | 원문 그대로 |
|---|---|
| 설명 문장, 주의할 점, 절차 단계 설명, 표 머리글, 퀴즈 질문·해설 | 레지스터·필드·핀 이름, 주소·리셋값, 숫자·단위·수식, prescaler 같은 고유 용어(처음 한 번만 괄호로 뜻), 원문 인용(영어 그대로 두고 아래에 한 줄 한국어 요약) |

규칙 전문은 `prompts.py`의 `LANGUAGE_RULE`입니다.

## 보관함 폴더

```
datasheet-study/
  wiki/        정리된 쪽: sources, devices, peripherals, registers, constraints, procedures, errata, synthesis
               index.md (목차), log.md (작업 기록)
  raw/DOCID/   원문 쪽 텍스트 ("RM0090 p0228.md"). 위키의 출처 (RM0090 p.228)가 여기로 링크됩니다.
  .study/      원본 PDF, 퀴즈, 푼 기록, 비용 기록 (옵시디언 목록에는 안 보임)
  .obsidian/   그래프 색 설정
```

옵시디언에서 이 폴더를 보관함으로 열면 정리되는 쪽이 그때그때 나타나고, 옵시디언에서 고친 내용은 사이트에도 바로 보입니다(같은 파일을 씀).

## 화면

| 탭 | 하는 일 | 비용 |
|---|---|---|
| 문서 넣기 | PDF 책갈피로 장 목록, 쓰는 장만 골라 10쪽씩 정리. 보내기 전 예상 비용, 끝나면 실제 비용 | 있음 |
| 위키 | 쪽 보기, 출처를 누르면 그 쪽의 영어 원문이 옆에 열림 | 없음 |
| 학습 퀴즈 | 정리할 때 만든 4지선다 + 제약 쪽 한계값 문제, 틀린 문제는 다시 나옴 | 없음 |
| 질문하기 | 위키와 원문 쪽을 근거로 답, 근거에 없으면 없다고 답함 | 있음 |
| 계산 검사 | 위키의 한계값으로 설정값을 결정론적으로 검사(없는 한계는 MISSING으로 실패) | 없음 |
| 옵시디언 | 보관함 등록하고 열기 | 없음 |

## 모델과 가격 (2026-12-21, 100만 토큰당)

| 모델 | 입력 | 출력 |
|---|---|---|
| Haiku 5.5 | $0.10 | $0.50 |
| Sonnet 5.5 (기본) | $2.00 | $10.00 |
| Opus 5.5 | $4.00 | $20.00 |

Sonnet 5.5와 Opus 5.5 요청에는 서버 쪽 거절 대비(`fallbacks: "default"`, 베타 `server-side-fallback-2026-07-01`)를 켜 두었습니다.

## 저작권

벤더 PDF와 거기서 나온 원문·위키는 사용자 보관함 폴더에만 있습니다. 이 저장소에는 넣지 않습니다. 보관함을 공개 저장소에 올리지 마세요.

## 라이선스

MIT. `static/vendor/`의 라이브러리는 각자의 라이선스를 따릅니다: marked (MIT), DOMPurify (Apache-2.0 또는 MPL-2.0), js-yaml (MIT).
