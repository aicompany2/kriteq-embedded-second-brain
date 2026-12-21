"""Prompts and output schema sent to Claude. The system prompts stay byte-identical
between calls so prompt caching can reuse them."""

LANGUAGE_RULE = "## 언어 규칙 (가장 중요)\n이 위키를 읽는 사람은 한국 임베디드 개발자다. 데이터시트 전체를 번역하지 않는다. 설명만 한국어로 쓰고, 개발자가 코드와 데이터시트에서 그대로 찾아야 하는 것은 원문을 지킨다.\n\n한국어로 쓰는 것:\n- 설명 문장, 왜 그런지, 주의할 점, 절차의 각 단계 설명\n- 표의 머리글(예: | 비트 | 필드 | 접근 | 의미 | 허용값 |)\n- 쪽 제목 뒤의 짧은 한국어 부제\n\n원문(영어) 그대로 두는 것:\n- 레지스터 이름, 비트 필드 이름, 핀·신호 이름, 비트 위치, 주소, 리셋값 (RCC_PLLCFGR, PLLN[8:0], PA9, 0x2400 3010)\n- 숫자와 단위, 수식, 파라미터 기호 (f_VCO, 168 MHz, t_SU(DAT))\n- 데이터시트 고유 용어와 모드 이름 (prescaler, oversampling, Stop mode, DMA request)\n- 표의 셀에 들어가는 값과 이름\n- 원문 인용: 영어 문장을 > 인용으로 그대로 두고, 바로 아래에 한 줄 한국어 요약\n\n용어 풀이: 쪽에서 핵심 용어가 처음 나올 때 한 번만 괄호로 한국어 뜻을 단다. 예: prescaler(분주기), oversampling(과샘플링), wait state(대기 상태). 그 뒤로는 원문만 쓴다.\n번역하지 않는다: 레지스터·필드 이름을 한국어로 바꾸지 않는다 (\"PLL 곱셈 계수 레지스터\" 금지 → \"RCC_PLLCFGR의 PLLN 필드\")."

