# Legislation test fixtures

Trimmed copies of consolidated federal Acts and Regulations from Justice Canada's
open XML repository <https://github.com/justicecanada/laws-lois-xml> (`eng/acts/`,
`eng/regulations/`), used only by the parser and import tests.

Contains information licensed under the Open Government Licence – Canada
(<https://open.canada.ca/en/open-government-licence-canada>). Source: Department of
Justice Canada, Justice Laws Website.

The files are cut down (most sections, schedules and `lims:` attributes below the root
removed) and are not the official versions. For the official text see
<https://laws-lois.justice.gc.ca/>.

| File | Instrument | Covers |
| --- | --- | --- |
| `A-1.3.xml` | Addition of Lands to Reserves and Reserve Creation Act | definitions, subsections, paragraphs, a repealed section |
| `C-46.xml` | Criminal Code | Part heading path, subparagraphs and clauses (s. 423.3), a repealed form |
| `A-1.xml` | Access to Information Act | historical notes (skipped), schedules: bilingual list, table |
| `C.R.C.,_c._1015.xml` | Fair Wages and Hours of Labour Regulations | regulation identification, repealed sections |
| `F-12.xml` | Fish Inspection Act | an Act repealed as a whole (no body) |

## Provincial fixtures

Trimmed copies used only by the provincial parser and import tests. They are not
official versions.

| File | Source | Covers |
| --- | --- | --- |
| `on_statute_02l24.json` | Ontario e-Laws JSON for the *Limitations Act, 2002*, S.O. 2002, c. 24, Sched. B (fetched 2026-12-06; most sections removed) | headnotes, `BK` anchors that differ from section numbers, paragraphs, subparagraphs, definitions, amendment citations, a repealed section, a pending-amendment note, a schedule table, a table of contents |
| `on_regulation_900194.json` | Ontario e-Laws JSON for the *Rules of Civil Procedure*, R.R.O. 1990, Reg. 194 (trimmed) | `-e` classes, rule headings, italic headnotes, clauses and subclauses, Tariff A |
| `on_sitemap_statute.xml` | the first URLs of `ontario.ca/laws/sitemap/sitemap-law-extended-statute-current-en.xml`, plus a Limitations Act entry and one off-site URL that the parser must ignore | the catalogue format |
| `on_sitemap_regulation.xml` | one entry in the format of the live regulation sitemap (title only, no citation) | the regulation catalogue |
| `bc_12013_01.xml` | written by hand from BC's documented element names (github.com/bcgov/bc-laws-api, sample XSL) with text from the *Limitation Act*, SBC 2012, c. 13; it has **not been checked** against a live BC Laws answer, because BC Laws returned 502 | parts, divisions, sections, subsections, paragraphs, definitions, a historical note, a repealed section, a schedule |
| `a2aj_law_sbc_2012_c13.json` | an A2AJ `/fetch?citation=SBC 2012, c 13&doc_type=laws` answer (fetched 2026-12-06; text trimmed) | the plain-text heuristic split |

Licences:

- **Ontario:** © King's Printer for Ontario, 2024–2026. The King's Printer permits reproduction of Ontario statutes and regulations without seeking permission and without charge, with Crown copyright acknowledged. These are not official versions; see <https://www.ontario.ca/laws>.
- **British Columbia:** These materials contain information that has been derived from information originally made available by the Province of British Columbia at: http://www.bclaws.gov.bc.ca/ and this information is being used in accordance with the King's Printer Licence – British Columbia available at: http://www.bclaws.gov.bc.ca/standards/Licence.html. They have not, however, been produced in affiliation with, or with the endorsement of, the Province of British Columbia and THESE MATERIALS ARE NOT AN OFFICIAL VERSION.
- **A2AJ:** the text was obtained through the A2AJ API (api.a2aj.ca) as unofficial text. The BC licence above applies to the underlying law.
