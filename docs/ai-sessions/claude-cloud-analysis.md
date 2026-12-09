ASSIGNMENT-v2.pdf
I'm starting a home assignment, attached as ASSIGNMENT-v2.pdf. Treat it as a real paid engagement: Northline Freight is the customer, and I can send them clarifying questions (preferably all in one email) before I build anything.

Before planning or writing any code, please:
1. Read the brief carefully and list every ambiguity, gap, or contradiction you see, including things the customer said that conflict with each other or with the call notes.
2. For each one, decide whether it can be resolved from a highly reliable external source (e.g. official NOAA, NWS, FEMA, US Census, WMO definitions), or whether it must come from the customer because it depends on their business, data, or preferences. Do not resolve anything based on guesses.
3. Give me the final list of questions to ask the customer, ordered by how much the answer would change the design, and for each a sensible default I would use if they don't answer in time.
4. Also list anything you think I'm expected to notice that isn't written explicitly.

Don't start designing the solution yet.

Also, i am attaching u here the file and the mail from them:
Hi Yuval,

Following up on our process, I'm attaching the home assignment for the next stage.

You have 24 hours from the time this email was sent to complete the assignment.
Once you're done, please send the complete assignment as a reply to this email (Reply All, including Ofek), according to the instructions in the attached file (by 11:00 on Wednesday, December 9).

If you have any questions or if anything in the instructions is unclear, feel free to reach out to Ofek at: ofek.katzav@moveo.co.il

Good luck!
Shahar

Moreover, I want to use it at my home assignment that I have been received:

העתקתי את 15 הסקילים של speckit ל-~/.claude/skills. לא היו שם קבצים באותם שמות, והמקור בפרויקט לא השתנה.
חשוב לדעת: כל 15 הסקילים צריכים בפרויקט תיקייה בשם .specify. הם קוראים ממנה סקריפטים (.specify/scripts/bash/...), תבניות, ה-constitution והגדרות. בלי התיקייה הזאת הם ייכשלו כבר בצעד הראשון. ההעתקה הגלובלית רק דואגת שהפקודות יופיעו בכל מקום. היא לא מחליפה את ההתקנה בפרויקט.
הדרך הכי טובה להתחיל פרויקט חדש:

צור תיקייה לפרויקט ועבור אליה:
mkdir -p ~/Desktop/repositories/my-new-project && cd ~/Desktop/repositories/my-new-project
אתחל בה את Spec Kit. אצלך מותקנת גרסה 1.2.5:
specify init --here --ai claude
הפקודה יוצרת את .specify (סקריפטים, תבניות, constitution) ועותק מקומי של הסקילים, ומאתחלת git.

פתח session של Claude Code בתיקייה הזאת והרץ את השלבים לפי הסדר:
/speckit-constitution: עקרונות הפרויקט, כמו איכות קוד, בדיקות וכללים
/speckit-specify: מה בונים ולמה, בלי טכנולוגיות
/speckit-clarify: שאלות הבהרה על הספק (מומלץ)
/speckit-plan: הטכנולוגיות, הארכיטקטורה וה-research
/speckit-tasks: רשימת משימות מסודרת לפי תלויות
/speckit-analyze: בדיקת עקביות בין spec, plan ו-tasks לפני שכותבים קוד
/speckit-implement: הביצוע
כמו בפרויקט הקודם, /speckit-specify עם תוסף ה-git פותח branch בשם 001-... לכל feature.
אם תספר לי מה הפרויקט החדש, אכין לך טיוטה של ה-constitution ושל התיאור ל-/speckit-specify..

I read the brief and checked the external facts I rely on below against official sources (links at the end). Nothing here is designed yet.

1. Ambiguities, gaps and contradictions
Where it’s resolved: Ext means an official source settles it. Cust means only Northline can answer. Mine means it’s a method choice I make and write down, not something I ask about.