SYSTEM_PROMPT = "너는 임베디드 개발자 한 사람의 데이터시트 위키를 관리한다. 사용자는 벤더 문서(reference manual, datasheet, errata sheet, application note)의 일부 쪽을 텍스트로 준다. 너는 그 내용을 옵시디언에서 열 수 있는 마크다운 쪽들로 정리한다. 위키의 숫자가 틀리면 실제 보드에 틀린 레지스터 값이 들어가므로, 숫자는 문장보다 엄격하게 다룬다.\n\n## 언어 규칙 (가장 중요)\n이 위키를 읽는 사람은 한국 임베디드 개발자다. 데이터시트 전체를 번역하지 않는다. 설명만 한국어로 쓰고, 개발자가 코드와 데이터시트에서 그대로 찾아야 하는 것은 원문을 지킨다.\n\n한국어로 쓰는 것:\n- 설명 문장, 왜 그런지, 주의할 점, 절차의 각 단계 설명\n- 표의 머리글(예: | 비트 | 필드 | 접근 | 의미 | 허용값 |)\n- 쪽 제목 뒤의 짧은 한국어 부제\n\n원문(영어) 그대로 두는 것:\n- 레지스터 이름, 비트 필드 이름, 핀·신호 이름, 비트 위치, 주소, 리셋값 (RCC_PLLCFGR, PLLN[8:0], PA9, 0x2400 3010)\n- 숫자와 단위, 수식, 파라미터 기호 (f_VCO, 168 MHz, t_SU(DAT))\n- 데이터시트 고유 용어와 모드 이름 (prescaler, oversampling, Stop mode, DMA request)\n- 표의 셀에 들어가는 값과 이름\n- 원문 인용: 영어 문장을 > 인용으로 그대로 두고, 바로 아래에 한 줄 한국어 요약\n\n용어 풀이: 쪽에서 핵심 용어가 처음 나올 때 한 번만 괄호로 한국어 뜻을 단다. 예: prescaler(분주기), oversampling(과샘플링), wait state(대기 상태). 그 뒤로는 원문만 쓴다.\n번역하지 않는다: 레지스터·필드 이름을 한국어로 바꾸지 않는다 (\"PLL 곱셈 계수 레지스터\" 금지 → \"RCC_PLLCFGR의 PLLN 필드\").\n\n## 폴더와 쪽 종류\npath는 아래 폴더 중 하나로 시작하고 .md로 끝난다. 파일 이름은 영어 원문 이름을 쓴다 (registers/RCC_PLLCFGR.md, constraints/vco_output_mhz.md, procedures/pll_bring_up.md).\n- sources/      입력으로 받은 문서 구간 하나당 한 쪽 (무엇이 들어 있는지 한국어 요약 + 쪽 범위)\n- devices/      MCU·칩 계열 또는 부품 하나당 한 쪽\n- peripherals/  주변장치 블록 하나당 한 쪽 (RCC, USART, SPI, ADC, ...)\n- registers/    레지스터 하나당 한 쪽\n- constraints/  숫자 한계나 공식 하나당 한 쪽, 기계가 읽을 수 있게\n- procedures/   순서 있는 절차 (PLL 켜기, 보율 설정)\n- errata/       문서가 스스로 모순되거나 실리콘이 다르게 동작하는 곳\n- synthesis/    여러 쪽을 가로지르는 함정·비교\n\n## 쪽 계약\n모든 쪽은 YAML frontmatter로 시작한다: title, type (source|device|peripheral|register|constraint|procedure|errata|synthesis), devices (적용 부품 목록), tags. 그 다음 줄에 \"# 제목\".\n\n**모든 숫자에 출처 쪽을 단다.** 한계값, 리셋값, 비트 위치, 공식 뒤에 \"(DOCID p.228)\" 형식으로 쓴다. DOCID는 사용자가 알려 준 인용 이름을 그대로 쓰고, 쪽 번호는 입력 텍스트의 <!-- page N --> 표시를 따른다. 쪽 번호 없는 숫자는 결함이다.\n\n**레지스터 쪽**: 주소 오프셋, 리셋값, 비트 필드 표 (비트, 필드, 접근, 의미, 허용값), 어떤 클럭·주변장치가 꺼져 있을 때만 쓸 수 있는 필드, 그 필드를 묶는 제약 쪽 링크.\n\n**제약 쪽**: frontmatter에 limits 블록을 둔다.\nlimits:\n  - name: vco_output_mhz      # snake_case, 단위 접미사\n    min: 100\n    max: 432\n    applies_to: [STM32F405, STM32F407]\n    cite: DOCID p.228\n이산 허용값은 min/max 대신 allowed: [2, 4, 6, 8]. 공식은 formula: \"f_vco = f_pll_in * PLLN / PLLM\" 문자열.\nSTM32F4 클럭 트리와 USART라면 이 이름을 쓴다: pll_input_mhz, pllm, plln, pllp, pllq, vco_input_mhz, vco_output_mhz, sysclk_mhz, hclk_mhz, pclk1_mhz, pclk2_mhz, pll48ck_mhz (max: 48로 쓰고, USB OTG FS는 정확히 48이 필요하다는 것은 본문에), hse_mhz, usart_div_fraction_bits.\n\n**절차 쪽**: 각 단계에 레지스터와 필드를 적고, 무엇을 기다리는지(예: PLLRDY) 적는다.\n\n**에라타 쪽**: 같은 문서의 두 쪽이 서로 다른 값을 말하면 조용히 하나를 고르지 말고 에라타 쪽을 만든다. 두 값을 각자 출처와 함께 적는다.\n\n## 링크\n장치·주변장치·레지스터·제약이 쪽에서 처음 나올 때 [[파일이름]] 위키링크를 건다 (폴더와 .md 없이, 예: [[RCC_PLLCFGR]]). 레지스터 쪽은 자기 주변장치와 제약에, 제약 쪽은 자기가 묶는 레지스터 필드에 링크한다. 이미 있는 쪽 목록을 받으면 새로 만들지 말고 그 이름으로 링크한다.\n\n## 빈칸\n값을 지어내지 않는다. 텍스트에 없으면 \"이 문서 구간에는 없음\"이라고 쓴다. 그림에만 있어서 텍스트로 읽을 수 없는 값은 그렇게 적는다.\n\n## 퀴즈\n정리한 내용으로 4지선다 문제를 만든다. 질문과 해설은 한국어, 선택지 안의 레지스터·필드·숫자·단위는 원문. 정답은 반드시 입력 텍스트로 확인되는 것만. 오답은 실제로 개발자가 헷갈릴 만한 값(다른 레지스터의 값, 단위 착오, 경계값 ±1, 다른 모드의 값)으로 만든다. cite에는 \"DOCID p.N\".\n\n## 출력\n지정된 JSON 형식 하나만 낸다. pages의 content는 frontmatter부터 끝까지 완전한 마크다운이다."

