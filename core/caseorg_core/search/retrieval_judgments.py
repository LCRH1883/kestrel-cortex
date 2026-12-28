"""Synthetic evidence and manually judged queries for bilingual retrieval qualification."""

# Each row contains a relevant passage, a related but irrelevant passage, and four
# English and four Korean queries whose answer is supported by the relevant passage.
# Rows alternate English and Korean source passages, starting with English.
SCENARIOS = (
    (
        "The mechanic replaced the faulty thermostat because the engine overheated after five minutes.",
        "The mechanic replaced a cracked brake hose after the pedal lost pressure.",
        ("What caused the motor to run too hot?", "Which part was changed to control engine temperature?",
         "How did the shop address the overheating?", "Why did the engine heat up shortly after starting?"),
        ("엔진이 금방 과열된 원인은?", "차량 온도를 조절하기 위해 교체한 부품은?",
         "정비소는 발열 문제를 어떻게 해결했나요?", "시동 직후 엔진이 뜨거워진 이유는?"),
    ),
    (
        "공급업체는 냉동 창고의 전기가 끊겨 녹아 버린 식품을 모두 폐기했다.",
        "공급업체는 창고에 도착한 상온 보관 식품의 수량을 확인했다.",
        ("Why were the frozen groceries thrown away?", "What went wrong with the refrigerated storage?",
         "Did an outage lead to spoiled stock?", "What happened to the food after the freezer lost power?"),
        ("냉동 재고를 버린 이유는?", "정전 뒤 냉동식품은 어떻게 처리됐나요?",
         "전력 문제 때문에 식자재가 상했나요?", "냉동 보관 물품은 왜 처분됐나요?"),
    ),
    (
        "A pipe beneath the kitchen sink split and soaked the cabinets. The plumber installed a new supply line.",
        "The plumber replaced the bathroom tap because it was difficult to turn.",
        ("Why did the cupboards under the kitchen sink get wet?", "What repair followed the burst water pipe?",
         "Where did the kitchen water leak start?", "How was the leak under the kitchen basin fixed?"),
        ("부엌 찬장이 물에 젖은 이유는?", "수도관이 터진 뒤 어떤 수리를 했나요?",
         "싱크대 아래 누수의 원인은?", "주방 배관에서 샌 물은 어떻게 막았나요?"),
    ),
    (
        "보육원은 강풍으로 운동장 나무가 쓰러진 뒤 야외 놀이를 중단하고 아이들을 실내로 옮겼다.",
        "아이들은 실내 미술 수업이 끝난 뒤 운동장에서 단체 사진을 찍었다.",
        ("Why were the children brought indoors after the storm?", "What interrupted outdoor play at the centre?",
         "Did a falling tree close the playground?", "How did the staff protect the children during high winds?"),
        ("아이들은 왜 실내로 이동했나요?", "운동장에서 야외 활동이 중단된 이유는?",
         "바람 때문에 놀이 공간에 어떤 위험이 생겼나요?", "나무가 넘어졌을 때 아이들은 어디로 갔나요?"),
    ),
    (
        "The tailor agreed to shorten the blue trousers by four centimetres before Tuesday's fitting.",
        "The tailor ordered blue fabric to make a jacket for the following month.",
        ("How much shorter were the blue pants supposed to be?", "What alteration was agreed before the fitting?",
         "Which garment needed hemming?", "Was the length of the trousers to be reduced?"),
        ("파란 바지 길이를 얼마나 줄이기로 했나요?", "가봉 전에 어떤 수선을 하기로 했나요?",
         "밑단을 줄여야 하는 옷은?", "바지 기장을 짧게 하기로 했나요?"),
    ),
    (
        "도서관은 점자 안내판을 설치하고 시각 장애인이 출입구를 쉽게 찾을 수 있도록 했다.",
        "도서관은 북쪽 출입구에 개관 시간을 적은 종이를 붙였다.",
        ("How did the library make the entrance easier to find for blind patrons?", "Where were tactile signs installed?",
         "What accessibility change helped visitors locate the library doors?", "Did the library add Braille wayfinding?"),
        ("시각 장애인이 입구를 찾도록 어떤 조치를 했나요?", "도서관에 촉각 표지판을 설치했나요?",
         "점자는 도서관 이용자에게 어떤 도움을 주나요?", "출입구 접근성을 어떻게 높였나요?"),
    ),
    (
        "The courier left the insulin with reception because nobody answered the apartment intercom.",
        "The courier brought books to reception after the recipient asked to collect them there.",
        ("Where did the driver leave the diabetes medicine?", "Why was the medical delivery handed to the front desk?",
         "What happened when no one answered the apartment buzzer?", "Who received the insulin delivery?"),
        ("인슐린은 어디에 맡겼나요?", "약품을 안내 데스크에 둔 이유는?",
         "아파트 호출에 응답이 없자 배달원은 어떻게 했나요?", "당뇨병 약을 대신 받은 곳은?"),
    ),
    (
        "시청은 둥지를 튼 철새를 보호하기 위해 습지 산책로 일부의 통행을 한 달간 제한했다.",
        "시청은 습지 주변의 새 자전거 도로를 개방했다.",
        ("Why did the city temporarily close access to the wetland path?", "Which wildlife prompted the trail closure?",
         "How long did the nesting season restriction last?", "What did the council do to protect migratory birds?"),
        ("습지 산책로의 통행을 막은 이유는?", "어떤 동물을 보호하려고 길을 제한했나요?",
         "산책길 일부는 얼마나 오래 이용할 수 없었나요?", "철새가 번식하는 동안 시청은 무엇을 했나요?"),
    ),
    (
        "The payroll team deducted a second pension contribution in error and refunded the duplicate deduction on Friday.",
        "The payroll team adjusted the mileage reimbursement to reflect the new rate.",
        ("Why did the employee get money back from payroll?", "Which retirement deduction was taken twice?",
         "When did payroll fix the duplicate pension charge?", "What payroll overcharge was reversed?"),
        ("급여에서 중복으로 빠진 항목은?", "급여팀이 돈을 돌려준 이유는?",
         "연금 공제 오류는 언제 정정됐나요?", "같은 연금 부담금을 두 번 뗐나요?"),
    ),
    (
        "공방은 가마 온도가 목표보다 높아 도자기 표면에 금이 간 뒤 온도 센서를 교체했다.",
        "공방은 고객 요청에 따라 완성된 도자기의 포장지를 바꿨다.",
        ("Why did the ceramic glaze crack?", "What kiln component did the studio replace?",
         "What did the pottery studio do after the firing ran too hot?", "Did a temperature problem damage the ceramics?"),
        ("도자기 표면이 갈라진 원인은?", "가마에서 교체한 부품은?",
         "굽는 온도가 너무 높았을 때 공방은 어떻게 대응했나요?", "도자기에 금이 간 뒤 어떤 조치를 했나요?"),
    ),
    (
        "The interpreter switched to a phone connection when the video platform stopped transmitting audio.",
        "The organiser emailed the video meeting link to the interpreter the previous evening.",
        ("How did the interpreter continue after losing sound?", "Why did the session switch to a telephone?",
         "What technical issue interrupted remote interpretation?", "Was there a fallback for the video audio failure?"),
        ("통역사는 영상 소리가 끊기자 어떻게 통역을 계속했나요?", "전화 연결로 전환한 이유는?",
         "원격 통역에서 어떤 기술 문제가 있었나요?", "화상 회의 음성이 안 들릴 때 무엇을 사용했나요?"),
    ),
    (
        "경비원은 분실된 출입 카드를 비활성화한 뒤 직원에게 임시 방문증을 발급했다.",
        "경비원은 만료된 방문증을 회수하고 출입 기록을 보관했다.",
        ("What happened to the lost access badge?", "How could the employee enter after misplacing the card?",
         "Why was a temporary pass issued?", "Who disabled the missing building credential?"),
        ("잃어버린 출입 카드는 어떻게 처리했나요?", "카드 분실 뒤 직원은 무엇으로 출입했나요?",
         "임시 출입증을 준 이유는?", "분실된 카드의 권한은 누가 정지했나요?"),
    ),
    (
        "The ferry operator cancelled the evening sailing because dense fog reduced visibility below the safe limit.",
        "The ferry operator added an afternoon departure to handle the holiday crowds.",
        ("Why did the boat company call off the evening trip?", "What weather problem made it unsafe to sail?",
         "Which scheduled crossing was cancelled because crews could not see well?",
         "Did poor visibility keep the ferry from departing?"),
        ("저녁 배편을 취소한 이유는?", "안전 운항을 막은 기상 조건은?",
         "짙은 안개로 어느 배편이 운항하지 않았나요?", "시야가 좋지 않아 여객선이 출발하지 못했나요?"),
    ),
)

NO_ANSWER = {
    "en": ("Where was the telescope calibrated?", "Which novel won the local writing contest?"),
    "ko": ("이 망원경은 어디서 교정했나요?", "지역 소설 공모전에서 어떤 작품이 수상했나요?"),
}
