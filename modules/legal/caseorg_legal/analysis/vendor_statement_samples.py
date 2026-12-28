"""Made-up bank statements in the layouts banks export. Every person, account and amount is invented.

``basis`` says where the layout comes from: "published" (the bank's own format page), "described" (a third party's
description) or "known" (general knowledge, not checked against a page or a real file). Expected rows were written by
hand: (date, amount, currency, direction).
"""

from dataclasses import dataclass, field

DMY, MDY = {"date_order": "dmy"}, {"date_order": "mdy"}
SIGNED = {"convention": "credit_increases"}


@dataclass(frozen=True)
class Sample:
    name: str
    basis: str
    text: str
    expected: list
    options: dict = field(default_factory=dict)  # what the reviewer chooses in Adjust layout
    skipped: int = 1  # rows that are not transactions, headings included
    encoding: str = "utf-8"

    @property
    def data(self):
        return self.text.encode(self.encoding)


SAMPLES = [
    # https://bankrec.westpac.com.au/docs/statements/col-csv
    Sample("westpac-col-csv", "published",
           "TRAN_DATE,ACCOUNT_NO,ACCOUNT_NAME,CCY,CLOSING_BAL,AMOUNT,TRAN_CODE,NARRATIVE,SERIAL\r\n"
           "20260317,032000999001,QUILLFERN PTY LTD,AUD,1274.56,200.50,050,ZEBRAWOOD DEPOSIT,0000001\r\n"
           "20260318,032000999001,QUILLFERN PTY LTD,AUD,1124.06,-150.50,099,ZEBRAWOOD PAYMENT,0000002\r\n",
           [("2026-03-17", "200.50", "AUD", "credit"), ("2026-03-18", "150.50", "AUD", "debit")], SIGNED),
    # Column order and date spelling: https://www.lido.app/kr/eunhaeng-georaenaeyeok
    Sample("kb-kookmin", "described",
           "거래내역조회\n계좌번호 : 999901-04-000001\n\n"
           "거래일시,적요,기재내용,찾으신금액,맡기신금액,잔액,거래점\n"
           '2026.03.02 14:05,체크카드,퀼펀상회,"12,500",0,"1,987,500",가상점\n'
           '2026.03.03 09:10,타행이체,제브라우드,0,"1,200,000","3,187,500",가상점\n'
           '합계,,,"12,500","1,200,000",,\n',
           [("2026-03-02", "12500", "KRW", "debit"), ("2026-03-03", "1200000", "KRW", "credit")],
           {"currency": "KRW"}, skipped=5, encoding="cp949"),
    Sample("shinhan", "described",
           "거래일자,시간,적요,출금액(원),입금액(원),잔액(원),거래기점\n"
           '2026-03-02,14:05:11,카드,"33,000",,"967,000",가상\n'
           '2026-03-04,08:00:00,급여,,"2,500,000","3,467,000",가상\n',
           [("2026-03-02", "33000", "KRW", "debit"), ("2026-03-04", "2500000", "KRW", "credit")]),
    Sample("kakaobank", "known",
           "거래일시,구분,거래금액,거래 후 잔액,거래구분,내용,메모\n"
           '2026.03.02 14:05:11,출금,"-5,000","95,000",체크카드결제,퀼펀카페,\n'
           '2026.03.02 18:20:00,입금,"30,000","125,000",일반입금,제브라우드,\n',
           [("2026-03-02", "5000", "KRW", "debit"), ("2026-03-02", "30000", "KRW", "credit")], {"currency": "KRW"}),
    Sample("chase-checking", "known",
           "Details,Posting Date,Description,Amount,Type,Balance,Check or Slip #\n"
           "DEBIT,03/14/2026,QUILLFERN MARKET,-42.17,DEBIT_CARD,957.83,,\n"
           "CREDIT,03/15/2026,ZEBRAWOOD PAYROLL,1200.00,ACH_CREDIT,2157.83,,\n"
           "CHECK,03/16/2026,CHECK 0101,-80.00,CHECK_PAID,2077.83,0101,\n",
           [("2026-03-14", "42.17", "USD", "debit"), ("2026-03-15", "1200.00", "USD", "credit"),
            ("2026-03-16", "80.00", "USD", "debit")], {**MDY, **SIGNED, "currency": "USD"}),
    Sample("bank-of-america", "known",
           "Description,,Summary Amt.\nBeginning balance as of 03/01/2026,,\"1,000.00\"\n\n"
           "Date,Description,Amount,Running Bal.\n"
           '03/01/2026,Beginning balance as of 03/01/2026,,"1,000.00"\n'
           '03/14/2026,"QUILLFERN, MARKET","-1,042.17","-42.17"\n'
           '03/15/2026,ZEBRAWOOD REFUND,"50.00","7.83"\n',
           [("2026-03-14", "1042.17", "USD", "debit"), ("2026-03-15", "50.00", "USD", "credit")],
           {**MDY, **SIGNED, "currency": "USD"}, skipped=5),
    Sample("rbc", "known",
           '"Account Type","Account Number","Transaction Date","Cheque Number","Description 1","Description 2","CAD$","USD$"\n'
           "Chequing,09999-0000001,3/2/2026,,QUILLFERN,PURCHASE,-12.40,,\n"
           "Chequing,09999-0000001,3/17/2026,,ZEBRAWOOD,DEPOSIT,,310.00,\n",
           [("2026-03-02", "12.40", "CAD", "debit"), ("2026-03-17", "310.00", "USD", "credit")], {**MDY, **SIGNED}),
    # TD writes no heading row, so the reviewer maps the columns.
    Sample("td-canada-no-headings", "known",
           "03/02/2026,QUILLFERN MARKET,12.40,,987.60\n03/17/2026,ZEBRAWOOD PAY,,310.00,1297.60\n",
           [("2026-03-02", "12.40", "CAD", "debit"), ("2026-03-17", "310.00", "CAD", "credit")],
           {**MDY, "currency": "CAD", "mapping": {"date": 0, "description": 1, "debit": 2, "credit": 3, "balance": 4}},
           skipped=0),
    Sample("lloyds", "known",
           "Transaction Date,Transaction Type,Sort Code,Account Number,Transaction Description,Debit Amount,Credit Amount,Balance\n"
           "17/03/2026,DEB,'99-99-99,00000001,QUILLFERN STORES,12.40,,987.60\n"
           "02/03/2026,FPI,'99-99-99,00000001,ZEBRAWOOD LTD,,310.00,1000.00\n",
           [("2026-03-17", "12.40", "GBP", "debit"), ("2026-03-02", "310.00", "GBP", "credit")],
           {**DMY, "currency": "GBP"}),
    Sample("barclays", "known",
           "Number,Date,Account,Amount,Subcategory,Memo\n"
           " ,17/03/2026,99-99-99 00000001,-12.40,PAYMENT,QUILLFERN STORES\n"
           " ,02/03/2026,99-99-99 00000001,310.00,DIRECTDEP,ZEBRAWOOD LTD\n",
           [("2026-03-17", "12.40", "GBP", "debit"), ("2026-03-02", "310.00", "GBP", "credit")],
           {**DMY, **SIGNED, "currency": "GBP"}),
    Sample("nationwide-symbols", "known",
           '"Account Name:","Quillfern ****00001"\n"Account Balance:","£987.60"\n\n'
           '"Date","Transaction type","Description","Paid out","Paid in","Balance"\n'
           '"02 Mar 2026","Visa purchase","QUILLFERN STORES","£12.40","","£987.60"\n'
           '"17 Mar 2026","Bank credit","ZEBRAWOOD LTD","","£1,310.00","£2,297.60"\n',
           [("2026-03-02", "12.40", "GBP", "debit"), ("2026-03-17", "1310.00", "GBP", "credit")], skipped=4),
    Sample("tab-separated-utf16", "known",
           "Date\tDescription\tWithdrawals\tDeposits\tCurrency\n"
           "2026-03-02\tQuillfern\t(12.40)\t\tCAD\n2026-03-03\tZebrawood\t\t$310.00\tCAD\n",
           # A bracketed withdrawal is a negative in an outgoing column: left for the reviewer.
           [("2026-03-02", "12.40", "CAD", ""), ("2026-03-03", "310.00", "CAD", "credit")], encoding="utf-16"),
]

