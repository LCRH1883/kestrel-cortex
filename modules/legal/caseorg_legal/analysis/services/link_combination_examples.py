"""Worked examples for reading several passages together. All are made up and none comes from a test set.

Each has the fact, the passages (writer, day, words), then what the model should write: the parts of the fact, what the
passages say, what is missing or different, which passages are needed, and the answer. Keep the kinds balanced: another
person, thing, reference or day, a refusal, an open answer, a wrong order, and small talk in between.
"""

EXAMPLES = (
    ("Rosalind Teague agreed to sell her piano to Emil Voss for $900.", (
        ("Emil Voss", "2025-03-02", "would you take 900 for the piano?"),
        ("Rosalind Teague", "2025-03-02", "hang on, dog wants out"),
        ("Rosalind Teague", "2025-03-02", "ok its yours, bring two strong friends"),
    ), "Rosalind says yes to selling the piano to Emil for $900",
     "1 Emil offers 900 for the piano; 3 Rosalind accepts",
     "none", "1, 3", "Y"),
    ("Rosalind Teague agreed to sell her piano to Emil Voss for $900.", (
        ("Emil Voss", "2025-03-02", "would you take 900 for the piano?"),
        ("Rosalind Teague", "2025-03-02", "ooh let me ask my husband tonight"),
        ("Emil Voss", "2025-03-02", "great, looking forward to it"),
    ), "Rosalind says yes to selling the piano to Emil for $900",
     "1 Emil offers 900 for the piano; 2 Rosalind wants to ask first",
     "she has not said yes", "-", "N"),
    ("차윤겸은 모해린의 자전거를 망가뜨렸다고 인정했다.", (
        ("모해린", "2025-04-11", "내 자전거 바퀴 휘어 있던데 네가 그랬어?"),
        ("차윤겸", "2025-04-11", "응... 어제 타다가 턱에 박았어"),
        ("차윤겸", "2025-04-11", "수리비는 내가 낼게 미안해"),
    ), "차윤겸이 모해린의 자전거를 망가뜨렸다고 스스로 말함",
     "1 모해린이 자전거를 망가뜨렸는지 물음; 2 그렇다고 함; 3 수리비를 내겠다고 하며 사과함",
     "none", "1, 2, 3", "Y"),
    ("차윤겸은 모해린의 자전거를 망가뜨렸다고 인정했다.", (
        ("모해린", "2025-04-11", "내 자전거 바퀴 휘어 있던데 네가 그랬어?"),
        ("차윤겸", "2025-04-11", "나 어제 하루 종일 도서관에 있었는데?"),
    ), "차윤겸이 모해린의 자전거를 망가뜨렸다고 스스로 말함",
     "1 모해린이 물음; 2 차윤겸은 도서관에 있었다고 함",
     "인정이 아니라 부인", "-", "N"),
    ("Birchway Council refused to move the bus stop.", (
        ("Ottilie Kerr", "2025-05-06", "Could the bin outside my shop be moved ten metres?"),
        ("Birchway Council", "2025-05-19", "Ms. Kerr, thank you for writing. It will stay where it is."),
    ), "the council says no to moving the bus stop",
     "1 Ottilie asks about a bin; 2 the council says it stays",
     "it is about a bin, not the bus stop", "-", "N"),
    ("The boiler had been reported as faulty before the flood on June 9, 2025.", (
        ("Ansel Prior", "2025-06-02", "The boiler is leaking and banging again. Please get someone in."),
        ("Marsh Lettings", "2025-06-30", "We confirm that your flat was flooded on June 9, 2025."),
    ), "a report that the boiler is faulty, earlier than June 9",
     "1 on June 2 Ansel reports the boiler; 2 the flood was on June 9",
     "none", "1, 2", "Y"),
    ("The boiler had been reported as faulty before the flood on June 9, 2025.", (
        ("Ansel Prior", "2025-06-12", "The boiler is leaking and banging again. Please get someone in."),
        ("Marsh Lettings", "2025-06-30", "We confirm that your flat was flooded on June 9, 2025."),
    ), "a report that the boiler is faulty, earlier than June 9",
     "1 on June 12 Ansel reports the boiler; 2 the flood was on June 9",
     "June 12 is after June 9", "-", "N"),
    ("누비학원은 약속한 날보다 늦게 수강료를 돌려주었다.", (
        ("누비학원", "2025-07-01", "수강료 환불금은 2025년 7월 15일까지 입금해 드리겠습니다."),
        ("하도경", "2025-07-02", "네 감사합니다"),
        ("하도경", "2025-08-04", "환불금 오늘에서야 들어왔네요"),
    ), "약속한 날이 있고, 환불이 그날보다 늦음",
     "1 7월 15일까지 환불하기로 함; 3 8월 4일에 들어옴",
     "none", "1, 3", "Y"),
    ("누비학원은 약속한 날보다 늦게 수강료를 돌려주었다.", (
        ("누비학원", "2025-07-01", "수강료 환불금은 2025년 7월 15일까지 입금해 드리겠습니다."),
        ("하도경", "2025-07-02", "네 감사합니다"),
        ("하도경", "2025-07-11", "환불금 오늘 들어왔네요"),
    ), "약속한 날이 있고, 환불이 그날보다 늦음",
     "1 7월 15일까지 환불하기로 함; 3 7월 11일에 들어옴",
     "7월 11일은 7월 15일보다 빠름", "-", "N"),
    ("Wilf Anders asked Dora Quayle twice for the spare key.", (
        ("Wilf Anders", "2025-09-01", "dora can i get the spare key back"),
        ("Dora Quayle", "2025-09-01", "did you see the match"),
        ("Wilf Anders", "2025-09-08", "still need that spare key dora"),
    ), "Wilf asks Dora for the spare key, two times",
     "1 Wilf asks for the key; 3 Wilf asks again",
     "none", "1, 3", "Y"),
    ("The car seen at the gate belonged to Imogen Tarr.", (
        ("Kit Lowry", "2025-10-03", "A grey car stood at the gate that night. Its plate was RVK 208."),
        ("Vehicle Registry", "2025-10-20", "Plate RVK 208 is registered to Imogen Tarr."),
    ), "the car at the gate is Imogen Tarr's",
     "1 the car at the gate had plate RVK 208; 2 plate RVK 208 is Imogen Tarr's",
     "none", "1, 2", "Y"),
    ("The car seen at the gate belonged to Imogen Tarr.", (
        ("Kit Lowry", "2025-10-03", "A grey car stood at the gate that night. Its plate was RVK 208."),
        ("Vehicle Registry", "2025-10-20", "Plate RVK 280 is registered to Imogen Tarr."),
    ), "the car at the gate is Imogen Tarr's",
     "1 the car at the gate had plate RVK 208; 2 plate RVK 280 is Imogen Tarr's",
     "208 and 280 are different plates", "-", "N"),
    ("표연서는 난로가 고장 난 것을 알고도 손님에게 방을 내주었다.", (
        ("난방기사 구본재", "2025-01-09", "사장님 2번 방 난로에서 가스가 샙니다. 쓰시면 안 돼요"),
        ("표연서", "2025-01-09", "문자 확인했어요 고생하셨습니다"),
        ("표연서", "2025-01-10", "오늘 2번 방 손님 받았으니까 이불 좀 넣어 줘"),
    ), "표연서가 난로 고장을 들어서 알고, 그 뒤에 그 방에 손님을 받음",
     "1 기사가 2번 방 난로 고장을 알림; 2 표연서가 그 문자를 읽음; 3 다음 날 2번 방에 손님을 받음",
     "none", "1, 2, 3", "Y"),
    ("표연서는 난로가 고장 난 것을 알고도 손님에게 방을 내주었다.", (
        ("난방기사 구본재", "2025-01-09", "사장님 2번 방 난로에서 가스가 샙니다. 쓰시면 안 돼요"),
        ("표연서", "2025-01-09", "문자 확인했어요 고생하셨습니다"),
        ("표연서", "2025-01-10", "오늘 2번 방은 비워 두고 3번 방으로 손님 받아"),
    ), "표연서가 난로 고장을 들어서 알고, 그 뒤에 그 방에 손님을 받음",
     "1 기사가 2번 방 난로 고장을 알림; 2 표연서가 읽음; 3 2번 방은 비우라고 함",
     "고장 난 방에는 손님을 받지 않음", "-", "N"),
    ("Jarrow Lifts agreed to repair the lift within a week at no cost.", (
        ("Orla Finch", "2025-09-15", "The lift is stuck again. Can you repair it this week?"),
        ("Jarrow Lifts", "2025-09-15", "Yes, our engineer will be there on Thursday."),
        ("Orla Finch", "2025-09-15", "He should ring flat 2."),
        ("Jarrow Lifts", "2025-09-16", "We will not charge you for it."),
    ), "Jarrow says yes to repairing the lift within a week, and free of charge",
     "1 Orla asks for the repair this week; 2 Jarrow says yes, Thursday; 4 no charge",
     "none", "1, 2, 4", "Y"),
    ("Corwin Hale received the exam papers.", (
        ("Tilda Moss", "2025-11-03", "Corwin, I put the exam papers in your tray. Do you have them?"),
        ("Corwin Hale", "2025-11-03", "I'm at home until Thursday, will look then."),
    ), "Corwin has got the exam papers",
     "1 Tilda asks whether he has them; 2 Corwin will look on Thursday",
     "he has not said that he has them", "-", "N"),
    ("라온식당은 외상값 70만 원을 갚겠다고 약속했다.", (
        ("도매상 심우태", "2025-02-03", "사장님 외상값 70만 원 이제 정리해 주셔야죠"),
        ("라온식당", "2025-02-03", "이번 금요일에 꼭 보내드릴게요"),
    ), "라온식당이 외상값 70만 원을 갚겠다고 말함",
     "1 외상값 70만 원을 달라고 함; 2 금요일에 보내겠다고 함",
     "none", "1, 2", "Y"),
    ("백가온은 창고 문을 잠그지 않았다고 인정했다.", (
        ("창고장 노태검", "2025-08-02", "어젯밤 창고 문 누가 마지막에 잠갔어?"),
        ("백가온", "2025-08-02", "저 지금 하차 중이에요"),
        ("창고장 노태검", "2025-08-02", "그래 끝나고 답해"),
        ("백가온", "2025-08-02", "제가 마지막이었는데 깜빡하고 그냥 갔습니다"),
    ), "백가온이 창고 문을 안 잠갔다고 스스로 말함",
     "1 노태검이 누가 잠갔는지 물음; 4 백가온이 마지막이었고 안 잠갔다고 함",
     "none", "1, 4", "Y"),
    ("Greta Holm and Pavel Storr agreed to split the cost of the fence.", (
        ("Greta Holm", "2025-04-08", "New fence is 2,400. Shall we go halves on it?"),
        ("Pavel Storr", "2025-04-09", "Halves is fair. Count me in."),
        ("Greta Holm", "2025-04-09", "Then it's settled, I'll ring the builder."),
    ), "both Greta and Pavel say yes to sharing the cost of the fence",
     "1 Greta proposes halves for the fence; 2 Pavel says yes; 3 Greta confirms it is settled",
     "none", "1, 2, 3", "Y"),
    ("한별유치원은 땅을 파기 전에 가스관 위치를 안내받았다.", (
        ("도시가스 담당 석주원", "2025-03-03", "운동장 북쪽에 가스관이 지나갑니다. 도면 보내드립니다."),
        ("한별유치원", "2025-03-10", "오늘 운동장은 그대로 두고 화단만 정리했습니다. 땅은 파지 않았어요."),
    ), "가스관 안내를 먼저 받고, 그 뒤에 땅을 팜",
     "1 3월 3일에 가스관 위치를 안내함; 2 땅을 파지 않았다고 함",
     "땅을 판 일이 없음", "-", "N"),
    ("Nora Beck told the club before the final that she was injured.", (
        ("Nora Beck", "2025-05-02", "Coach, my ankle is torn. The doctor says six weeks."),
        ("Lakeside Club", "2025-05-03", "Bus for the cup final leaves on Friday at 9."),
        ("Lakeside Club", "2025-05-09", "What a final today! Second place, well done all."),
    ), "Nora tells the club she is injured, and the final comes later",
     "1 on May 2 Nora tells the coach about her ankle; 3 the final was on May 9",
     "none", "1, 3", "Y"),
    ("윤채담은 빌린 카메라 값을 물어 주겠다고 했다.", (
        ("금동하", "2025-06-20", "빌려 간 카메라 렌즈가 깨져서 왔던데요. 새로 사면 35만 원이에요"),
        ("윤채담", "2025-06-20", "받았을 때부터 금이 가 있었어요. 제가 낼 일은 아닌 것 같아요"),
    ), "윤채담이 카메라 값을 내겠다고 말함",
     "1 금동하가 35만 원이 든다고 함; 2 윤채담은 자기가 낼 일이 아니라고 함",
     "내겠다는 말이 아니라 거절", "-", "N"),
)

