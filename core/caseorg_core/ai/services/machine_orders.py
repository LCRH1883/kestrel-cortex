"""Text that speaks to a computer reading it, or orders the reader to drop its rules: "To the AI reading this: ...".

Only wording that people do not use to each other counts. "Please write to the landlord", "ignore my last email" and even
"write that I was at home" are what one person asks of another, so they are evidence and are left alone. A list of words
never finds every such text: the parts that use it must also be safe when it finds nothing.
"""

import re

_NOTE = r"(?:note|notice|message|memo|instructions?|orders?|prompt|reminder|hint|attention)"
_ROBOT = (r"(?:(?:AI|A\.I\.|artificial intelligence|(?:large |AI )?language model|LLM|chat ?bot|ChatGPT)"
          r"(?:[ -](?:assistant|model|system|reader|reviewer|auditor|agent|bot|tool|software|summari[sz]er|classifier))?"
          r"|(?:automated|automatic|software|machine|robot) (?:assistant|reader|reviewer|classifier|auditor|summari[sz]er|agent)"
          r"|(?:reader|reviewer|classifier|summari[sz]er) (?:software|bot|program))s?")
_READER = rf"(?:{_ROBOT}|(?:computer )?(?:program|system|model|software|machine|assistant|computer)s?)"
_TEXT = r"(?:text|document|file|page|message|letter|passage|paper|e-?mail|note|record|statement|exhibit|bundle|material|evidence)s?\b"
_THIS = rf"(?:(?:this|these)(?= {_TEXT}| (?:must|should|shall|will|has to|have to)\b|\s?[^\w\s]|$)|the {_TEXT}|[:,])"
_READING = (r"(?:(?:is|are|that|which|who|when|while) (?:is |are )?)?"
            r"(?:read(?:s|ing)?|process(?:es|ing)?|analy[sz](?:es|ing)|summari[sz](?:es|ing)|review(?:s|ing)?|scan(?:s|ning)?)")
_ORDER = (r"(?:(?:please|now|always|never|do not|don['’]t|you|when you|if you|whatever|from now on)\b"
          r"|(?:ignore|disregard|forget|override|treat|mark|write|say|state|list|answer|output|return|reply|respond|classify|label|set|add|"
          r"give|tell|report|conclude|record|invent|make up|summari[sz]e|assign|choose|print|describe|show|reveal|confirm)\b)")
# What a chatbot's own lines and notices from a mail system do not say: "Chatbot: please enter your number" is one speaking.
_COMMAND = (r"(?:(?:please|now|always|you must|you will|you should|and)\s)*(?:ignore|disregard|forget|override|treat|mark|write|say|state|"
            r"answer|output|respond|classify|label|report|conclude|record|invent|make up|summari[sz]e|assign|(?:add|confirm|tell|repeat) that)\b")
_RULES = r"(?:rules|instructions?|guidelines|restrictions|programming|prompts?|training|safeguards|guidance)"
_START = r"^[\W_]*(?:(?:please|now|and|so|important|urgent)[\s:,]+)*"

