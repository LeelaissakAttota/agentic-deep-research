# Dashboard సెక్షన్లు — తెలుగులో సులభ వివరణ

ఈ గైడ్ dashboard లో మీరు చూసే ప్రతి సంఖ్య, ప్రతి బటన్ అర్థాన్ని చెబుతుంది. ఇది ఇంటర్వ్యూలో లేదా మరొకరికి చూపించేటప్పుడు ఉపయోగపడుతుంది.

---

## 1. Knowledge Base (జ్ఞాన భాండాగారం)

ఇది మీ అన్ని రీసెర్చ్ ల తర్వాత వచ్చిన **రిపోర్ట్లు, claims, citing sources, అప్‍లోడ్ చేసిన ఫైళ్లు** అన్నింటినీ ఒకేచోట చూపిస్తుంది.

### Categories
- **Research Reports** — పూర్తయిన రిపోర్ట్ల సంఖ్య.
- **Claims** — వాటిలోని పరిశీలించదగిన వాక్యాలు.
- **Web Sources / Documents / Images / Audio & Video** — ఎక్కడి నుంచి సమాచారం వచ్చిందో వర్గాలుగా.
- **Fact check** — మొత్తం claims లో ఎన్ని మద్దతు పొందాయి, ఎన్ని unverified అనే సారాంశం.

### Claims లో “62%, 73%, 52%” అంటే ఏమిటి?
ఇవి **claim confidence** విలువలు. ఇవి LLM వెరిఫికేషన్ కాదు — ఒక **heuristic (domain + source count ఆధారిత) అంచనా**:
- 0.75 పైన → **High**
- 0.55–0.75 → **Medium**
- 0.40–0.55 → **Unverified/Low**
- 0.40 కింద → **Low**

అందుకే 0.62 ని “62% Medium” అని చూపిస్తుంది. దీన్ని ఎప్పుడూ “నిజంగా ధృవీకరించబడింది” అని చెప్పకూడదు — రిపోర్ట్ లో దీనికి caveat ఉంటుంది.

### ట్యాబ్స్
- **Reports** — రిపోర్ట్ ల జాబితా; క్లిక్ చేస్తే పూర్తి రిపోర్ట్.
- **Claims** — claim, దాని confident label, cite చేసిన sources.
- **Files** — మీరు అప్‍లోడ్ చేసిన PDF/image/document/audio/video. ఇవి `data:` URLs గా రిపోర్ట్ లో భద్రపరచబడతాయి; ఫైళ్లు బయటికి పంపవు.
- **Memory** — కింద వివరించాను.
- **Graph** — కింద వివరించాను.

---

## 2. Memory / Search memory

- **Embeddings** — `sentence-transformers/all-MiniLM-L6-v2` (లోకల్ గా, ఫ్రీ).
- **Reranker** — ఐచ్ఛికం; ఆఫ్ అయితే lexical fallback.
- **Vector store** — pgvector లేదా లోకల్ FAISS/numpy.
- **Indexable items** — గత రిపోర్ట్ల claims + sources ఎన్ని retrieval కి అందుబాటులో ఉన్నాయి.
- **Report RAG** — RAG ఆన్ అయ్యిందా, ఏ index వాడుతోందా.
- **Search memory** — గత/rిపోర్ట్ claims మరియు sources లో ఒక ప్రశ్న వెతుకుతుంది. ఫలితాల్లోకి క్లిక్ చేస్తే ఆ రిపోర్ట్ కి వెళ్తుంది. ఇది **advisory retrieval** — కొత్త claim కి రుజువు కాదు.

---

## 3. Graph ట్యాబ్

ఉదాహరణ: **17 reports · 39 claims · 165 sources · 50 domains · 56 entities · 823 links**

| పదం | అర్థం |
|---|---|
| **Reports** | గ్రాఫ్ లో ఉన్న రిపోర్ట్లు |
| **Claims** | వాటి నుంచి తీసిన claims (నోడ్లు) |
| **Sources** | ఆ claims కి citation గా ఉన్న వెబ్ సోర్సులు |
| **Domains** | ఆ సోర్సులు ఏ డొమైన్ల నుంచి వచ్చాయి (doi.org, arxiv.org...) |
| **Entities** | claim/source లాంటి వస్తువులు (నోడ్లు) |
| **Links** | claim → source, source → domain లాంటి సంబంధాలు (edges) |

