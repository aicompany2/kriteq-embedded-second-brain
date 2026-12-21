# Kriteq Embedded Second Brain

임베디드 개발자를 위한 '에이전트가 관리하는 개인 위키' 템플릿입니다. 데이터시트와 레퍼런스 매뉴얼을 `raw/`에 넣으면 Claude Code가 레지스터·제약·절차·에라타 단위의 위키로 정리합니다. 정리된 숫자는 **결정론 게이트**가 계산으로 다시 검사하고, **정답 세트**로 위키 품질을 점수로 잽니다.

> AI가 정리한 레지스터 값은 문법은 멀쩡해도 틀릴 수 있습니다. 이 템플릿은 그 오류를 사람이 눈으로 찾기 전에 계산으로 먼저 잡도록 만든 틀입니다.

## 무엇이 다른가

| | 일반 second brain | 이 템플릿 |
|---|---|---|
| 넣는 자료 | 기사·논문·메모 | 레퍼런스 매뉴얼, 데이터시트, 에라타, 앱노트 |
| 위키 단위 | 개념·인물 | 장치·주변장치·레지스터·제약·절차·에라타 |
| 숫자 | 출처만 있으면 됨 | 모든 숫자에 문서 쪽 번호, 제약은 기계가 읽는 `limits` 블록 |
| 검증 | 사람이 읽고 판단 | 게이트(파이썬)가 계산으로 PASS/REJECT, 한도가 없으면 통과 안 시킴 |
| 품질 측정 | 없음 | 정답 limits·질문 세트로 채점 |

## 데이터시트 학습 프로그램 (내 PC에서, 각자 API 키)

`datasheet_study_local_app/`은 Claude Code 없이 Anthropic API 키만으로 도는 로컬 프로그램입니다. PDF를 넣고 쓰는 장만 고르면 레지스터·제약·절차·에라타 쪽과 4지선다 문제로 정리해 옵시디언 보관함 폴더에 바로 씁니다.

정리가 끝나면 **공부하기** 화면이 생깁니다. 한 줄 요약, 꼭 알 것, 공부 순서(다 봤어요 체크), 자주 틀리는 것, 용어로 데이터시트를 다 읽지 않고 공부합니다. 항목마다 "옵시디언 ↗"을 누르면 옵시디언이 그 쪽의 그 제목으로 열리고(`obsidian://open?vault=…&file=쪽%23제목`), 같은 안내가 `wiki/study/` 노트로도 써집니다.

- 키는 프로그램이 이 PC에서 읽습니다(환경변수 `ANTHROPIC_API_KEY`, `--set-key`로 저장한 키 파일, `ant auth login`). 브라우저에는 키를 넣지 않습니다.
- 비용이 늘 보입니다: 실행 전 예상·확인창, 도는 중 누적, 끝난 뒤 실제, 오늘·이번 달 합계(원화 병기), 월 예산.
- 설명만 한국어, 레지스터·필드·숫자·단위는 원문.

```bash
cd datasheet_study_local_app
pip install -r requirements.txt
python3 local_app.py --set-key
python3 local_app.py --vault ~/Documents/datasheet-study
```

자세한 내용은 [datasheet_study_local_app/README.md](datasheet_study_local_app/README.md), 소개 페이지는 https://aicompany2.github.io/kriteq-embedded-second-brain/ 입니다.

## 빠른 시작

```bash
git clone https://github.com/aicompany2/kriteq-embedded-second-brain.git my-embedded-brain && cd my-embedded-brain
pdftotext -layout -f 216 -l 233 ~/docs/RM0090.pdf raw/rm0090-rcc.txt   # 쓰는 장만
claude            # 처음 한 번 폴더 신뢰를 눌러 주세요 (허용 목록이 그때부터 적용됩니다)
> /ingest
> /check-clock HSE 8 MHz, M=8 N=336 P=2 Q=7, APB1 /4, APB2 /2, USB 사용
> /ask PCLK2 84 MHz에서 115200 bps용 USART_BRR은?
```

Obsidian에서 이 폴더를 보관함으로 열면 위키를 그래프로 볼 수 있습니다. 학습 사이트와 Obsidian은 같은 폴더를 쓰므로, 사이트가 정리한 쪽은 Obsidian에 바로 나타나고 Obsidian에서 고친 내용은 사이트에 바로 반영됩니다. 사이트의 「옵시디언에서 열기」 버튼은 이 폴더를 Obsidian 보관함 목록에 넣고 해당 쪽을 엽니다. Obsidian이 이미 켜져 있었다면 한 번 껐다 켜야 새 보관함을 인식합니다. `.obsidian/` 설정이 raw·앱 폴더를 숨기고 그래프 색을 쪽 종류별로 나눠 둡니다.

## 학습 사이트 (로컬)

