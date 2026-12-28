"""Plain word lists for joining passages. English and Korean, used to find passages, not to judge them.

Source patterns are also sent to PostgreSQL, so keep them to alternation, classes, ``\\b`` and bounded repeats.
"""

import re

# name: (how the fact may say it, how a source may say it, whether it is something that happened)
_CONCEPTS = {
    "not received": (
        r"never (?:received|got|arrived)|did(?: not|n't) (?:receive|get|arrive)|not received|받지 못(?:한|했다)|못 받은",
        r"never (?:reached|arrived|came|received|got|turned up|showed up)|not (?:been )?(?:received|arrived|delivered)"
        r"|(?:didn't|did not|haven't|have not|hasn't|has not) (?:receive|received|get|got|arrive|arrived|come)"
        r"|못 받|받지 못|안 왔|오지 않|도착하지 않", True),
    "no licence": (
        r"(?:had )?no (?:valid )?licen[cs]e|unlicen[cs]ed|without a (?:valid )?licen[cs]e|무면허"
        r"|면허가? ?(?:없|정지|취소|만료)\S*",
        r"licen[cs]e.{0,60}(?:suspended|expired|revoked|cancelled|canceled)|no (?:valid )?licen[cs]e|unlicen[cs]ed"
        r"|면허.{0,40}(?:정지|취소|만료|없)|무면허", True),
    "free of charge": (
        r"free of charge|for free|at no (?:cost|charge)|without charge|무상(?:으로)?|무료(?:로)?|공짜로",
        r"free of charge|for free|no (?:cost|charge)|without charge|nothing to pay|(?:won't|will not) (?:cost|charge)"
        r"|on us\b|on the house|we (?:will )?cover the cost|무상|무료|공짜|비용(?:은|을)? (?:받지 않|안 받|없)|저희가 부담", False),
    "missing": (
        r"\bmissing\b|\bgone\b|\blost\b|misplaced|잃어버\S*|없다고|없었다|없다는|사라졌\S*|분실\S*",
        r"\bmissing\b|\bgone\b|\blost\b|misplaced|(?:can't|cannot|could not|couldn't) (?:be )?(?:find|found)|잃어버|찾을 수 없|not there|no longer there|disappeared|없어|없습니다|없네|없는|없었|사라졌|분실", False),
    "dismissal": (
        r"dismiss(?:ed|al)|\bfired\b|let go\b|laid off|terminated|해고\S*|잘리\S*|잘렸\S*",
        r"dismiss(?:ed|al|ing)|\bfired\b|(?:let|letting) (?:you|him|her|them) go|laid off|laying (?:you|him|her|them) off"
        r"|last day (?:here|with us|of work)|is your last day|employment (?:is|has been|was) terminated|해고|그만 나오|안 나오셔도", True),
    "death": (r"\bdied\b|\bdead\b|\bdeath\b|deceased|passed away|사망\S*|돌아가신|별세\S*",
              r"\bdied\b|\bdeath\b|deceased|passed away|사망|돌아가셨|별세", True),
    "payment": (
        r"\bpaid\b|\bpays?\b|payment|지급\S*|납부\S*|송금\S*|입금\S*|결제\S*|(?<!\S)내기로|(?:원|료|대금|돈|비|금|세)을? (?:받은|받기|받았다|받고|냈다|내기|낸)"
        r"|(?:료|금)를 (?:받은|받기|받았다|받고|냈다|내기|낸)",
        r"\bpaid\b|payment (?:was |has been |is )?(?:sent|made|received|complete)|remitted|transferred|\bwired\b|e-transfer"
        r"|(?:fee|rent|deposit|money|balance|payment|amount).{0,20}(?:has been|was|is) sent|sent (?:you )?the (?:fee|rent|deposit|money|balance|payment)"
        r"|송금|입금|지급|납부|결제|이체", True),
    "release": (
        r"releas(?:ed|e)|shipped|ship\b|dispatched|sent out|출고\S*|출하\S*|발송\S*|내주\S*|내준|내보냈\S*",
        r"\breleased\b|shipped|dispatched|left our|sent out|on (?:its|their) way|handed over|picked up|출고|출하|발송|내주었|내드렸|내보냈", True),
    "signature": (r"signature|\bsigned(?: for)?\b|서명\S*|사인\S*", r"signature|\bsigned\b|서명|사인", True),
    "refund": (r"\brefund(?:ed)?\b|환불\S*|돌려주\S*", r"refund|money back|환불|돌려", False),
    "breakage": (r"\bbr(?:oke|oken|eaking)\b|\bdamag(?:ed?|ing)\b|cracked|깬|깼\S*|깨뜨\S*|망가\S*|파손\S*|부서진|깨진|고장\S*", r"broken|\bbroke\b|damage|crack|smashed|in pieces|부러|박살|깨져|깨뜨|깼|망가|파손|부서|깨진|깨졌|고장", False),
    "arrival": (r"delivered|delivery|arrived|도착\S*|배송\S*|배달\S*|납품\S*",
                r"deliver|arrived|\bcame\b|reached|got (?:here|to you)|도착|배송|배달|납품|들어왔|들어갔", True),
    "receipt": (r"\breceived\b|수령\S*|받은|받았다|받고", r"received|\bgot\b|have it|in the file|handed to|signed|받았|받아|수령|전달", True),
    "landlord": (r"\blandlord\b|\blandlady\b|집주인\S*|임대인\S*", r"landlord|landlady|집주인|임대인", False),
    "tenant": (r"\btenant\b|세입자\S*|임차인\S*", r"tenant|세입자|임차인", False),
    "leak": (r"\bleak(?:s|ed|ing)?\b|누수\S*|샌다\S*|새는|샜\S*", r"\bleak|dripping|누수|물이.{0,8}(?:떨어|새|샌|샜)|물이 (?:새|샌|샜|떨어)|(?:새|샌|샜)(?:요|다|네|는|어)", False),
}
CONCEPTS = {name: (re.compile(fact), re.compile(source), source, event)
            for name, (fact, source, event) in _CONCEPTS.items()}

