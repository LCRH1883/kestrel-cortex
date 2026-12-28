# Synthetic chat exports

Made-up chat exports for testing the chat reader. **They are not real exports and no vendor has checked them.** Every
person, number and message is invented. The layouts are the ones the app says it reads, written from public descriptions,
from the layouts the app was first built for and from general knowledge. A test that passes shows that the reader handles
these files, not that every phone or version writes them this way. Check the first real import of each format.

`answers.json` holds the known answer for each file: every message with its time, sender, kind, text and attachment. The
answers come from the list of messages a file is written from, never from reading the file.

| Files | What is awkward in them |
|---|---|
| `whatsapp-android-canada.txt` | Year first, 12-hour clock with narrow spaces, people joining and leaving, an edited and a deleted message, blank lines and dates inside a message, emoji, Korean text |
| `whatsapp-android-canada-exported-again.txt` | The same chat exported later, with six more messages |
| `whatsapp-android-uk.zip` | Day first, 24-hour clock; three files are mentioned and one is missing from the zip |
| `whatsapp-android-us.txt` | Month first, two-digit year, Windows line endings, a poll and a location |
| `whatsapp-android-korea.txt`, `whatsapp-iphone-korea.txt` | Korean dates with 오전 and 오후, no comma after the date |
| `whatsapp-iphone-us.txt` | Seconds, invisible direction marks, notices written as if the group had sent them, documents with a page count |
| `whatsapp-iphone-germany.txt` | Dots and a two-digit year: 14.03.26 can be read two ways, so the app must ask |
| `whatsapp-phone-in-seoul.txt`, `whatsapp-phone-in-vancouver.txt` | One conversation as phones in two time zones show it |
| `whatsapp-clock-change.txt` | The hour that happens twice when the clocks go back |
| `sms-exporter.txt` | Two conversations in one file, a dashed line inside a message, an empty message, a reaction written as text |
| `kakao-computer-korea.txt`, `kakao-computer-english.txt` | The date only on day lines; someone leaving with no time at all; Korean text in an English export |
| `kakao-android-korea.txt`, `kakao-iphone-korea.txt`, `kakao-android-english.txt` | A date on every message and a heading above each day |
| `teams-purview-part-1.html`, `teams-purview-part-2.html` | One chat split into files that share four messages; line breaks, emoji, a picture and an empty message |

WhatsApp and KakaoTalk text exports hold no reactions, so there are none for them here; the message that says "Reacted"
is ordinary text. Edited and deleted Teams messages are left out because their Purview layout is not known.

Make the files again with `python3 tests/integration/chat_fixtures.py --write` after changing that script. Without
`--write` it only compares. The test is `core/caseorg_core/chats/tests/test_chat_fixtures.py`. It also makes a chat of
20,000 messages in each of four layouts, which is not stored here.