Contradictions and tensions inside the brief
#	Conflict	Who said what	Resolved by
C1	“Last year”	Dana means the calendar year. Rob works in winters, Nov–Mar. There’s also a third convention: NOAA’s regional climate centers count a “snow season” as July 1 to June 30. Today is 8 Dec 2026, so “last year” is 2025 and “last winter” is Nov 2025–Mar 2026.	Cust picks the default. Ext supplies the definitions.
C2	Number of hubs	“About 12 hubs matter” but the list has 11.	Cust
C3	Ranking basis	Priya asks whether to rank on frequency or cost. Marcus says there’s no cost data per hub. The question was never actually answered.	Cust
C4	Forecasting	Marcus asked for it. Dana said “not now”. Marcus (VP) outranks Dana (Director), but Dana sponsors the project.	Cust (who decides)
C5	Investment advice	Marcus: “Can it just tell us whether to invest in Miami?” That conflicts with having no cost data and with Priya’s need for a defensible, explainable list.	Cust (confirm it’s decision support only)
C6	“Just ask” vs “same answer every time”	Dana wants free-form conversation. Priya wants identical rankings on repeat. The last pilot gave two people different top threes.	Mine (deterministic ranking), but Cust decides how fresh the data is
C7	Alerts vs. not depending on NOAA	Rob wants to hear when something changes for a hub, but also doesn’t want the tool to break when NOAA is down. Live alerts need a live feed.	Cust (what “changes” means)
C8	“Not another website” vs. “deploy to a URL”	Sam wants it inside their planning portal. The assignment prefers a URL.	Mine (explain in the design doc), but Cust says what the portal is
C9	“Not a science project” vs. rigor	Marcus wants a simple list. Priya needs per-pair explanations and reproducibility.	Cust (who the primary user is)
C10	“Hub list attached”	We only got city names. No addresses, no states.	Cust
Gaps and undefined terms
#	Gap	Notes	Resolved by
G1	What “hit worst” means	Could be event frequency, severity, or days of disruption.	Cust
G2	Which weather actually disrupts a hub, and at what level	Snow, ice, extreme cold, wind, hurricane, flood, heat, tornado/hail. “Without heat” implies heat is in the default set. Dallas ranking high hints at hail, tornadoes, ice storms or heat.	Cust says what matters to operations. Ext gives the definitions, e.g. FEMA defines an ice storm as ≥0.25" of ice accumulation.
G3	“Snow day”	There’s no official definition. NOAA counts ≥0.1" as measurable snowfall. NCEI tabulates days with ≥0.1, 1.0, 2.0 and 5.0 inches. Which threshold matters operationally is Northline’s call.	Ext gives the candidates. Cust picks the threshold.
G4	Their Midwest	They have their own definition and we didn’t get it. The official Census Midwest has 12 states (IL, IN, IA, KS, MI, MN, MO, NE, ND, OH, SD, WI). That puts Chicago, Minneapolis, Kansas City and Columbus (if Ohio) in. Denver is in the West and Memphis in the South.	Cust. Ext (Census) is the fallback.
G5	Which city exactly	Columbus could be OH, GA or IN. Kansas City could be MO or KS. The exact site decides which weather station we use, and the flood-zone question needs a street address.	Cust
G6	What counts as a hurricane “hit”	NHC defines a hurricane as sustained winds ≥64 kt, and HURDAT2 is the official track record. But “hit” needs a distance rule, and someone has to say whether tropical storms count.	Ext for the data, Mine for the method. Ask only whether tropical storms count.
G7	Flooding type	Riverine, flash, coastal or storm surge? Flood events that happened, or whether the site sits in a FEMA flood zone? Houston’s worst flooding often isn’t from hurricanes.	Cust (which kind of flood exposure matters), Ext (data)
G8	How many years of history	30 years is the climate-normals convention. Hurricanes are rare, so a short window gives noisy counts. Recent years may be more representative.	Cust’s preference, Ext convention
G9	How hazards combine into one ranking	Any weighting is a business judgment.	Cust
G10	Missing data	Rob confirmed that blanks must not count as zero. Completeness rules differ by source. One WMO-derived rule is “3 consecutive or 5 total missing days”. The WMO Guide cites “≥11 total or ≥5 consecutive missing days”. I need to read WMO-No. 1203 itself before citing either. What the tool shows for a hub with too little data is a customer preference.	Ext + Mine for the rule, Cust for how it’s shown
G11	Refresh cadence and a frozen snapshot	If data refreshes between Priya’s rehearsal and the committee meeting, her list can change.	Cust
G12	“Why Dallas keeps showing up so high”	High in what? Their spreadsheet? The pilot?	Cust (share the artifacts)
G13	What “changes for a hub” means	It could be a new NWS warning, a ranking that moved after a data refresh, or a new historical event.	Cust
G14	Planning portal	What technology and what login (SSO)? Does it consume an API or an embedded UI? How soon is “eventually”?	Cust
G15	Security requirements	Are there approved LLM vendors? Can question text go to a third-party LLM? What logging and authentication do they need?	Cust
G16	Who pays for the LLM	“No budget for paid sources” was about data. An LLM API costs money too.	Cust
G17	Internal records	They have no cost data, but they may have closure or delay logs per hub. That would be the best way to check which weather actually matters.	Cust
G18	Who the review is for, and when	The “December review” has no date. Is the primary user the analysts, Marcus or Priya?	Cust
G19	Public cost proxies	FEMA’s National Risk Index (expected annual loss) and Storm Events damage estimates measure losses to the surrounding community, not Northline’s costs. NOAA’s billion-dollar disaster database was retired after 2024 (the archive remains).	Ext. These need careful labeling if used.
G20	Voice from the car	It was a joke.	Out of scope. No question needed.
2. Questions for Northline, ordered by how much the answer changes the design
#	Question	Default if no answer
1	What does “hit” mean for the ranking? Frequency of severe weather, severity, or days of disruption? Do you have closure or delay records per hub, even without cost?	Rank on how often weather crosses published thresholds, per hazard. No cost figures. Community-loss proxies only if clearly labeled.
2	Which weather actually disrupts a hub, and roughly at what level? For example, how much snow makes a “snow day”? Should heat be in the default set? Do tropical storms count, or only hurricanes? Which kind of flooding matters: river, flash, coastal or surge?	Winter means snow, ice and extreme cold. Snow day means ≥1.0" of snowfall, with ≥0.1" also reported. Hurricane means ≥64 kt per NHC. Floods means recorded flood events in the hub’s county. Heat stays in but can be switched off. All of this is stated in every answer.
3	Who is the primary user and who signs off? Is the main output the analysts’ Q&A or the committee list? When is the December review?	Analysts are the primary users. The committee list is a reproducible export.
4	Security and LLM constraints. Are there approved vendors? May question text go to an external LLM? What authentication? Who covers LLM usage cost?	A hosted LLM that can only call read-only tools over our own data. Off-topic questions are refused. Regression tests show it still works after changes.
5	Freshness vs. reproducibility. How often should data refresh? Should the committee view be frozen at a fixed data date?	A versioned snapshot, refreshed manually. Every answer shows its “data as of” date.
6	The hub list. What is the 12th hub? Can you send exact addresses, or at least the states for Columbus and Kansas City?	Build with 11 hubs, using the main airport station in Columbus, OH and Kansas City, MO. Hubs live in config so the 12th is one line to add.
7	Time windows. Confirm “last year” means the calendar year and “winter” means Nov–Mar. How many years of history?	Last year = 2025. Last winter = Nov 2025–Mar 2026. History = the last 30 complete years.
8	Your Midwest definition.	Census Midwest, which gives Chicago, Minneapolis, Kansas City and Columbus. The tool shows which definition it used.
9	Missing data. When a hub’s station has gaps, should the tool flag “insufficient data”, fall back to a nearby station, or exclude the hub?	Flag it and never treat blanks as zero. Show data coverage per hub. A backup station only when documented.
10	“Tell me when something changes.” Live NWS warnings, or ranking changes after a data refresh?	Out of live scope. Show what changed per hub since the last refresh.
11	Planning portal. Which technology and login, and when?	A standalone demo on top of a documented HTTP API that the portal can use later.
12	Confirm out of scope: investment recommendations, forecasting, voice.	The tool shows evidence and doesn’t give “invest / don’t invest” verdicts. No forecasting, no voice.
13	Can you share last year’s spreadsheet and the pilot’s output? Where does Dallas “show up high”?	Proceed without them. Explain Dallas’s position from the data.
3. What I think you’re expected to notice
The LLM must not compute rankings. Priya’s “different top threes” and “flood figure we never found” are about randomness and made-up numbers. Rankings should come from deterministic code. The LLM only turns questions into tool calls and puts tool results into words.
Every number needs a source: dataset, station, date range, and a “data as of” date.
Data is collected ahead of time. Rob’s NOAA-was-down complaint means nothing may depend on NOAA being up when someone asks.
Missing is not zero, and coverage is shown. About the LA anecdote: LA may really have the least snow. The point is that the old method couldn’t tell “no snow” from “no data”. Don’t assert either way until the data is checked.
Follow-up questions keep context. “Ok, and without heat?” means the same query re-run with one parameter changed.
Security needs explicit answers in the design doc: what keeps it on topic, why it resists being talked into things (read-only tools, no actions), and an evaluation suite of fixed questions with known answers plus determinism tests.
Honest refusals for the Miami investment verdict and for forecasting, with the reason.
Some hazards don’t apply to some hubs. Hurricanes are irrelevant inland, so a comparison has to show “not applicable” rather than zero.
Priority hint: Marcus says winter is what kills them, and the brief says narrow scope done well. Winter is the obvious core.
Hubs and the Midwest definition belong in config. Part of what’s being tested is whether you ask instead of guessing.
The questions email itself gets judged. Send one email, prioritized, with defaults stated so that no reply still lets you proceed.
Logistics: the deadline is 11:00 Wednesday 9 Dec, presumably Israel time. Use Reply All including Ofek. Send the questions now, because their reply time eats into your 24 hours.
4. Spec Kit and the mandatory transcript
Where the answers go: the customer’s answers, or the defaults, become the input to /speckit-specify. /speckit-clarify stays for internal gaps in the spec. The “expected to notice” points above are good candidates for the constitution.
Where to run it: the note’s steps (specify init, ~/Desktop/repositories) run on your Mac. This session is a cloud container and can’t reach that folder.
The transcript requirement: the assignment requires the full AI session. Your work will be split between this session and a local Claude Code session, so plan to export both.
What I couldn’t check: the note’s claims about the copied skills are about your Mac, and I can’t verify them from here.
When you’re ready, I can draft the constitution and the /speckit-specify input.