데이터시트를 넣고 정리하고, 원문과 대조하고, 퀴즈로 익히는 화면입니다. 내 PC에서만 돌아가고 문서는 밖으로 나가지 않습니다.

```bash
pip install -r requirements.txt      # pypdf, pyyaml (poppler의 pdftotext가 있으면 표가 더 잘 보입니다)
python3 app/server.py                 # http://127.0.0.1:8417
```

- **문서 넣기:** PDF를 올리면 책갈피에서 장 목록을 읽습니다. 장을 고르면 쪽수와 예상 비용이 나오고, 정리 진행 상황이 실시간으로 보입니다.
- **위키 둘러보기:** 쪽마다 `RM0090 p.228` 같은 인용을 누르면 옆에 그 쪽 원문이 열립니다. AI가 적은 숫자를 원문과 바로 대조할 수 있어요.
- **학습 퀴즈:** 위키의 제약 쪽에서 문제를 만듭니다(한도 암기, 클럭 설정 판정, USART_BRR 계산). 정답은 게이트가 계산하고, 틀린 문제만 다시 풀 수 있습니다.
- **에라타·게이트·질문하기:** 발견한 문서 오기, 클럭·BRR 검사기, 위키에서만 답하는 질문 창.

정리와 질문하기는 내 Claude Code(`claude` CLI, 로그인 필요)를 씁니다. 둘러보기·퀴즈·게이트는 무료입니다.

## 폴더

```
raw/          내 문서 (git에서 제외, 배포 금지)
wiki/         에이전트가 쓰는 위키: devices, peripherals, registers, constraints, procedures, errata, synthesis
gates/        결정론 검사기. 위키의 limits를 읽어 설정을 판정 (에이전트는 수정 불가)
eval/         정답 세트와 채점 스크립트 (에이전트는 읽기 불가)
app/          로컬 학습 사이트 (python3 app/server.py)
uploads/      올린 PDF (git에서 제외)
templates/    쪽 형식
.claude/      스킬·명령·서브에이전트, 안전 설정
```

## 게이트

들어 있는 게이트는 STM32F4 예시 두 개입니다. 다른 칩은 같은 모양으로 추가하면 됩니다.

- `gates/stm32f4_clock_gate.py`: PLL·버스 클럭 (VCO 입력·출력, SYSCLK, APB1/APB2, USB 48 MHz)
- `gates/usart_baud_gate.py`: USART_BRR 계산과 오차

게이트는 위키 `wiki/constraints/`의 `limits` 블록을 읽습니다. 에이전트가 한도를 빠뜨리면 `MISSING`으로 실패합니다. 즉 게이트를 통과한다는 것은 "위키에 근거가 있고, 계산도 맞다"는 뜻입니다.

## 채점

```bash
cp eval/reference_limits.example.yaml eval/reference_limits.yaml   # 내 문서에서 직접 옮겨 적기
cp eval/questions.example.yaml eval/questions.yaml
python3 eval/run_eval.py --device STM32F407              # 한도 비교 (무료)
python3 eval/run_eval.py --device STM32F407 --ask        # 질문 채점 (Claude 사용료 발생)
```

## 비용 (2026-12-21 실측, RM0090 32쪽 기준)

| | Sonnet | Haiku |
|---|---|---|
| 정리 (32쪽, 한 번만) | $1.38 | $0.26 |
| 질문 10개 | $2.26 | $0.16 |
| 한도 13개 정답 일치 | 13/13 | 12/13 → 쪽 규칙 보완 후 13/13 ($0.31) |
| 질문 10개 정답 | 10/10 | 10/10 |
| 매뉴얼 오기 발견 | 11곳 | 4곳 |

권장: 정리는 Sonnet으로 한 번, 질문은 Haiku로. 게이트 검사는 계산이라 무료입니다. Pro/Max 구독자는 구독 한도 안에서 쓰게 됩니다.

## 안전

- `raw/`와 `uploads/`는 git에서 제외됩니다. `wiki/`는 제조사 문서를 정리한 내용이니 내 저장소를 공개할 때는 빼 주세요.
- 학습 사이트는 127.0.0.1에만 열립니다.
- 제조사 문서는 저작물이니 커밋하거나 배포하지 마세요.
- `.claude/settings.json`이 웹 접속, curl, git push, `raw/`·`gates/` 수정, `eval/` 읽기를 막습니다.
- 원본 템플릿의 게시(publish) 기능은 넣지 않았습니다.

## 출처

이 템플릿은 [Second Brain OS](https://github.com/undefined-ui/second-brain-os) (MIT, undefinedKi)의 볼트 구조와 스킬·명령·서브에이전트를 바탕으로 임베디드용 쪽 규칙, 게이트, 채점을 더한 것입니다. 원본 라이선스는 `UPSTREAM_LICENSE_second_brain_os.txt`에 있습니다.

라이선스: MIT (`LICENSE`).
