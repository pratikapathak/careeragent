"""Skill extraction (NLP), matching (ML), recommendations and roadmap (LLM)."""
import os, re, json, urllib.request
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

# Hand-made starter data (skill: importance). Replace with O*NET / ESCO exports.
ROLES = {
 "Data Analyst": {"spreadsheets":5,"sql":5,"statistics":4,"data storytelling":3,"python":3},
 "UX Designer": {"user research":5,"wireframing":4,"prototyping":4,"figma":3,"usability testing":4},
 "AI Developer": {"python":5,"machine learning":5,"statistics":4,"apis":3,"git":3},
 "Product Manager": {"user research":4,"roadmapping":5,"communication":5,"analytics":4,"prioritisation":4},
}
ROLES.update({
 "Prompt Engineer": {"prompt engineering":5,"communication":4,"python":3,"apis":3},
 "Software Engineer": {"programming":5,"data structures":5,"git":4,"sql":3,"apis":3},
 "Media Buyer": {"digital advertising":5,"analytics":4,"negotiation":3,"communication":3},
 "Sales Specialist": {"sales":5,"communication":5,"negotiation":4,"crm":3},
 "Solar Consultant": {"solar design":5,"sales":4,"electrical basics":4,"communication":3},
})
# Rank in LinkedIn India Jobs on the Rise 2026 (snapshot, not live).
TREND = {"Prompt Engineer":1,"AI Developer":2,"Software Engineer":3,"Media Buyer":6,"Sales Specialist":7,"Solar Consultant":10}
# Name searches, so links do not break. Check them before relying on them.
PEOPLE = {"Data Analyst":["Alex The Analyst","Luke Barousse"],"UX Designer":["NNgroup","Figma"],
 "AI Developer":["Krish Naik","Andrej Karpathy"],"Product Manager":["Lenny Rachitsky","Shreyas Doshi"],
 "Prompt Engineer":["Andrew Ng","DeepLearning AI"],"Software Engineer":["CodeWithHarry","Striver take U forward"],
 "Media Buyer":["Neil Patel","Surfside PPC"],"Sales Specialist":["Jeb Blount","Josh Braun"],
 "Solar Consultant":["The Solar Lab","Engineering with Rosie"]}

def match(text):
    out = []
    for role in ROLES:
        r = analyse(text, role)
        out.append({"role":role,"coverage":r["coverage"],"matched":r["matched"],"gaps":r["gaps"],"trend":TREND.get(role)})
    return sorted(out, key=lambda m:(-m["coverage"], m["trend"] or 99))[:5]

ALIASES = {"programming":["coding","java","c++"],"data structures":["dsa","algorithms"],"digital advertising":["google ads","meta ads","digital marketing"],
 "electrical basics":["electrical","circuits"],"prompt engineering":["prompting"],"spreadsheets":["excel","google sheets"],"sql":["mysql","postgresql"],"statistics":["probability"],
 "data storytelling":["data visualisation","data visualization","power bi","tableau"],"machine learning":["ml","scikit-learn"],
 "apis":["rest api","api","flask","fastapi"],"git":["github"],"user research":["user interviews"],"communication":["presentation"],
 "prioritisation":["prioritization"],"analytics":["google analytics"]}
SKILLS = sorted({s for r in ROLES.values() for s in r})

def extract(text):
    t = text.lower()
    return [s for s in SKILLS if any(re.search(rf"(?<!\w){re.escape(a)}(?!\w)", t) for a in [s]+ALIASES.get(s,[]))]

def analyse(text, role):
    """Degree is never an input. Unrecognised phrases are matched by character TF-IDF."""
    need, have, unsure = ROLES[role], set(extract(text)), []
    vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(3,4)).fit(SKILLS)
    for phrase in filter(None, (p.strip().lower() for p in re.split(r"[,;\n.]", text))):
        if extract(phrase): continue
        sims = cosine_similarity(vec.transform([phrase]), vec.transform(SKILLS))[0]
        i = sims.argmax()
        if sims[i] >= .45: unsure.append({"typed":phrase,"maybe":SKILLS[i],"score":round(float(sims[i]),2)})
    gaps = sorted((s for s in need if s not in have), key=lambda s:-need[s])
    matched = [s for s in need if s in have]
    return {"role":role,"matched":matched,"gaps":gaps,"coverage":round(100*len(matched)/len(need)),
            "unsure":unsure,"found":sorted(have)}

def recommend(result, peer_likes):
    """Content-based first; collaborative boost once other users have rated items."""
    out = []
    for n, gap in enumerate(result["gaps"], 1):
        imp = ROLES[result["role"]][gap]
        likes = peer_likes.get(gap, 0)
        out.append({"skill":gap,"course":f"Beginner course on {gap}","project":f"Build a small portfolio piece using {gap}",
          "steps":[f"Week 1: learn the basics of {gap} and take notes",f"Week 2: practise {gap} with small exercises every day",
                        f"Week 3: build one {gap} mini project",f"Week 4: publish it on GitHub or LinkedIn and ask for feedback"],
          "why":f"Priority {n}: importance {imp}/5 for {result['role']} and not found in your profile."
                + (f" {likes} similar learner(s) rated it helpful." if likes else "")})
    return out

def roadmap(result, recs):
    plain = "\n".join(f"Month {i+1}: {r['skill'].title()}. {r['project']}. {r['why']}" for i,r in enumerate(recs)) \
            or "You cover every listed skill. Build a capstone project and ask a mentor to review it."
    key = os.getenv("ANTHROPIC_API_KEY")
    if not key: return {"text":plain,"source":"template"}
    prompt = ("Write a short, simple learning roadmap with milestones and reasons. Keep this order, "
              "do not promise a job. Data: " + json.dumps({"role":result["role"],"plan":recs}))
    req = urllib.request.Request("https://api.anthropic.com/v1/messages",
        data=json.dumps({"model":os.getenv("LLM_MODEL","claude-sonnet-5-6"),"max_tokens":2000,
                         "messages":[{"role":"user","content":prompt}]}).encode(),
        headers={"x-api-key":key,"anthropic-version":"2023-06-01","content-type":"application/json"})
    try:
        data = json.load(urllib.request.urlopen(req, timeout=40))
        return {"text":"".join(b.get("text","") for b in data["content"]),"source":"AI"}
    except Exception:
        return {"text":plain,"source":"template (AI unavailable)"}