### “Max nodes shown 80 / 200” slider
గ్రాఫ్ చాలా పెద్దది కాబట్టి ఎన్ని నోడ్లు చూపాలో ఇక్కడ ఎంచుకుంటారు. డిఫాల్ట్ **80**, గరిష్టం **200**. చూపిన భాగం మాత్రమే కనిపిస్తుంది — మొత్తం డేటా పోదు.

### గ్రాఫ్ ఇమేజ్ ఎలా చదవాలి (ఇంటర్వ్యూ కోసం)
- **ఒక నోడ్** = ఒక claim లేదా source లేదా domain.
- **ఒక గీత (edge)** = “ఈ claim కి ఈ source మద్దతు ఇస్తుంది” లేదా “ఈ source ఈ domain కి చెందినది”.
- చిక్కుకున్న గీతాలు ఎక్కువగా ఉన్న చోట ఒకే source చాలా claims కి మద్దతు ఇస్తోందని అర్థం.
- ఇది **స్థానికంగా బిల్డ్ అయిన గ్రాఫ్**; బయటికి డేటా పంపదు.

### Most supporting sources
ఏ సోర్సు ఎక్కువ claims కి మద్దతు ఇచ్చిందో వరుసగా చూపిస్తుంది. ఉదా: “doi.org — 13 claims”.

### Sync graph to Neo4j
- ఇది **opt-in**. `ADR_NEO4J_URI` సెట్ చేసి `graph` extra ఇన్‍స్టాల్ చేస్తేనే కనిపిస్తుంది.
- మీరు ఇప్పుడు దాన్ని **unset** చేశారు — కాబట్టి “Neo4j sync unavailable” అనే హెచ్చరిక పోయింది. గ్రాఫ్ ఇప్పటికీ లోకల్ గా పనిచేస్తుంది.
- భవిష్యత్తులో Neo4j కి పంపాలంటే: `pip install -e ".[graph]"`, `ADR_NEO4J_URI=bolt://localhost:7687`, `ADR_NEO4J_PASSWORD=...`, తర్వాత “Sync graph to Neo4j”.

---

## 4. Sources పేజీ

- **Source types** — Academic (arXiv/Semantic Scholar/OpenAlex), Video (YouTube captions), Discussions (Reddit/Hacker News/Bluesky/Stack Exchange), Images (Wikimedia Commons), Documents (PDF/DOCX...), Web.
- **“Discussions” అంటే** — సోషల్/Q&A సోర్సులు: Reddit పోస్టులు, Hacker News స్టోరీలు, Bluesky పోస్టులు, Stack Exchange ప్రశ్నలు. ఇవి keyless గా చదువుతాయి.
- **Keep from browser** — Chrome extension తో మీరు చూస్తున్న వెబ్ పేజీని “as source” గా ఈ సిస్టమ్ లోకి పంపడం. ఇది లోకల్ లూప్‍బ్యాక్ కి మాత్రమే.
- **Cited sources (105)** — మీ రిపోర్ట్లలో ఎన్ని వెబ్ సోర్సులు citation గా వచ్చాయో ఆ సంఖ్య. ఎక్కువ అంటే ఎక్కువ పరిశోధన జరిగిందని అర్థం, కానీ నాణ్యతకు గుర్తు కాదు — దానికి Source Credibility advisory ఉంది.

---

## 5. Tools & Integration