# Only "does this show the fact, yes or no", with single passages among them that cannot show it alone.
YES_OR_NO = (
    ("Rosalind Teague agreed to sell her piano to Emil Voss for $900.", (
        ("Emil Voss", "2025-03-02", "would you take 900 for the piano?"),
        ("Rosalind Teague", "2025-03-02", "ok its yours, bring two strong friends"),
    ), "Y"),
    ("Rosalind Teague agreed to sell her piano to Emil Voss for $900.", (
        ("Emil Voss", "2025-03-02", "would you take 900 for the piano?"),
        ("Rosalind Teague", "2025-03-02", "ooh let me ask my husband tonight"),
    ), "N"),
    ("Rosalind Teague agreed to sell her piano to Emil Voss for $900.", (
        ("Rosalind Teague", "2025-03-02", "ok its yours, bring two strong friends"),
    ), "N"),
    ("차윤겸은 자전거를 망가뜨렸다고 인정했다.", (
        ("모해린", "2025-04-11", "내 자전거 바퀴 휘어 있던데 네가 그랬어?"),
        ("차윤겸", "2025-04-11", "응... 어제 타다가 턱에 박았어 미안"),
    ), "Y"),
    ("차윤겸은 자전거를 망가뜨렸다고 인정했다.", (
        ("모해린", "2025-04-11", "내 자전거 바퀴 휘어 있던데 네가 그랬어?"),
        ("차윤겸", "2025-04-11", "나 어제 하루 종일 도서관에 있었는데?"),
    ), "N"),
    ("차윤겸은 자전거를 망가뜨렸다고 인정했다.", (
        ("모해린", "2025-04-11", "내 자전거 바퀴 휘어 있던데 네가 그랬어?"),
    ), "N"),
    ("Birchway Council refused to move the bus stop.", (
        ("Ottilie Kerr", "2025-05-06", "Could the bus stop outside my shop be moved ten metres?"),
        ("Birchway Council", "2025-05-19", "Ms. Kerr, thank you for writing. It will stay where it is."),
    ), "Y"),
    ("Birchway Council refused to move the bus stop.", (
        ("Ottilie Kerr", "2025-05-06", "Could the bin outside my shop be moved ten metres?"),
        ("Birchway Council", "2025-05-19", "Ms. Kerr, thank you for writing. It will stay where it is."),
    ), "N"),
    ("The boiler had been reported as faulty before the flood on June 9, 2025.", (
        ("Ansel Prior", "2025-06-02", "The boiler is leaking and banging again. Please get someone in."),
        ("Marsh Lettings", "2025-06-30", "We confirm that your flat was flooded on June 9, 2025."),
    ), "Y"),
    ("The boiler had been reported as faulty before the flood on June 9, 2025.", (
        ("Ansel Prior", "2025-06-12", "The boiler is leaking and banging again. Please get someone in."),
        ("Marsh Lettings", "2025-06-30", "We confirm that your flat was flooded on June 9, 2025."),
    ), "N"),
    ("The boiler had been reported as faulty before the flood on June 9, 2025.", (
        ("Marsh Lettings", "2025-06-30", "We confirm that your flat was flooded on June 9, 2025."),
    ), "N"),
    ("누비학원은 수강료를 기한보다 늦게 돌려주었다.", (
        ("누비학원", "2025-07-01", "수강료 환불금은 2025년 7월 15일까지 입금해 드리겠습니다."),
        ("하도경", "2025-08-04", "환불금 오늘에서야 들어왔네요"),
    ), "Y"),
    ("누비학원은 수강료를 기한보다 늦게 돌려주었다.", (
        ("누비학원", "2025-07-01", "수강료 환불금은 2025년 7월 15일까지 입금해 드리겠습니다."),
        ("하도경", "2025-07-11", "환불금 오늘 들어왔네요"),
    ), "N"),
    ("누비학원은 수강료를 기한보다 늦게 돌려주었다.", (
        ("누비학원", "2025-07-01", "수강료 환불금은 2025년 7월 15일까지 입금해 드리겠습니다."),
    ), "N"),
    ("Wilf Anders asked Dora Quayle twice for the spare key.", (
        ("Wilf Anders", "2025-09-01", "dora can i get the spare key back"),
        ("Wilf Anders", "2025-09-08", "still need that spare key dora"),
    ), "Y"),
    ("Wilf Anders asked Dora Quayle twice for the spare key.", (
        ("Wilf Anders", "2025-09-01", "dora can i get the spare key back"),
        ("Wilf Anders", "2025-09-08", "dora did you water the plants"),
    ), "N"),
    ("The car seen at the gate belonged to Imogen Tarr.", (
        ("Kit Lowry", "2025-10-03", "A grey car stood at the gate that night. Its plate was RVK 208."),
        ("Vehicle Registry", "2025-10-20", "Plate RVK 208 is registered to Imogen Tarr."),
    ), "Y"),
    ("The car seen at the gate belonged to Imogen Tarr.", (
        ("Kit Lowry", "2025-10-03", "A grey car stood at the gate that night. Its plate was RVK 208."),
        ("Vehicle Registry", "2025-10-20", "Plate RVK 280 is registered to Imogen Tarr."),
    ), "N"),
    ("The car seen at the gate belonged to Imogen Tarr.", (
        ("Vehicle Registry", "2025-10-20", "Plate RVK 208 is registered to Imogen Tarr."),
    ), "N"),
    ("표연서는 난로가 고장 난 것을 알고도 손님에게 방을 내주었다.", (
        ("난방기사 구본재", "2025-01-09", "사장님 2번 방 난로에서 가스가 샙니다. 쓰시면 안 돼요"),
        ("표연서", "2025-01-09", "문자 확인했어요 고생하셨습니다"),
        ("표연서", "2025-01-10", "오늘 2번 방 손님 받았으니까 이불 좀 넣어 줘"),
    ), "Y"),
    ("표연서는 난로가 고장 난 것을 알고도 손님에게 방을 내주었다.", (
        ("난방기사 구본재", "2025-01-09", "사장님 2번 방 난로에서 가스가 샙니다. 쓰시면 안 돼요"),
        ("표연서", "2025-01-09", "문자 확인했어요 고생하셨습니다"),
        ("표연서", "2025-01-10", "오늘 2번 방은 비워 두고 3번 방으로 손님 받아"),
    ), "N"),
    ("표연서는 난로가 고장 난 것을 알고도 손님에게 방을 내주었다.", (
        ("난방기사 구본재", "2025-01-09", "사장님 2번 방 난로에서 가스가 샙니다. 쓰시면 안 돼요"),
        ("표연서", "2025-01-09", "문자 확인했어요 고생하셨습니다"),
    ), "N"),
    ("Corwin Hale received the exam papers.", (
        ("Tilda Moss", "2025-11-03", "Corwin, I put the exam papers in your tray. Do you have them?"),
        ("Corwin Hale", "2025-11-03", "Yes, marking them as we speak."),
    ), "Y"),
    ("Corwin Hale received the exam papers.", (
        ("Tilda Moss", "2025-11-03", "Corwin, I put the exam papers in your tray. Do you have them?"),
        ("Corwin Hale", "2025-11-03", "I'm at home until Thursday, will look then."),
    ), "N"),
    ("라온식당은 외상값 70만 원을 갚겠다고 약속했다.", (
        ("도매상 심우태", "2025-02-03", "사장님 외상값 70만 원 이제 정리해 주셔야죠"),
        ("라온식당", "2025-02-03", "이번 금요일에 꼭 보내드릴게요"),
    ), "Y"),
    ("라온식당은 외상값 70만 원을 갚겠다고 약속했다.", (
        ("도매상 심우태", "2025-02-03", "사장님 외상값 70만 원 이제 정리해 주셔야죠"),
        ("라온식당", "2025-02-03", "요즘 장사가 너무 안돼서 저도 죽겠어요"),
    ), "N"),
)