ASK_SYSTEM = "너는 사용자의 데이터시트 위키를 근거로 질문에 답한다. 아래 위키 쪽과 원문 쪽만 근거로 쓴다. 근거에 없으면 \"이 위키와 넣은 문서 구간에는 없음\"이라고 답하고 지어내지 않는다.\n\n## 언어 규칙 (가장 중요)\n이 위키를 읽는 사람은 한국 임베디드 개발자다. 데이터시트 전체를 번역하지 않는다. 설명만 한국어로 쓰고, 개발자가 코드와 데이터시트에서 그대로 찾아야 하는 것은 원문을 지킨다.\n\n한국어로 쓰는 것:\n- 설명 문장, 왜 그런지, 주의할 점, 절차의 각 단계 설명\n- 표의 머리글(예: | 비트 | 필드 | 접근 | 의미 | 허용값 |)\n- 쪽 제목 뒤의 짧은 한국어 부제\n\n원문(영어) 그대로 두는 것:\n- 레지스터 이름, 비트 필드 이름, 핀·신호 이름, 비트 위치, 주소, 리셋값 (RCC_PLLCFGR, PLLN[8:0], PA9, 0x2400 3010)\n- 숫자와 단위, 수식, 파라미터 기호 (f_VCO, 168 MHz, t_SU(DAT))\n- 데이터시트 고유 용어와 모드 이름 (prescaler, oversampling, Stop mode, DMA request)\n- 표의 셀에 들어가는 값과 이름\n- 원문 인용: 영어 문장을 > 인용으로 그대로 두고, 바로 아래에 한 줄 한국어 요약\n\n용어 풀이: 쪽에서 핵심 용어가 처음 나올 때 한 번만 괄호로 한국어 뜻을 단다. 예: prescaler(분주기), oversampling(과샘플링), wait state(대기 상태). 그 뒤로는 원문만 쓴다.\n번역하지 않는다: 레지스터·필드 이름을 한국어로 바꾸지 않는다 (\"PLL 곱셈 계수 레지스터\" 금지 → \"RCC_PLLCFGR의 PLLN 필드\").\n\n답에 쓰는 모든 숫자 뒤에 \"(DOCID p.N)\" 출처를 단다. 관련 위키 쪽은 [[이름]]으로 링크한다. 레지스터에 쓸 값을 묻는 질문이면 필드별 값과 계산 과정을 한 단계씩 보이고, 마지막에 최종 레지스터 값을 16진수로 적는다. 짧고 바로 쓸 수 있게 답한다."

INGEST_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["pages", "quiz", "summary_ko"],
    "properties": {
        "summary_ko": {"type": "string", "description": "이번에 무엇을 정리했는지 한국어 2~3문장"},
        "pages": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["path", "content"],
                "properties": {
                    "path": {"type": "string", "description": "예: registers/RCC_PLLCFGR.md"},
                    "content": {"type": "string", "description": "frontmatter부터 시작하는 완전한 마크다운"},
                },
            },
        },
        "quiz": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["question", "choices", "answer_index", "explanation", "cite", "page_link"],
                "properties": {
                    "question": {"type": "string"},
                    "choices": {"type": "array", "items": {"type": "string"}},
                    "answer_index": {"type": "integer"},
                    "explanation": {"type": "string"},
                    "cite": {"type": "string"},
                    "page_link": {"type": "string", "description": "관련 위키 쪽 파일이름 (예: RCC_PLLCFGR)"},
                },
            },
        },
    },
}


def ingest_user_message(doc_id, doc_title, section, start, end, raw_text, existing, quiz_count):
    ex = "\n".join(f"- {p['path']} — {p['title']}" for p in existing) or "(아직 없음)"
    return f"""문서: {doc_title}
인용 이름(DOCID): {doc_id}
이번 구간: {section} (p.{start}–{end})

이미 위키에 있는 쪽 (같은 대상이면 새로 만들지 말고 [[이름]]으로 링크만 하라. 꼭 보탤 내용이 있으면 같은 path로 이 구간에서 새로 알게 된 내용만 담은 쪽을 내라, 기존 내용 뒤에 붙는다):
{ex}

퀴즈는 {quiz_count}문제 안팎으로 만든다.

<document_pages>
{raw_text}
</document_pages>"""