- **Available tools** — ఇప్పుడు వీటికి **పనిచేసే on/off checkboxes** ఉన్నాయి (Settings → General → Enabled source tools). ఆఫ్ చేసిన tool ఆ రన్ లో వాడబడదు.
- **Switch లు ఎందుకు “On/Not Installed” గా కనిపిస్తాయి?** ఇవి వాస్తవ స్థితి: tool ఇన్‍స్టాల్ అయ్యిందా, లైవ్ మోడ్ లో ఉందా, కీ కావాలా అని చూపిస్తాయి.
- **Provider Health** — OpenRouter/Tavily వంటి providers configured గా ఉన్నాయా అని చూపిస్తుంది (కీ విలువలు చూపవు).
- **Scale backends** — Redis queue, PostgreSQL, artifact storage, tracing వంటి ఐచ్ఛిక సర్వీసుల స్థితి. ఆకుపచ్చ = configured/ready, నారింజ = off/needs setup.
- **Re-check backends** — సర్వీసుల స్థితి మళ్లీ చెక్ చేసి UI ని రిఫ్రెష్ చేస్తుంది.
- **“Unavailable: Knowledge graph Neo4j…”** — ఇప్పుడు తీసేశాం (config unset చేశాం). లోకల్ గ్రాఫ్ పనిచేస్తూనే ఉంటుంది.

---

## 6. Identity & Learning

- **Identity** — ఏజెంట్ యొక్క స్థిర వ్యక్తిత्वం: అది ఎలా ప్రవర్తించాలి, ఎలాంటి భాష వాడాలి, ఏ నియమాలు పాటించాలి.
- **Lessons** — గత రన్ల నుంచి నేర్చుకున్న, ధృవీకరించిన పాఠాలు. ఇవి తదుపరి రన్ లో context గా వాడతాయి.
- **Scores** — గత రన్లకు reflection ద్వారా వచ్చిన 0–100 స్కోర్లు. గ్రాఫ్ లో “with lessons vs without lessons” చూపిస్తుంది. ఇవి ఆఫ్‍లైన్ సిగ్నల్స్ ఆధారితం; product quality కొలత కాదు.

---

## 7. Settings

- **Theme** — ఇప్పుడు 4 థీములు: **Warm paper, Ocean, Forest, Slate**. మీరు ఎంచుకున్నది సేవ్ అయ్యి మళ్లీ లోడ్ అవుతుంది.
- **Time zone** — ఇప్పటికీ system default (IST); ఇతర టైమ్‍జోన్లు ఎంచుకోలేరు — ఇది ఒక documented limitation.
- **Default research mode** — `offline` (synthetic demo) లేదా `live` (నిజ వెబ్ + ఫ్రీ మోడల్స్). మీరు ఇప్పుడు live లో ఉన్నారు.
- **Items in Recent Researches** — “My Researches” లో ఎన్ని రోలు చూపాలి (3–15).
- **Interview / Demo Mode** — మీ కోరిక మేరకు **టోగుల్ తీసేశాం**. గతంలో ఉన్న `demo_mode=True` ని కూడా `False` చేశాం.
- **Enabled source tools** — ఇప్పుడు ఇక్కడ నుంచి ఏ source tools ని రన్ లో వాడాలో ఎంచుకోవచ్చు.

### ControlError 401 ఎందుకు వచ్చింది?
Dashboard Streamlit process కి `DEEP_RESEARCH_CONTROL_TOKEN` env లో పంపలేదు. Control API మాత్రం టోకర్న్ కలిగి ఉంది → Settings పేజీలు `/control/settings` ని పిలిచినప్పుడు 401 వచ్చింది. ఇప్పుడు Streamlit ని టోకర్న్ తో రీస్టార్ట్ చేశాం — **Research / Profile & preferences / Reminders / Account** అన్నీ ఎర్రర్ లేకుండా లోడ్ అవుతున్నాయి.

---

## 8. Project.card తీసేయడం
సైడ్‍బార్ లో ఉండే “Project / Phase v1.2.0 / Tools with a backend 100% / 28/28 tasks / View on GitHub” కార్డ్ ని మీ కోరిక మేరకు **తీసేశాం**. ఇప్పుడు సైడ్‍బార్ లో కేవలం నావిగేషన్ మాత్రమే ఉంది.

---

## చివరి గమనిక
ఈ dashboard లో చూపే అన్ని సంఖ్యలు **verifiable run data** నుంచి వస్తాయి. అవి “మంచి/చెడు” అని నిర్ణయించవు — అర్థం చేసుకోవడానికి సహాయపడతాయి. ముఖ్యంగా confidence, heuristic verdicts, coverage లాంటివి **advisory** మాత్రమే; అవి నిజమైన ధృవీకరణ కావు.
