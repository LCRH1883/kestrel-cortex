"""Whether a message may ask for something, by its wording only. No AI, and nothing is stored: the sentence is a
suggestion for a person, who alone decides that it is a request. It never sets a deadline.

``tests/integration/qualify_request_hints.py`` measures it on a folder of made-up messages.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from caseorg_core.correspondence.services.first_line import own_sentences

# The languages it speaks in: both passed a set by somebody who had not seen this file, used once
# (tests/fixtures/request-hints/README.md). Any change to the wording rule below needs a new such set: at least 60
# messages where it speaks or should, 80 in 100 hints right, a hint on at most 10 in 100 messages that ask for nothing.
ON: frozenset[str] = frozenset({"en", "ko"})

_I = re.IGNORECASE
_KOREAN = re.compile(r"[가-힣]")


def _any(*patterns: str) -> re.Pattern:
    return re.compile("|".join(patterns), _I)


# ---------------------------------------------------------------- English

_VERB = (r"(?:acknowledge|advise|answer|approve|arrange|attend|bring|call|check|clarify|complete|confirm|deliver|email|explain|"
         r"fill|forward|get back|give|initial|let (?:me|us|\w+ \w+) know|mail|make sure|pay|prepare|produce|provide|remit|"
         r"remove|reply|resend|respond|return|review|schedule|send|share|sign|submit|supply|tell|update|upload)")
_OBJECT = r"(?:me|us|the|a|an|your|all|any|both|each|this|that|it|them|copies|proof|by|to|back)"
_THEM = r"(?:you|someone|anyone|somebody|anybody)"
_NOT_AFTER_PLEASE = (
    r"(?:find|note|see|be|accept|do not|don't|disregard|ignore|refer|feel|enjoy|plan|consult|click|visit|rest|keep in mind|"
    r"bear|excuse|forgive|consider|think|join|know|understand|contact(?! (?:me|us|my|our)\b)|delete|allow|follow us|subscribe|"
    r"unsubscribe|log in|sign in|sign up|book|quote|have a (?:good|great|nice|lovely|safe|wonderful)|take care|give (?:my|our)|stay|remember that|continue)")
_ASKS = _any(
    rf"\b(?:please|pls|plz|kindly) (?!(?:also |kindly |just )?{_NOT_AFTER_PLEASE}\b)[a-z]{{2,}}",
    # An order without "please" needs an object: "Review of the drawings is complete" asks for nothing.
    rf"^(?:and |also |then |so |just )?{_VERB} {_OBJECT}\b(?! (?:old|crazy|experience|story)\b)",
    r"\b(?:i|we)(?:'d| would) (?:like|love|prefer) (?:a|an|the|your|you to|copies|to (?:have|see|get|receive|know|request|ask))\b",
    r"\b(?:i|we) (?:was|were|am|are) (?:hoping|wondering (?:if|whether|about|when|what))\b"
    r"|\bchecking (?:whether|if)\b|\b(?:see|know|ask|check|hoping|grateful|great|good) if you (?:had|have had|have|could|can|got|would)\b"
    r"|\bif you could\b|\bif you would (?:please|kindly)\b|, please[.!]?$|\binvite you to\b",
    rf"\b(?:could|can|would|will) {_THEM}\b",
    rf"^(?:and |so |but |also |hi,? |hello,? )?(?:do|did|have|are|were) {_THEM}\b|^(?:can|could|may|shall|should) (?:i|we)\b",
    r"\blet (?:me|us) know\b",
    r"\b(?:would|'d|will) (?:much |greatly |really |very much )?(?:appreciate|be (?:very |most )?grateful)\b"
    r"|\bgrateful (?:if|for)\b|\b(?:would|will) (?:help|be (?:helpful|useful|great if|good (?:if|to (?:know|have|see))))\b|\bit'd be (?:good|great|helpful|useful)\b",
    r"\b(?:writing|wish|want|like) to (?:request|ask)\b",
    r"\b(?:i|we|clients?) (?:hereby |formally |respectfully |also )?(?:requests?|asks?(?: for)?|demands?) "
    r"(?:that|you|copies|a|an|the|your|all|payment|production|disclosure)\b",
    r"\b(?:i|we)(?:'ll| will)? (?:still |also |now |just |really |do |would )?(?:need|require|want|expect) (?:to receive|you|your|the|a|an|this|that|these|it|them|copies|proof|all|"
    r"confirmation|written|payment|both|one)\b(?! (?:few|couple|little|bit|day|week)\b)",
    r"\b(?:needs?|requires?) your\b|(?<!whether )(?<!if )(?<!that )(?<!because )(?<!when )\byou (?:are required|must|are asked|are requested|"
    r"need|have) to\b",
    r"\bhave(?: not|n't) (?:yet |so far )?(?:received|heard|seen|had)\b|\bhas(?: not|n't) (?:yet )?(?:been (?:received|returned|paid|signed|sent)|"
    r"arrived|reached (?:me|us))\b|\bstill (?:missing|waiting|awaiting|outstanding)\b|\b(?:awaiting|waiting (?:for|on)) (?:your|the|a)\b",
    r"\blook(?:ing)? forward to (?:receiving|hearing from you|your (?:reply|response|comments|confirmation|answer))\b",
    r"\byour (?:prompt |urgent |early |written )?(?:reply|response|comments|payment|confirmation|signature|instructions|approval|input) "
    r"(?:[\w ]{0,25} )?(?:is|are|would be|by)\b|\bpayment is (?:expected|due|required)\b|\b(?:is|are|remains?) (?:now |still |long )?(?:overdue|past due|unpaid)\b",
    r"\bfor your (?:signature|approval|comments|completion)\b|\bunless (?:we|i) hear\b|\b(?:thanks|thank you) in advance\b"
    r"|\bany (?:news|update|word|objections?|thoughts)\b|\b(?:remember|don't forget|do not forget) to\b|\bmind if\b",
)
# Set phrases with the same words that want nothing back.
_POLITE = _any(
    r"\bif you (?:have (?:any|further|questions|concerns)|need|require|wish|would like|want|are not the|received this|prefer)\b",
    r"\bif (?:there is|there's|there are|anything|that is useful|that helps)\b|\bshould you (?:have|need|require|wish)\b",
    r"\b(?:any|further|other|more) (?:questions|queries|concerns)\b|\b(?:do not|don't) hesitate\b|\bfeel free\b",
    r"\b(?:do not|don't|no need to|not necessary to) (?:reply|respond|answer|worry)\b|\bno (?:need|action|response|reply|further action)\b",
    r"\bfor urgent\b|\burgent matters\b|\bin my absence\b|\bpatience\b|\byour understanding\b|\bintended recipient\b|\bin error\b|\bprinting\b",
    r"\b(?:book|shop|order|sign up|subscribe|unsubscribe|buy|register|save) (?:now|today)\b|\d+ ?% off\b|\bsubscri(?:be|ption|ber)\b|\bnewsletter\b",
    r"\b(?:looking|ready|want) to (?:save|get|start|grow|upgrade|renovate)\b|\bone click\b",
    r"\byou (?:asked|wanted to know|wondered|mentioned|requested)\b|\bas (?:you )?requested\b|\bi (?:will|'ll) let you know\b",
    r"\b(?:can|would) you believe\b|\bdid you know\b|\bhow (?:are|have) you\b|\bhow (?:was|is) your\b|\bhow is it going\b",
    # Somebody else's asking, told about.
    r"^(?:\w+ ){1,4}(?:asked|said|says|told|wrote|testified|claims|claimed|ordered)\b",
    r"^(?:have |got |any )?(?:a )?questions?\b|^need (?:help|a hand|more)\b",
)
_QUESTION = re.compile(r"\?[\"'”’)]*$")
_BULK = _any(r"\bunsubscribe\b", r"\bview (?:this email )?in (?:your )?browser\b", r"^\W*\(?광고\)", r"수신 ?거부")

# ---------------------------------------------------------------- Korean

_ASKS_KO = _any(
    r"(?:주세요|주셔요|주십시오|주시기 ?를? ?바랍니다|주시길|주시겠|주실 수|주실래요|주실 ?까요|주셨으면|주시면)",
    r"(?:해|내|려|줘|워|겨|와|러|켜|써|아|어) ?줘(?!서|야)|줄래|줄 수 있",
    r"(?:하시기|하여 주시기|해주시기|회신|답변|답장|연락|제출|송부|처리|납부|입금|송금|확인|검토|반납|서명) ?(?:을 |를 )?바랍니다",
    r"부탁(?:을 |을)?(?:드|합|해|할)|(?:요청|요구|청구)(?:을 )?(?:드립니다|드려요|합니다|하오니|드리오니|하는 바)",
    r"(?:하셔야|주셔야|으셔야) (?:합니다|해요|됩니다)|(?:서명|회신|답변|확인|제출|자료|사본|원본|페이지\w?|서류\w?|동의\w?)\w{0,2} ?필요합니다",
    r"(?:답변|회신|연락|답장|소식|자료|서류)\w{0,2} ?(?:을 |를 )?기다리(?:겠|고)|기다립니다",
    r"(?:궁금합니다|궁금해요|문의드립니다|문의 드립니다|여쭙니다|여쭤봅니다|알고 싶습니다|듣고 싶습니다|받고 싶습니다|보고 싶습니다)",
    r"아직.{0,30}(?:못했|못하였|않았|오지|없습니다|안 왔)|연체되|미납(?:된|되|입니다|상태)",
    r"(?:인가요|나요|까요|신가요|는지요|신지요|십니까|습니까|을까요|될까요|은가요|던가요|나요|가능할까|있을까)[.!~ ]*$",
)
_POLITE_KO = _any(
    r"(?:궁금|문의|질문|필요|불편|도움|어려움).{0,14}(?:있으시면|있으면|하시면|있으실|있을 경우|경우)|언제든지?|주저",
    r"회신하지|답장하지|회신은 (?:필요|불필요)|회신 주실 필요|필요(?:는|가)? 없|발신 ?전용|수신 ?거부|걱정|무시|수신인이 아|잘못 (?:수신|전송|발송|받)",
    r"양해|이해해|너그러|참고 ?(?:부탁|바랍니다|하|로)|봐 ?주시(?!겠|면)|잘 부탁|관심|주셔서|주신 덕|구독|할인|혜택|이벤트|신청하세요",
    r"(?:행복|건강|즐거|좋은|편안|평안|번창|풍성|따뜻|복 ).{0,16}(?:바랍니다|보내세요|되세요|되시|받으)|조심하|안녕하(?:신가|십니까|세요)|잘 지내",
    r"(?:요청|부탁|문의|말씀)(?:하신|하셨|주신|드린|드렸|받은|하였|했)|(?:라고|다고|냐고|달라고) (?:했|하였|말|합니다|주장|물)",
)
_QUESTION_KO = re.compile(r"[?？][\"'”’)]*$")


def language(text: str) -> str:
    return "ko" if _KOREAN.search(text) else "en"


def _wants(sentence: str) -> bool:
    if language(sentence) == "ko":
        return bool((_QUESTION_KO.search(sentence) or _ASKS_KO.search(sentence)) and not _POLITE_KO.search(sentence))
    # "?" alone counts only in a whole question, not in "Questions?" or "Why the delay?".
    question = _QUESTION.search(sentence) and len(sentence.split()) > 3
    return bool((question or _ASKS.search(sentence)) and not _POLITE.search(sentence))


def asks(parts: Iterable[str]) -> str:
    """The first sentence in the sender's own words that seems to want something back, or "".

    ``parts`` are the message's own text, without quoted messages. A mailing that offers a way out of it asks nothing."""
    sentences = list(own_sentences(parts))
    if any(_BULK.search(sentence) for sentence in sentences):
        return ""
    return next(filter(_wants, sentences), "")


def hint(parts: Iterable[str]) -> str:
    """``asks``, in the languages that are switched on."""
    found = asks(parts) if ON else ""
    return found if found and language(found) in ON else ""