Email ready to paste
To: ofek.katzav@moveo.co.il
Subject: Northline Freight – clarifying questions before build

Hi Ofek,

A few questions before I build, in order of importance. Each has the default I’ll use if I don’t hear back by [time], so no reply won’t block me.

Ranking basis: should hubs be ranked on how often severe weather happens, how severe it is, or days of disruption? Do you have closure or delay records per hub, even without cost? (Default: frequency of days above published thresholds, per hazard, no cost figures.)
Which weather disrupts a hub, and how much? For example, how much snow makes a “snow day”? Should heat be included by default? Do tropical storms count? Which flooding matters: river, flash, coastal or surge? (Default: snow day ≥1.0"; hurricanes ≥64 kt; flood events in the hub’s county; heat on but can be switched off.)
Who is the primary user (analysts or the committee), who signs off, and when is the December review? (Default: analysts, plus a reproducible committee export.)
Security: are there approved LLM providers? May question text go to an external LLM? What login is required? Who covers LLM usage cost? (Default: hosted LLM limited to read-only tools over our own data; off-topic questions refused; automated regression tests.)
Data freshness: how often should data refresh? Should the committee view be frozen at a fixed data date? (Default: versioned snapshot, manual refresh, “data as of” shown on every answer.)
Hubs: which is the 12th hub? Can you send addresses, or at least the states for Columbus and Kansas City? (Default: 11 hubs; Columbus, OH and Kansas City, MO airport stations.)
Time windows: confirm “last year” means the calendar year and “winter” means Nov–Mar. How many years of history? (Default: last 30 years.)
Your Midwest definition? (Default: US Census Midwest.)
Gaps in station data: flag, use a nearby station, or exclude? (Default: flag, never count as zero.)
“Tell me when something changes”: live weather warnings, or changes after a data refresh? (Default: changes since last refresh, nothing live.)
Planning portal: what technology and login, and when? (Default: standalone demo built on an API the portal can use later.)
Please confirm out of scope: investment recommendations, forecasting, voice.
Could you share last year’s spreadsheet and the pilot output? Where does Dallas “show up high”?
Thanks,
Yuval

Sources:

Census regions and divisions (census.gov, 2012 economic census reference)
NIST map of Census regions and divisions
WMO-No. 1203, Guidelines for the Calculation of Climate Normals (NCEI copy)
WMO-341 document (3/5 missing-day rule)
WMO CLINO web app document (11/5 rule citation)
NESDIS notice: billion-dollar disasters database retired
FEMA NRI FAQ
FEMA NRI ice storm
FEMA NRI cold wave
FEMA NRI winter weather
NCEI 1991–2020 annual/seasonal normals documentation
MRCC climate summary tables (snow season July–June, 0.1/1/2/5" thresholds)
NWS directive 10-1004 (measurable snowfall definitions)
Before I finalize the email, a few more things I'd like your view on:

Marcus said winter is what kills them. Should we ask explicitly whether winter should carry extra weight in the ranking?
Should we ask what would make the December review a success for them?
For security, should we also ask about logging and data retention requirements, not just login?
Dana wrote "Hub list attached" but we only got city names. Should we ask for that file explicitly?
I use several AI tools and sessions in my day-to-day work. Should I add a separate note in the email, marked as not for the customer, asking whether the AI session deliverable should include all of them or only the planning and coding sessions, and in what format?
For the [time] placeholder I'm thinking 17:00 Israel time today. Is that reasonable given the 11:00 deadline tomorrow?
In C4 you said Marcus outranks Dana. Is that based on anything in the brief? I'd rather not rely on assumptions about their hierarchy.
You mentioned you need to read WMO-No. 1203 before citing a missing-data rule. Can you check it now and tell me exactly what it says?
For hosting cost, I'll just state an assumption in the design doc (free tier) rather than ask. Please drop the LLM/hosting budget part from Q4 too.

Then give me the final email.

This environment’s network access blocked a host Claude needs. Allow it in the environment’s network access.
The network policy blocked both the NOAA copy and the WMO library page of WMO-No. 1203. Next I’ll check this environment’s settings and ask for access to those two hosts so I can read the document.

I’m asking to add www.ncei.noaa.gov and library.wmo.int to your Default environment’s allowed hosts. Both copies of WMO-No. 1203 were refused by the network proxy.

Short answers to your eight points, then the final email.

Winter weight: yes. Ask it inside Q1, not as a new question. Marcus says winter matters most, but Dana’s examples also cover hurricanes, flooding and Dallas/heat. The answer decides whether there’s one weighted list or separate lists per hazard.
Success criteria: yes. It costs one sentence and tells you what to optimize for. I folded it into Q3.
Logging and data retention: yes. Security will ask about them, and logging also gives Priya an audit trail. I added it to Q4 and dropped the budget part as you asked.
The hub list file: yes, ask for it. It may contain addresses and the 12th hub, which makes it a cleaner request than asking for addresses separately. That’s now in Q6.
The AI-session note: keep it out of this email. In that email Ofek answers as the customer, so a recruiting question mixes the two roles in a message that is itself likely being judged. The brief already says what to include: “the plan, and everything else relevant to your conversation with the agent.” I’d include every session that worked on this assignment, including this one and your local Spec Kit session. Leave out unrelated day-to-day sessions. Export each one and list them in the README. If you still want to ask, send a separate two-line note:
Hi Ofek, a quick process question: I worked on the assignment across two AI sessions (planning and implementation). I plan to include both in full as exported transcripts. Let me know if you’d prefer a different format. Thanks, Yuval

17:00 Israel time: reasonable. It’s 13:05 Israel time now, so that gives them about 4 hours and leaves you about 18 to build. Send it soon, and start building with the defaults in parallel rather than waiting. If late answers only change settings, they won’t cost you rework.
C4: you’re right, I assumed it. The brief gives only titles, “VP Operations” and “Director of Network Planning”. It says nothing about reporting lines or who decides. What the brief does show is that Dana sent the email and that the call notes record “Dana said not now.” C4 should read: “Marcus asked, Dana said not now; who decides is unknown.” The email’s wording on this was already neutral.
WMO-No. 1203: I couldn’t read it, so I can’t tell you what it says.
First attempt: your environment’s network policy blocked both copies. I added www.ncei.noaa.gov and library.wmo.int to your Default environment. They stay allowed in your future sessions on it, and you can remove them in the environment settings.
After the change: the NOAA link returned “404 Not Found”, so that file no longer seems to be at that address. Every request after that was refused by the network proxy again.
What this means for the email: nothing. Q9 doesn’t cite a WMO rule.
What this means for the design doc: state your own completeness rule as an assumption, and cite WMO only once someone has read the document. If you download it from the WMO library on your own machine and upload it here, I’ll quote the exact section.
To: ofek.katzav@moveo.co.il
Subject: Northline Freight – clarifying questions before build

Hi Ofek,

A few questions before I build, ordered by how much each answer changes the design. Each has the default I’ll use if I don’t hear back by 17:00 Israel time today (Tue, Dec 8), so no reply won’t block me.

Ranking basis: should hubs be ranked on how often severe weather happens, how severe it is, or days of disruption? Should winter dominate, as a winter-only headline list or with extra weight in a combined list? Do you have closure or delay records per hub, even without cost?
Default: the headline list is winter only, ranked by how often days cross published thresholds. Other hazards are ranked separately. Any combined view uses equal weights shown on screen. No cost figures.
Which weather disrupts a hub, and how much? For example, how much snow makes a “snow day”? Should heat be included by default? Do tropical storms count, or only hurricanes? Which flooding matters: river, flash, coastal or storm surge?
Default: snow day = 1.0" or more of snowfall, with 0.1"+ also reported. Hurricanes = 64 kt or more (the NHC definition). Floods = recorded flood events in the hub’s county. Heat is included but can be switched off.
Users and success: who is the primary user, the analysts or the committee? Who signs off? When is the December review, and what would make it a success for you?
Default: the analysts are the primary users. Success means a winter ranking where every hub’s position is explained and sourced, and the same list comes back every time it’s asked.
Security: are there approved LLM providers? May question text be sent to an external LLM? What login is required? What logging and data-retention rules apply?
Default: the LLM can only use read-only tools over our own data, and off-topic questions are refused. Questions, answers and the data version are logged for audit, with no personal data beyond a user ID. Automated regression tests run before every change.
Data freshness: how often should the data refresh? Should the committee view be frozen at a fixed data date?
Default: a versioned snapshot refreshed manually. Every answer shows its “data as of” date.
Hubs: could you send the hub list file Dana mentioned? We received only city names. Which is the 12th hub? Which states are Columbus and Kansas City in?
Default: 11 hubs, using the main airport weather stations for Columbus, OH and Kansas City, MO. A 12th hub can be added later without code changes.
Time windows: please confirm “last year” means the calendar year and “winter” means November–March. How many years of history should we use?
Default: last year = 2025. Last winter = Nov 2025–Mar 2026. History = the last 30 complete years.
Midwest: which states or hubs count as Midwest for you?
Default: the US Census Midwest, which gives Chicago, Minneapolis, Kansas City and Columbus.
Station data gaps: when a weather station has missing days, should the tool flag it as insufficient data, use a nearby station, or exclude the hub?
Default: flag it and never count missing days as zero. Show data coverage for each hub.
“Tell me when something changes”: do you mean live weather warnings, or changes in a hub’s figures after a data refresh?
Default: show changes since the last refresh. Nothing live.
Planning portal: what technology and login does it use, and when would this need to live there?
Default: a standalone demo built on an API the portal can use later.
Out of scope: please confirm that investment recommendations, forecasting and voice are out of scope for now.
Default: yes. The tool presents the evidence, and the investment decision stays with you.
Existing material: could you share last year’s spreadsheet and the output of last spring’s pilot? Where does Dallas “keep showing up so high”?
Default: proceed without them and explain Dallas’s position from the data.
Thanks,
Yuval

Sources:

WMO library record for WMO-No. 1203
NCEI copy of WMO-No. 1203 (returned 404 today)
WMO 1991–2020 normals submission guidelines (refers to WMO-No. 1203)
Looks good. A few small changes before I send it:

Replace all en dashes (–) and em dashes (—) with regular hyphens (-), in the subject line, in "November-March" and everywhere else. Please always use regular hyphens from now on, in everything you write for me: emails, the design doc, the README and code comments.
Q4: the default doesn't cover two of the questions, which LLM provider and what login. Add something like: "a commercial LLM API with no training on our data, and a simple login for the demo." Also remove the sentence about automated regression tests, it isn't a security answer.
The separate note to Ofek: don't say "two AI sessions". I might end up with more sessions. Make it "all the AI sessions I used for this assignment, exported in full".
Then give me the final version of both.

Here are both final versions with your three changes. Both now use regular hyphens only, and I’ll keep doing that in everything I write for you.

To: ofek.katzav@moveo.co.il
Subject: Northline Freight - clarifying questions before build

Hi Ofek,

A few questions before I build, ordered by how much each answer changes the design. Each has the default I’ll use if I don’t hear back by 17:00 Israel time today (Tue, Dec 8), so no reply won’t block me.

Ranking basis: should hubs be ranked on how often severe weather happens, how severe it is, or days of disruption? Should winter dominate, as a winter-only headline list or with extra weight in a combined list? Do you have closure or delay records per hub, even without cost?
Default: the headline list is winter only, ranked by how often days cross published thresholds. Other hazards are ranked separately. Any combined view uses equal weights shown on screen. No cost figures.
Which weather disrupts a hub, and how much? For example, how much snow makes a “snow day”? Should heat be included by default? Do tropical storms count, or only hurricanes? Which flooding matters: river, flash, coastal or storm surge?
Default: snow day = 1.0" or more of snowfall, with 0.1"+ also reported. Hurricanes = 64 kt or more (the NHC definition). Floods = recorded flood events in the hub’s county. Heat is included but can be switched off.
Users and success: who is the primary user, the analysts or the committee? Who signs off? When is the December review, and what would make it a success for you?
Default: the analysts are the primary users. Success means a winter ranking where every hub’s position is explained and sourced, and the same list comes back every time it’s asked.
Security: are there approved LLM providers? May question text be sent to an external LLM? What login is required? What logging and data-retention rules apply?
Default: a commercial LLM API with no training on our data, and a simple login for the demo. The LLM can only use read-only tools over our own data, and off-topic questions are refused. Questions, answers and the data version are logged for audit, with no personal data beyond a user ID.
Data freshness: how often should the data refresh? Should the committee view be frozen at a fixed data date?
Default: a versioned snapshot refreshed manually. Every answer shows its “data as of” date.
Hubs: could you send the hub list file Dana mentioned? We received only city names. Which is the 12th hub? Which states are Columbus and Kansas City in?
Default: 11 hubs, using the main airport weather stations for Columbus, OH and Kansas City, MO. A 12th hub can be added later without code changes.
Time windows: please confirm “last year” means the calendar year and “winter” means November-March. How many years of history should we use?
Default: last year = 2025. Last winter = Nov 2025-Mar 2026. History = the last 30 complete years.
Midwest: which states or hubs count as Midwest for you?
Default: the US Census Midwest, which gives Chicago, Minneapolis, Kansas City and Columbus.
Station data gaps: when a weather station has missing days, should the tool flag it as insufficient data, use a nearby station, or exclude the hub?
Default: flag it and never count missing days as zero. Show data coverage for each hub.
“Tell me when something changes”: do you mean live weather warnings, or changes in a hub’s figures after a data refresh?
Default: show changes since the last refresh. Nothing live.
Planning portal: what technology and login does it use, and when would this need to live there?
Default: a standalone demo built on an API the portal can use later.
Out of scope: please confirm that investment recommendations, forecasting and voice are out of scope for now.
Default: yes. The tool presents the evidence, and the investment decision stays with you.
Existing material: could you share last year’s spreadsheet and the output of last spring’s pilot? Where does Dallas “keep showing up so high”?
Default: proceed without them and explain Dallas’s position from the data.
Thanks,
Yuval

Separate note to Ofek:

Hi Ofek, a quick process question: for the AI session deliverable, I plan to include all the AI sessions I used for this assignment, exported in full. Let me know if you’d prefer a different format.

Thanks,
Yuval

Please set up the repo for this assignment:

Create a new GitHub repo on my account (yuvals249) called northline-weather. Keep it private for now, I'll decide on visibility before submitting.
Clone it into /Users/yuval/Desktop/repositories/northline-weather.
Add a basic Python .gitignore and a short README placeholder, make the first commit and push it to main.
Use the gh CLI if it's installed and logged in. If it isn't, tell me what to run and stop, don't work around it.
When done, show me the output of git remote -v and git status so I can confirm it's connected properly.
Please use only regular hyphens (-) in everything you write, no en or em dashes.

I need your Mac for this, because /Users/yuval/Desktop/repositories and your logged-in gh live there, not in this cloud container. I’ll check which folders it shares.

I couldn’t do this from here, so nothing has been created yet. Your Mac doesn’t share any folders with this cloud session, and both the clone path and your logged-in gh are on your Mac. I stopped rather than create the repo from the cloud.

Option A: give this session access to your Mac. On your Mac, open the Claude desktop app and go to Settings, Claude Code, Remote Control. Share ~/Desktop/repositories there, if that page lets you add folders, then tell me and I’ll check again. Even once it’s listed, a folder may not be usable from a cloud session. If that happens, you can do the work in a Claude Code session on your Mac instead.

Option B: run these yourself in Terminal on your Mac, one at a time.

Check that gh is installed and logged in. If this fails, run gh auth login first:

gh auth status
Create the empty private repo:

gh repo create yuvals249/northline-weather --private
Clone it and enter the folder:

mkdir -p ~/Desktop/repositories && cd ~/Desktop/repositories && gh repo clone yuvals249/northline-weather && cd northline-weather
Add GitHub’s standard Python .gitignore:

gh api /gitignore/templates/Python --jq .source > .gitignore
Add a placeholder README:

cat > README.md <<'EOF'
# northline-weather

Weather-risk Q&A and hub ranking tool for Northline Freight (home assignment).

Work in progress - setup and run instructions will be added here.
EOF
Make the first commit on main and push it:

git add .gitignore README.md && git commit -m "Initial commit: Python .gitignore and README placeholder" && git branch -M main && git push -u origin main
Check that it’s connected:

git remote -v
git status
If it worked:

git remote -v shows origin pointing to yuvals249/northline-weather twice, once for fetch and once for push.
git status says “On branch main”, “Your branch is up to date with ‘origin/main’” and “nothing to commit, working tree clean”.
Paste the output here if you’d like me to confirm.

Your Spec Kit note says to run specify init --here --ai claude inside the project folder. If you do that in this repo, it commits on top of main, which is fine. Spec Kit’s git extension then opens a 001-... branch for each feature when you run /speckit-specify.

I added ~/Desktop/repositories under Settings, Claude Code, Remote Control. Can you check again whether you can access it now? If you can, go ahead with the repo setup from my previous message. If you still can't, just tell me and I'll do it in a Claude Code session on my Mac.

I still can’t reach it. Your Mac shows up with no shared folders on my side, so I didn’t do any of the setup: the repo isn’t created, cloned or pushed.

The folder can be listed in your settings and still be unusable from a cloud session, and I can’t tell why from here. Go ahead in a Claude Code session on your Mac. You can paste in your previous message as it is, or run the commands from my last reply yourself.

That local session counts toward the AI-session deliverable, so remember to export it along with this one.

I'm moving to a local Claude Code session on my Mac. Write a handoff summary I can paste there: the assignment, decisions made so far, the final questions email I sent to Ofek with all the defaults, open items and next steps. Use only regular hyphens (-).

Paste the block below into your local session as is. It uses regular hyphens only.

# Handoff: Northline Freight home assignment

I'm continuing from a cloud Claude Code session. Below is everything decided so far. Please use only regular hyphens (-) in everything you write for me: no en or em dashes, in emails, docs, the README or code comments.

## 1. The assignment

- **Who it's for:** a home assignment from Moveo. Northline Freight is the fictional customer. Ofek (ofek.katzav@moveo.co.il) answers as the customer.
- **Deadline:** 11:00 Israel time, Wednesday Dec 9, 2026. Submit by Reply All to Shahar's assignment email, including Ofek.
- **Deliverables:**
  1. Source code with run instructions, runnable live in the follow-up interview. Deploying to a URL is preferred but not mandatory.
  2. A short design document covering: what the customer needs; what I built and didn't build, and why; assumptions and questions for the customer; system architecture (components and how they talk); repository structure; data storage choice.
  3. The full AI session(s), including the plan and everything relevant. This is mandatory, so export every AI session used for this assignment in full, including the cloud session this handoff comes from.
- **Guidance in the brief:** about one day of work. Clarity and reasoning over completeness. Python preferred. Any LLM provider. "A narrow scope done well is better than a broad scope done shallowly."

## 2. What the customer said (condensed)

Northline Freight runs regional distribution hubs in the US. Severe weather shuts hubs and costs money. Each year they get budget to harden a few hubs, and today it goes to "whoever shouts loudest". Two analysts spend October pulling weather history by hand into a spreadsheet nobody trusts.

- **Dana** (Director of Network Planning, the sender) wants the analysts to "just ask". Her example questions:
  - Which Midwest hubs get hit worst in winter.
  - Miami vs Houston for hurricanes and flooding.
  - How many snow days Denver had last year.
  - Why Dallas keeps showing up so high.
  - Follow-ups like "ok, and without heat?"

  Public data only, no budget for paid sources.
- **Marcus** (VP Operations): winter is what kills them. "I need a list I can defend", not a science project. There's no cost data per hub. He asked whether it can just say whether to invest in Miami.
- **Priya** (Finance) needs:
  - To see why hub A ranks above hub B.
  - The same list every time she asks, including in front of the committee.

  Last spring's pilot gave her and Rob different top threes on the same afternoon, and quoted a flood figure nobody could find. She asked whether the ranking is on frequency or on cost.
- **Rob** (Analyst) said:
  - The NOAA site was down half the time, so the tool must not depend on it being up while someone asks.
  - Stations have gaps. Last year's sheet counted blanks as zero, and LA came out safest for snow.
  - It would be nice if it said when something changes for a hub.
- **Sam** (IT) wants it inside their planning portal eventually, not another website. Security will ask what stops it being used as a free chatbot or being talked into things, and how you know it still works after a change.
- **Call notes:**
  - About 12 hubs matter, but the list has 11.
  - "Last year" means the calendar year for Dana. Rob looks at winters, November-March.
  - They have their own Midwest definition, which we didn't get.
  - Marcus asked about forecasting next winter, and Dana said not now.
  - Someone joked about asking by voice from the car.
- **Hubs (11):** Chicago, Minneapolis, Kansas City, Columbus, Denver, Dallas, Houston, Miami, Memphis, Los Angeles, Seattle.

## 3. Decisions made so far

- **No design or code yet.** Clarifying questions were sent first, as one email with a default for each question.
- **Reply cutoff:** 17:00 Israel time, Tue Dec 8. Recommendation: build with the defaults in parallel, and keep the answers as settings (config) so a late reply changes settings, not code.
- **Hosting cost:** not asked. The design doc states an assumption (free tier).
- **Hierarchy:** make no assumptions about who outranks whom. The brief gives only titles.
- **WMO missing-data rule:** cite none until WMO-No. 1203 has actually been read (see open items).
- **Spec Kit:** I want to use it for this project (`specify init --here --ai claude`, then constitution, specify, clarify, plan, tasks, analyze, implement).

## 4. Principles the solution should follow

These come from the brief, even where the customer didn't say them outright:

1. **Rankings come from deterministic code, never from the LLM.** The LLM only turns questions into tool calls and puts tool results into words. This answers Priya's "different top threes".
2. **Every number traces to a source:** dataset, station, date range, and a "data as of" date. No number appears that didn't come from a tool. This answers the flood figure nobody could find.
3. **Data is collected ahead of time and stored locally.** Nothing depends on NOAA being up at question time.
4. **Missing data is never zero.** Coverage is shown, and a hub with too little data is flagged. On LA: it may really have the least snow. The fault was the method, which couldn't tell "no data" from "no snow". Check the data before asserting either way.
5. **Follow-up questions keep context** ("without heat" re-runs the same query with one parameter changed).
6. **Guardrails:** read-only tools only, off-topic questions refused, resistant to prompt injection.
7. **An evaluation suite:** fixed questions with known answers, plus determinism tests. This is how we show it still works after a change.
8. **API first,** so the portal can use it later, with a thin demo UI on top. This bridges Sam's "not another website" and the brief's preference for a URL.
9. **Honest refusals** for investment verdicts and forecasting.
10. **Hazards that don't apply show "not applicable", not zero** (e.g. hurricanes for inland hubs).
11. **Hubs, the Midwest definition and thresholds live in config.**
12. **Narrow scope:** winter is the obvious core, per Marcus.

## 5. Facts checked against official sources

- **US Census Midwest (12 states):** IL, IN, IA, KS, MI, MN, MO, NE, ND, OH, SD, WI. That puts Chicago, Minneapolis, Kansas City and Columbus (OH) in. Denver is in the West and Memphis in the South.
- **Snow:** NOAA defines measurable snowfall as 0.1" or more. NCEI and the regional climate centers count days with 0.1", 1.0", 2.0" and 5.0" or more. Regional climate centers use a July 1 to June 30 "snow season", a third season definition alongside the calendar year and Nov-Mar. There's no official "snow day" definition.
- **Hurricanes:** NHC defines a hurricane as sustained winds of 64 kt or more. HURDAT2 is the official track record.
- **FEMA National Risk Index:** 18 hazards, including cold wave and ice storm. FEMA defines an ice storm as 0.25" or more of ice accumulation. Its expected annual loss figures are losses to the surrounding community, not Northline's costs.
- **NOAA's billion-dollar disasters database** was retired after 2024. The archive for 1980-2024 is still available. Climate Central has relaunched it separately.

## 6. The questions email I sent to Ofek (verbatim)

**To:** ofek.katzav@moveo.co.il
**Subject:** Northline Freight - clarifying questions before build

Hi Ofek,

A few questions before I build, ordered by how much each answer changes the design. Each has the default I'll use if I don't hear back by 17:00 Israel time today (Tue, Dec 8), so no reply won't block me.

1. **Ranking basis:** should hubs be ranked on how often severe weather happens, how severe it is, or days of disruption? Should winter dominate, as a winter-only headline list or with extra weight in a combined list? Do you have closure or delay records per hub, even without cost?
   *Default: the headline list is winter only, ranked by how often days cross published thresholds. Other hazards are ranked separately. Any combined view uses equal weights shown on screen. No cost figures.*

2. **Which weather disrupts a hub, and how much?** For example, how much snow makes a "snow day"? Should heat be included by default? Do tropical storms count, or only hurricanes? Which flooding matters: river, flash, coastal or storm surge?
   *Default: snow day = 1.0" or more of snowfall, with 0.1"+ also reported. Hurricanes = 64 kt or more (the NHC definition). Floods = recorded flood events in the hub's county. Heat is included but can be switched off.*

3. **Users and success:** who is the primary user, the analysts or the committee? Who signs off? When is the December review, and what would make it a success for you?
   *Default: the analysts are the primary users. Success means a winter ranking where every hub's position is explained and sourced, and the same list comes back every time it's asked.*

4. **Security:** are there approved LLM providers? May question text be sent to an external LLM? What login is required? What logging and data-retention rules apply?
   *Default: a commercial LLM API with no training on our data, and a simple login for the demo. The LLM can only use read-only tools over our own data, and off-topic questions are refused. Questions, answers and the data version are logged for audit, with no personal data beyond a user ID.*

5. **Data freshness:** how often should the data refresh? Should the committee view be frozen at a fixed data date?
   *Default: a versioned snapshot refreshed manually. Every answer shows its "data as of" date.*

6. **Hubs:** could you send the hub list file Dana mentioned? We received only city names. Which is the 12th hub? Which states are Columbus and Kansas City in?
   *Default: 11 hubs, using the main airport weather stations for Columbus, OH and Kansas City, MO. A 12th hub can be added later without code changes.*

7. **Time windows:** please confirm "last year" means the calendar year and "winter" means November-March. How many years of history should we use?
   *Default: last year = 2025. Last winter = Nov 2025-Mar 2026. History = the last 30 complete years.*

8. **Midwest:** which states or hubs count as Midwest for you?
   *Default: the US Census Midwest, which gives Chicago, Minneapolis, Kansas City and Columbus.*

9. **Station data gaps:** when a weather station has missing days, should the tool flag it as insufficient data, use a nearby station, or exclude the hub?
   *Default: flag it and never count missing days as zero. Show data coverage for each hub.*

10. **"Tell me when something changes":** do you mean live weather warnings, or changes in a hub's figures after a data refresh?
    *Default: show changes since the last refresh. Nothing live.*

11. **Planning portal:** what technology and login does it use, and when would this need to live there?
    *Default: a standalone demo built on an API the portal can use later.*

12. **Out of scope:** please confirm that investment recommendations, forecasting and voice are out of scope for now.
    *Default: yes. The tool presents the evidence, and the investment decision stays with you.*

13. **Existing material:** could you share last year's spreadsheet and the output of last spring's pilot? Where does Dallas "keep showing up so high"?
    *Default: proceed without them and explain Dallas's position from the data.*

Thanks,
Yuval

**Separate process note to Ofek** (drafted; I'll confirm whether I sent it):

> Hi Ofek, a quick process question: for the AI session deliverable, I plan to include all the AI sessions I used for this assignment, exported in full. Let me know if you'd prefer a different format.
>
> Thanks,
> Yuval

## 7. Open items

- **Ofek's answers:** not received yet. Whatever isn't answered by 17:00 Israel time on Dec 8 goes ahead with its default. Record each answer, or its default, in the spec and in the design doc's assumptions section.
- **WMO-No. 1203** (WMO Guidelines on the Calculation of Climate Normals, 2017) hasn't been read. The NCEI copy returned 404, and the WMO library page was blocked from the cloud session. Sources disagree on the monthly missing-data rule: one says "more than 3 consecutive or 5 total missing days", the WMO Guide is cited as "11 or more total or 5 or more consecutive". Read the primary document before citing either. Until then, state our own completeness rule as an assumption.
- **Repo setup:** not done (details below).
- **AI sessions:** export the cloud session and every local session at the end.

## 8. Next steps

1. **Repo setup.** Use `gh`. If it's not installed or not logged in, tell me what to run and stop, don't work around it.
   1. Create a private GitHub repo `yuvals249/northline-weather`.
   2. Clone it into `/Users/yuval/Desktop/repositories/northline-weather`.
   3. Add GitHub's Python `.gitignore` (`gh api /gitignore/templates/Python --jq .source > .gitignore`) and a short README placeholder.
   4. Make the first commit and push it to `main`.
   5. Show me `git remote -v` and `git status`.
2. **Spec Kit:** run `specify init --here --ai claude` in the repo. It creates `.specify` and a local copy of the skills.
3. **Constitution:** draft it from section 4.
4. **Specify:** prepare the `/speckit-specify` input from sections 2, 3 and 6, using Ofek's answers or the defaults. Then run clarify, plan, tasks, analyze and implement.
5. **Design doc:** write it alongside the build, with every section the brief asks for (section 1).
6. **Before submitting:** check the run instructions work from a clean clone, decide whether the repo should be public, and attach all AI session exports.
One more thing: in the cloud session I added www.ncei.noaa.gov and library.wmo.int to your Default cloud environment’s allowed hosts. They have no effect on your Mac. If you won’t use cloud sessions for this, you can remove them in the environment settings.

Please update the handoff before I paste it locally:
1. Repo setup is done: yuvals249/northline-weather, private, cloned to /Users/yuval/Desktop/repositories/northline-weather, first commit pushed to main. Remove it from next steps.
2. The questions email to Ofek has NOT been sent yet. It's a final draft. I'll send it after running specify and clarify, in case they raise more questions worth asking. Change section 6 and the open items to say that.
3. The separate process note to Ofek won't be sent. Remove it.
4. Next steps should be: Spec Kit init, constitution, specify, clarify. Then stop before plan and list any new questions for Ofek that came up, so I can add them to the email.

Give me the full updated handoff as one block.

The full updated handoff is below. I made one change you didn’t ask for: it’s 13:47 Israel time now, and the draft still says “17:00 Israel time today”. If the email goes out after /speckit-clarify, Ofek may have only an hour or two. I added an open item to recheck that time before sending. The email text itself is unchanged.

# Handoff: Northline Freight home assignment

I'm continuing from a cloud Claude Code session. Below is everything decided so far. Please use only regular hyphens (-) in everything you write for me: no en or em dashes, in emails, docs, the README or code comments.

## 1. The assignment

- **Who it's for:** a home assignment from Moveo. Northline Freight is the fictional customer. Ofek (ofek.katzav@moveo.co.il) answers as the customer.
- **Deadline:** 11:00 Israel time, Wednesday Dec 9, 2026. Submit by Reply All to Shahar's assignment email, including Ofek.
- **Deliverables:**
  1. Source code with run instructions, runnable live in the follow-up interview. Deploying to a URL is preferred but not mandatory.
  2. A short design document covering: what the customer needs; what I built and didn't build, and why; assumptions and questions for the customer; system architecture (components and how they talk); repository structure; data storage choice.
  3. The full AI session(s), including the plan and everything relevant. This is mandatory, so export every AI session used for this assignment in full, including the cloud session this handoff comes from.
- **Guidance in the brief:** about one day of work. Clarity and reasoning over completeness. Python preferred. Any LLM provider. "A narrow scope done well is better than a broad scope done shallowly."

## 2. What the customer said (condensed)

Northline Freight runs regional distribution hubs in the US. Severe weather shuts hubs and costs money. Each year they get budget to harden a few hubs, and today it goes to "whoever shouts loudest". Two analysts spend October pulling weather history by hand into a spreadsheet nobody trusts.

- **Dana** (Director of Network Planning, the sender) wants the analysts to "just ask". Her example questions:
  - Which Midwest hubs get hit worst in winter.
  - Miami vs Houston for hurricanes and flooding.
  - How many snow days Denver had last year.
  - Why Dallas keeps showing up so high.
  - Follow-ups like "ok, and without heat?"

  Public data only, no budget for paid sources.
- **Marcus** (VP Operations): winter is what kills them. "I need a list I can defend", not a science project. There's no cost data per hub. He asked whether it can just say whether to invest in Miami.
- **Priya** (Finance) needs:
  - To see why hub A ranks above hub B.
  - The same list every time she asks, including in front of the committee.

  Last spring's pilot gave her and Rob different top threes on the same afternoon, and quoted a flood figure nobody could find. She asked whether the ranking is on frequency or on cost.
- **Rob** (Analyst) said:
  - The NOAA site was down half the time, so the tool must not depend on it being up while someone asks.
  - Stations have gaps. Last year's sheet counted blanks as zero, and LA came out safest for snow.
  - It would be nice if it said when something changes for a hub.
- **Sam** (IT) wants it inside their planning portal eventually, not another website. Security will ask what stops it being used as a free chatbot or being talked into things, and how you know it still works after a change.
- **Call notes:**
  - About 12 hubs matter, but the list has 11.
  - "Last year" means the calendar year for Dana. Rob looks at winters, November-March.
  - They have their own Midwest definition, which we didn't get.
  - Marcus asked about forecasting next winter, and Dana said not now.
  - Someone joked about asking by voice from the car.
- **Hubs (11):** Chicago, Minneapolis, Kansas City, Columbus, Denver, Dallas, Houston, Miami, Memphis, Los Angeles, Seattle.

## 3. Current state and decisions so far

- **Repo:** done. `yuvals249/northline-weather`, private, cloned to `/Users/yuval/Desktop/repositories/northline-weather`. The first commit (Python `.gitignore` and a README placeholder) is pushed to `main`.
- **No design or code yet.**
- **Questions email:** a final draft (section 6), not sent yet. It goes to Ofek as one email after Spec Kit specify and clarify, with any new questions they raise added.
- **Defaults:** each question in the email has a default, so no reply doesn't block the build. Recommendation: build with the defaults in parallel, and keep the answers as settings (config) so a late reply changes settings, not code.
- **Hosting cost:** not asked. The design doc states an assumption (free tier).
- **Hierarchy:** make no assumptions about who outranks whom. The brief gives only titles.
- **WMO missing-data rule:** cite none until WMO-No. 1203 has actually been read (see open items).
- **Spec Kit:** I want to use it for this project.

## 4. Principles the solution should follow

These come from the brief, even where the customer didn't say them outright:

1. **Rankings come from deterministic code, never from the LLM.** The LLM only turns questions into tool calls and puts tool results into words. This answers Priya's "different top threes".
2. **Every number traces to a source:** dataset, station, date range, and a "data as of" date. No number appears that didn't come from a tool. This answers the flood figure nobody could find.
3. **Data is collected ahead of time and stored locally.** Nothing depends on NOAA being up at question time.
4. **Missing data is never zero.** Coverage is shown, and a hub with too little data is flagged. On LA: it may really have the least snow. The fault was the method, which couldn't tell "no data" from "no snow". Check the data before asserting either way.
5. **Follow-up questions keep context** ("without heat" re-runs the same query with one parameter changed).
6. **Guardrails:** read-only tools only, off-topic questions refused, resistant to prompt injection.
7. **An evaluation suite:** fixed questions with known answers, plus determinism tests. This is how we show it still works after a change.
8. **API first,** so the portal can use it later, with a thin demo UI on top. This bridges Sam's "not another website" and the brief's preference for a URL.
9. **Honest refusals** for investment verdicts and forecasting.
10. **Hazards that don't apply show "not applicable", not zero** (e.g. hurricanes for inland hubs).
11. **Hubs, the Midwest definition and thresholds live in config.**
12. **Narrow scope:** winter is the obvious core, per Marcus.

## 5. Facts checked against official sources

- **US Census Midwest (12 states):** IL, IN, IA, KS, MI, MN, MO, NE, ND, OH, SD, WI. That puts Chicago, Minneapolis, Kansas City and Columbus (OH) in. Denver is in the West and Memphis in the South.
- **Snow:** NOAA defines measurable snowfall as 0.1" or more. NCEI and the regional climate centers count days with 0.1", 1.0", 2.0" and 5.0" or more. Regional climate centers use a July 1 to June 30 "snow season", a third season definition alongside the calendar year and Nov-Mar. There's no official "snow day" definition.
- **Hurricanes:** NHC defines a hurricane as sustained winds of 64 kt or more. HURDAT2 is the official track record.
- **FEMA National Risk Index:** 18 hazards, including cold wave and ice storm. FEMA defines an ice storm as 0.25" or more of ice accumulation. Its expected annual loss figures are losses to the surrounding community, not Northline's costs.
- **NOAA's billion-dollar disasters database** was retired after 2024. The archive for 1980-2024 is still available. Climate Central has relaunched it separately.

## 6. Questions email to Ofek (final draft, not sent yet)

This goes out after specify and clarify, with any new questions added. Before sending, update the reply cutoff time and day in the first paragraph so Ofek has a realistic window.

**To:** ofek.katzav@moveo.co.il
**Subject:** Northline Freight - clarifying questions before build

Hi Ofek,

A few questions before I build, ordered by how much each answer changes the design. Each has the default I'll use if I don't hear back by 17:00 Israel time today (Tue, Dec 8), so no reply won't block me.

1. **Ranking basis:** should hubs be ranked on how often severe weather happens, how severe it is, or days of disruption? Should winter dominate, as a winter-only headline list or with extra weight in a combined list? Do you have closure or delay records per hub, even without cost?
   *Default: the headline list is winter only, ranked by how often days cross published thresholds. Other hazards are ranked separately. Any combined view uses equal weights shown on screen. No cost figures.*

2. **Which weather disrupts a hub, and how much?** For example, how much snow makes a "snow day"? Should heat be included by default? Do tropical storms count, or only hurricanes? Which flooding matters: river, flash, coastal or storm surge?
   *Default: snow day = 1.0" or more of snowfall, with 0.1"+ also reported. Hurricanes = 64 kt or more (the NHC definition). Floods = recorded flood events in the hub's county. Heat is included but can be switched off.*

3. **Users and success:** who is the primary user, the analysts or the committee? Who signs off? When is the December review, and what would make it a success for you?
   *Default: the analysts are the primary users. Success means a winter ranking where every hub's position is explained and sourced, and the same list comes back every time it's asked.*

4. **Security:** are there approved LLM providers? May question text be sent to an external LLM? What login is required? What logging and data-retention rules apply?
   *Default: a commercial LLM API with no training on our data, and a simple login for the demo. The LLM can only use read-only tools over our own data, and off-topic questions are refused. Questions, answers and the data version are logged for audit, with no personal data beyond a user ID.*

5. **Data freshness:** how often should the data refresh? Should the committee view be frozen at a fixed data date?
   *Default: a versioned snapshot refreshed manually. Every answer shows its "data as of" date.*

6. **Hubs:** could you send the hub list file Dana mentioned? We received only city names. Which is the 12th hub? Which states are Columbus and Kansas City in?
   *Default: 11 hubs, using the main airport weather stations for Columbus, OH and Kansas City, MO. A 12th hub can be added later without code changes.*

7. **Time windows:** please confirm "last year" means the calendar year and "winter" means November-March. How many years of history should we use?
   *Default: last year = 2025. Last winter = Nov 2025-Mar 2026. History = the last 30 complete years.*

8. **Midwest:** which states or hubs count as Midwest for you?
   *Default: the US Census Midwest, which gives Chicago, Minneapolis, Kansas City and Columbus.*

9. **Station data gaps:** when a weather station has missing days, should the tool flag it as insufficient data, use a nearby station, or exclude the hub?
   *Default: flag it and never count missing days as zero. Show data coverage for each hub.*

10. **"Tell me when something changes":** do you mean live weather warnings, or changes in a hub's figures after a data refresh?
    *Default: show changes since the last refresh. Nothing live.*

11. **Planning portal:** what technology and login does it use, and when would this need to live there?
    *Default: a standalone demo built on an API the portal can use later.*

12. **Out of scope:** please confirm that investment recommendations, forecasting and voice are out of scope for now.
    *Default: yes. The tool presents the evidence, and the investment decision stays with you.*

13. **Existing material:** could you share last year's spreadsheet and the output of last spring's pilot? Where does Dallas "keep showing up so high"?
    *Default: proceed without them and explain Dallas's position from the data.*

Thanks,
Yuval

## 7. Open items

- **Questions email:** not sent. Add any new questions from specify and clarify, update the reply cutoff (the time was 13:47 Israel time on Dec 8 when this handoff was written), then send. Once answers arrive, or the cutoff passes, record each answer or its default in the spec and in the design doc's assumptions section.
- **WMO-No. 1203** (WMO Guidelines on the Calculation of Climate Normals, 2017) hasn't been read. The NCEI copy returned 404, and the WMO library page was blocked from the cloud session. Sources disagree on the monthly missing-data rule: one says "more than 3 consecutive or 5 total missing days", the WMO Guide is cited as "11 or more total or 5 or more consecutive". Read the primary document before citing either. Until then, state our own completeness rule as an assumption.
- **AI sessions:** export the cloud session and every local session at the end.

## 8. Next steps (stop after step 4)

1. **Spec Kit init:** run `specify init --here --ai claude` in `/Users/yuval/Desktop/repositories/northline-weather`. It creates `.specify` and a local copy of the skills.
2. **`/speckit-constitution`:** draft the principles from section 4.
3. **`/speckit-specify`:** describe what we're building and why, from sections 2, 3 and 6, using the defaults where Ofek hasn't answered. No technology choices yet.
4. **`/speckit-clarify`:** run it on the spec.
5. **Stop before `/speckit-plan`.** Give me:
   - Any new questions that only Northline can answer, which I'll add to the email. Each one needs a short default in the same style as section 6, and its place in the email's order by how much the answer would change the design.
   - Separately, the clarify questions that I can settle myself or that an official source answers, with your proposed answer and source for each.

   Don't send anything to Ofek, and don't start plan, tasks or code until I say so.