# Layouts that cannot be read safely. The check must say so and must not guess a value.
UNCLEAR = {
    "day-month": ("Date,Description,Debit,Credit,Currency\n03/04/2026,Quillfern,1.00,,CAD\n05/06/2026,Zebrawood,,2.00,CAD\n",
                  {("date", "day_month_unclear", 2)}),
    "one-signed-amount": ("Date,Description,Amount\n2026-03-02,Quillfern,-12.40\n",
                          {("direction", "sign_only", 1), ("currency", "not_stated", 1)}),
    "two-digit-year": ("Date,Description,Debit,Currency\n17/03/26,Quillfern,12.40,CAD\n",
                       {("date", "two_digit_year", 1)}),
    "decimal-comma": ("Date;Description;Debit;Currency\n2026-03-02;Quillfern;1.234,56;EUR\n",
                      {("amount", "decimal_comma", 1)}),
    "unquoted-thousands": ("Date,Description,Debit,Credit,Currency\n2026-03-02,Quillfern,1,234.00,,CAD\n",
                           {("amount", "too_many_columns", 1)}),
    "both-columns": ("Date,Description,Debit,Credit,Currency\n2026-03-02,Quillfern,1.00,2.00,CAD\n",
                     {("amount", "both_columns", 1)}),
    "word-against-sign": ("Date,Type,Amount,Currency\n2026-03-02,Credit,-12.40,CAD\n",
                          {("direction", "conflict", 1)}),
    "two-currencies": ("Date,Debit (GBP),Currency\n2026-03-02,12.40,EUR\n", {("currency", "conflict", 1)}),
}


def statement_pdf_text():
    """A text PDF with month-name dates, a heading above and a note below the table."""
    from fpdf import FPDF

    doc = FPDF()
    doc.add_page()
    doc.set_font("Helvetica", size=10)
    doc.text(10, 12, "Quillfern account 0000001")
    rows = [("Date", "Description", "Withdrawals", "Deposits", "Balance"),
            ("02 Mar 2026", "Zebrawood", "12.40", "", "987.60"),
            ("17 Mar 2026", "Payroll", "", "1,310.00", "2,297.60"),
            ("18 Mar 2026", "Transfer", "97.60", "", "2,200.00")]
    for y, row in enumerate(rows):
        for x, value in zip((10, 45, 100, 135, 170), row):
            if value:
                doc.text(x, 40 + y * 6, value)
    doc.text(10, 250, "Please check this statement.")
    return bytes(doc.output())


PDF_EXPECTED = [("2026-03-02", "12.40", "", "debit"), ("2026-03-17", "1310.00", "", "credit"),
                ("2026-03-18", "97.60", "", "debit")]