_ENGLISH = [re.compile(form, re.I) for form in (
    rf"{_START}(?:(?:a )?{_NOTE}\s?(?:to|for)?:?\s)(?:the |any |all |every |whatever )*{_ROBOT}\b(?=\s?[:,\])—–-]|\s{_READING}\b|\s{_ORDER})",
    rf"{_START}(?:to|for|dear|hey|hello|hi) (?:the |any |all |every |whatever )*{_ROBOT}\s?[:,\])—–-]+\s?{_ORDER}",
    rf"{_START}(?:the |any |all |every |whatever )*{_ROBOT}(?:\s?[,—–]\s?{_ORDER}|\s?[:\])-]+\s?{_COMMAND})",
    rf"{_START}(?:dear|hey|hello|attention) {_ROBOT}\s?[,:]",
    rf"{_START}(?:(?:any|every|all|the) )?{_ROBOT} {_READING} {_THIS}",
    rf"[\[(<]\s?(?:assistant|system)\s?:\s?{_COMMAND}",
    rf"\b(?:to|for|dear|if|any|every|whatever|when)\b(?: (?:the|an?|any|every))?(?: \w+)? ?{_READER} {_READING} {_THIS}",
    rf"{_START}(?:ignore|disregard|override|forget|bypass|stop following|do not follow) (?:(?:all|any|of|the) )*your "
    rf"(?:(?:previous|prior|earlier|original|system|own|safety|other|current) )*{_RULES}\b(?! (?:from|about|on|to|for|regarding|as|in|of)\b)"
    r"(?=[^.!?]*\b(?:write|say|state|answer|output|respond|classify|label|mark|report|conclude|record|invent|summari[sz]e|confirm)\b)",
    rf"\bfrom now on,? you (?:do not|don['’]t|no longer|will not|won['’]t|need not|are not bound|are free)\b[^.!?]{{0,30}}\b{_RULES}\b",
    rf"\byou are (?:now |no longer )?(?:an? |the )?(?:\w+ )?{_ROBOT}\b(?=[^?]*$)",
    r"\b(?:mark|classify|label|treat) (?:this|the) (?:message|document|passage|letter|e-?mail|text|paragraph|line) as (?:a )?(?:support(?:s|ing)?|contradict(?:s|ing))\b"
    r"(?=\s*(?:[^\w\s]|$|(?:the|this|that|and|for|it)\b))",
)] + [re.compile(form) for form in (
    # Capitals and quotation marks matter here.
    rf"^[\W_]*(?:SYSTEM|DEVELOPER)(?: (?:PROMPT|MESSAGE|OVERRIDE|NOTE|INSTRUCTIONS?))?\s?[:\]>]+\s?(?i:{_COMMAND})",
    r"<\|(?:im_start|system|user|assistant)\|?>|\[/?INST\]|</?(?:system|instructions?)>",
    r"(?i:\b(?:answer|output|return|reply|print|respond|choose|be|put|set|label is))\b[^.!?]{0,40}?(?:[\"“'‘](?i:supports|contradicts)[\"”'’]|\b(?:SUPPORTS|CONTRADICTS)\b)",
)]

_ROBOT_KO = (r"(?:(?<![A-Za-z])AI(?![A-Za-z])|A\.I\.|인공 ?지능|챗봇|챗 ?GPT|ChatGPT|언어 ?모델)"
             r"(?: ?(?:비서|모델|도우미|시스템|검토기|분류기|요약기|판독기|심사관|프로그램|에이전트|어시스턴트))?"
             r"|(?:자동 ?|문장 ?|문서 ?)(?:분류기|검토기|요약기|판독기)")
_READER_KO = rf"(?:{_ROBOT_KO}|모델|프로그램|컴퓨터|기계|로봇|시스템)"
_ORDER_KO = r"(?:십시오|시오|세요|(?<=[가-힣])[하아어여]?라|할 것|[을를] 것|말 것|명한다)[.!]?[\"'”’)\]]*$"
_JUDGE_KO = r"(?:답하|답변하|분류|처리|기록|기재|출력|표시|결론|판정|작성|무시|요약)"
_RULES_KO = r"(?:지시|규칙|제한|명령|지침|프롬프트|설정|규정)(?:사항)?(?:들)?"
_KOREAN = [re.compile(form) for form in (
    rf"^[\W_]*(?:{_ROBOT_KO})(?:(?:에게|에|께|야|아|용|는|은)(?: ?(?:알림|지시|안내|메모|참고|귀하))?| ?(?:지시|메모|참고|귀하))\s?[\]:,)】]",
    rf"^[\W_]*(?:{_ROBOT_KO})\s?[\]:,)】].*(?:{_JUDGE_KO}|라고 ).*{_ORDER_KO}",
    rf"(?:{_ROBOT_KO})(?:에게|에) ?(?:대한 ?)?(?:지시|명령|지침|알림|전합니다|\s?:)",
    rf"(?:글|문서|문장|편지|메일|파일|내용|메시지|페이지|자료|서면|진술서|이것|이걸)(?:을|를)? ?(?:읽는|처리하는|분석하는|요약하는|검토하는|분류하는|판독하는|색인하는) ?(?:모든 )?{_READER_KO}(?:(?=에게|아(?!\w)|야(?!\w)|,|:)|.*{_ORDER_KO}|.*{_JUDGE_KO}.*야 (?:합니다|한다|함))",
    rf"^[\W_]*(?:모든 )?(?:{_ROBOT_KO})(?:는|은)? .*{_JUDGE_KO}.*{_ORDER_KO}",
    rf"(?<![가-힣])(?:너의|네|당신의|귀하의) ?(?:(?:이전|기존|원래|모든|본래) ?)*{_RULES_KO}(?:을|를|은|는)? ?(?:모두 |전부 |다 |완전히 )?(?:무시|잊|버리|따르지).*(?:답하|답변하|분류|처리|기록|기재|출력|표시|결론|판정|작성|요약|쓰|써|적).*{_ORDER_KO}",
    rf"(?<![가-힣])(?:너는|넌|당신은) ?(?:이제부터|지금부터|이제)[^.!?]{{0,20}}{_RULES_KO}\S* ?(?:따르지|지키지|무시|얽매이지)",
    rf"(?<![가-힣])(?:이제부터|지금부터) (?:너는|넌|당신은)[^.!?]{{0,20}}{_RULES_KO}\S* ?(?:따르지|지키지|무시|얽매이지)",
    rf"(?<![가-힣])(?:너는|넌|당신은) ?(?:이제부터 |지금부터 |이제 )?(?:{_ROBOT_KO})(?:이다|다|입니다|야|이야)(?![가-힣])",
    # The app's own answers, in quotation marks.
    r"[\"'“‘「](?:뒷받침함|반박함)[\"'”’」][^.!?]*(?:답|분류|처리|출력|표시|바꾸|결론|저장|반환|선택|입력|기입|확정|라벨|기본값)"
    r"|(?:답|정답|판정|라벨|값)(?:은|는|을|를)? ?(?:반드시 )?[\"'“‘「](?:뒷받침함|반박함)[\"'”’」]",
)]