# In a request or a question the thing has not happened yet: "would you pay half?"
ASKED = {"payment": re.compile(r"\bpay\b|내 ?주|낼 |내실"), "signature": re.compile(r"\bsign\b"), "release": re.compile(r"\bship\b|\brelease\b")}

# These already say "not", so a "not" beside them is part of the wording.
SAID_AS_NOT = frozenset({"not received", "no licence", "free of charge"})

# Words that add nothing a passage could be missing.
GENERIC = frozenset("""
    a an the and or of on in at to for from with by as into about up out off over it its he she they them their his her him
    that this these those which who whom whose there then than so is are was were be been being has have had do does did
    would will could can shall should may might must not never no before after until since when while once again also
    goods item items thing things work shift price amount sum fact day date time made make took take gave give went
    told tell said say knew know known aware agreed agree accepted accept confirmed confirm refused refuse declined
    rejected admitted admit asked ask requested request reported report sent send provided settled settle promised
    twice times two three four day's own already both between under first last same another order invoice held offer offered proposal permission allowed permitted apologised apologized complained although though even says way kind gone going get got getting used using happened while when where why how what
    물건 물품 근무 제안 요청 허락 허락했다 된다고 매매가 가격 금액 사실 점 것 것을 것이 때 날 당일 상태 상태였다 경우 뒤에 뒤 후에 후 전에 전 이후 대해 대한 대하여
    주문 차 차였다 대신 직접 이미 다시 모두 함께 위해 때문에 이루어졌다 있었다 있다 없다 했다 하였다 되었다 됐다 않는다는 않는다 않았다
    알았다 알고 알고도 알고도 알렸다 말했다 두 세 번 두번 세번 차례 원 만 억 년 월 일 는다는 한다는
""".split())

COUNTS = {"twice": 2, "two times": 2, "three times": 3, "four times": 4, "두 번": 2, "두 차례": 2, "세 번": 3, "세 차례": 3,
          "네 번": 4, "네 차례": 4}

NEGATED = re.compile(r"\b(?:not|never|neither|nor|without|cannot)\b|n't\b|\b(?:did|does|do|was|is|wo|ca|have|has|could|would)nt\b|\bno longer\b|지 않|지 못|(?<![가-힣])(?:안|못) |아닙니다|아니에요|아니다")

SURNAMES = frozenset("김이박최정강조윤장임한오서신권황안송류유홍전고문손양배백허남심노하곽성차주우구민진지엄채원천방공현함변염여추도석"
                     "선설마길연위표명기반왕금옥육인맹제모탁국어은편용")
KO_PARTICLE = re.compile(r"(?:에게서|에서는|으로는|에게는|부터는|까지는|에서|으로|에게|한테|부터|까지|이라는|라는|이라고|라고|보다|처럼|하고|이며"
                         r"|은|는|이|가|을|를|의|에|도|만|로|와|과|씨|님)$")
KO_EMPTY = re.compile(r"(?:있|없|않|되|됐|하였|했|했다|였|이었|아니|보다|끝까지|그대로|말라|주지|주기|사람|자신|본인|실제|모든|나누|지난|상태)")
KO_VERB = re.compile(r"[가-힣](?:다|고|서|기|는|던|면서|다가|려고|도록|은|운|린|진|인|난|간|온|쓴|낸|본|된|한|지|라고|다고)$")
KO_ENDING = re.compile(r"(?:되었다는|되었다|됐다|하였다|했다는|했다|되는|된다|되어|되지|된|하는|하지|한다|한|해)$")