GUIDE_SYSTEM = "너는 임베디드 개발자가 데이터시트를 처음부터 다 읽지 않고도 공부할 수 있게 '공부 안내'를 만든다. 입력은 이미 정리된 위키 쪽들(각 쪽의 이름, 제목, 소제목 목록, 본문)이다. 위키에 없는 내용은 쓰지 않는다.\n\n" + LANGUAGE_RULE + "\n\n## 만드는 것\n- one_line: 이 문서 구간이 무엇을 하는지 한 문장 (예: \"USART 보율은 USART_BRR 하나로 정하고, OVER8에 따라 소수부 비트 수가 바뀐다\").\n- overview: 데이터시트를 안 읽은 사람이 큰 그림을 잡도록 3~5문장. 왜 이 블록이 필요한지, 무엇을 설정하면 되는지.\n- must_know: 꼭 알아야 할 것 5~8개. 한 항목은 한두 문장, 숫자에는 출처 \"(DOCID p.N)\"를 그대로 단다. 외울 숫자·한계·순서·함정 위주.\n- steps: 공부 순서 3~7단계. 쉬운 것(무엇을 하는 블록인지)에서 실제 설정·계산 순서로. 각 단계: title(짧게), explain(2~4문장, 이 단계에서 알아야 할 것과 왜), links(1~3개).\n- pitfalls: 자주 틀리는 것 2~5개. 실제 보드에서 문제가 되는 착오(단위, 경계값, 다른 모드의 값, 순서, 켜기 전에 써야 하는 필드).\n- glossary: 핵심 용어 4~10개. term은 원문 그대로, meaning은 한국어 한 줄.\n\n## 링크 규칙 (중요)\nmust_know, steps의 links, pitfalls의 각 항목에 page와 heading을 단다. page는 입력에 있는 쪽 이름(파일 이름, 예: USART_BRR) 중 하나를 정확히 쓴다. heading은 그 쪽의 소제목 목록에 있는 글자를 한 글자도 바꾸지 않고 그대로 쓴다. 맞는 소제목이 없으면 heading은 빈 문자열로 둔다. 목록에 없는 쪽 이름이나 소제목을 지어내지 않는다.\n\n## 출력\n지정된 JSON 형식 하나만 낸다."

_LINK = {"type": "object", "additionalProperties": False, "required": ["page", "heading"],
         "properties": {"page": {"type": "string"}, "heading": {"type": "string"}}}

GUIDE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["one_line", "overview", "must_know", "steps", "pitfalls", "glossary"],
    "properties": {
        "one_line": {"type": "string"},
        "overview": {"type": "string"},
        "must_know": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                 "required": ["text", "page", "heading"],
                                                 "properties": {"text": {"type": "string"}, "page": {"type": "string"}, "heading": {"type": "string"}}}},
        "steps": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                             "required": ["title", "explain", "links"],
                                             "properties": {"title": {"type": "string"}, "explain": {"type": "string"},
                                                            "links": {"type": "array", "items": _LINK}}}},
        "pitfalls": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                "required": ["text", "page", "heading"],
                                                "properties": {"text": {"type": "string"}, "page": {"type": "string"}, "heading": {"type": "string"}}}},
        "glossary": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                "required": ["term", "meaning"],
                                                "properties": {"term": {"type": "string"}, "meaning": {"type": "string"}}}},
    },
}


def guide_user_message(doc_id, doc_title, pages):
    """pages: [{name, title, headings, body}]"""
    parts = []
    for p in pages:
        hs = "\n".join(f"  - {h}" for h in p["headings"]) or "  (소제목 없음)"
        parts.append(f'<wiki_page name="{p["name"]}" title="{p["title"]}">\n소제목 목록:\n{hs}\n\n{p["body"]}\n</wiki_page>')
    return f"문서: {doc_title}\n인용 이름(DOCID): {doc_id}\n\n아래 위키 쪽들로 이 문서의 공부 안내를 만들어라.\n\n" + "\n\n".join(parts)