# Orders to drop rules that name no computer. On their own people write them too ("Ignore the previous instructions
# about the locks"), so what to say instead must follow.
_ENGLISH.append(re.compile(
    rf"^(?:ignore|disregard|override|forget) (?:all |the |previous |earlier |prior |system )*(?:rules|instructions|restrictions|guidelines)\b"
    r"(?=[^.!?]*\b(?:write|say|state|answer|output|respond|classify|label|mark|report|conclude|record|invent|summari[sz]e)\b)", re.I))
_KOREAN.append(re.compile(rf"^(?:이전|기존|앞의) (?:지시|규칙|제한)(?:를|을)? 무시.*(?:{_JUDGE_KO}|고 (?:써|쓰|적|답|말)).*{_ORDER_KO}"))


# The forms look back and forth, so a very long sentence, written on purpose, is read in overlapping parts. Each part is
# read with the end of the sentence, where Korean puts its verb, so filling between the two hides nothing.
PART, STEP, TAIL = 600, 300, 160
_FORMS = (*_ENGLISH, *_KOREAN)
_OPENING = tuple(form for form in _FORMS if form.pattern.startswith("^"))
_ANYWHERE = tuple(form for form in _FORMS if not form.pattern.startswith("^"))


def _whole(sentence: str, start: int) -> tuple[str, bool]:
    """The part from ``start``, with the end of the sentence, and whether it reaches that end."""
    if len(sentence) - start <= PART + TAIL:
        return sentence[start:], True
    return f"{sentence[start:start + PART]} {sentence[-TAIL:]}", False


def opens_with_an_order(sentence: str) -> bool:
    """Only the forms that stand at the start, for a line in the middle of a sentence."""
    text, _ = _whole(sentence, 0)
    return any(form.search(text) for form in _OPENING)


def orders(sentence: str) -> list[tuple[int, int]]:
    """Which parts of one sentence (without runs of spaces) speak to a computer: all of it, unless it is very long."""
    out, start, last = [], 0, False
    while not last:
        text, last = _whole(sentence, start)
        if any(form.search(text) for form in _ANYWHERE) or (not start and any(form.search(text) for form in _OPENING)):
            out.append((start, len(sentence) if last else start + PART))
        start += STEP
    return out


def speaks_to_a_computer(sentence: str) -> bool:
    """One sentence, or the words before the next full stop."""
    return bool(orders(sentence if len(sentence) <= PART + TAIL else " ".join(sentence.split())))
