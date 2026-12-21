"""Small illustrative catalog. Existing edits, deactivations and deletions are retained."""
from sqlalchemy import select

from app.catalog import (Category, Difficulty, Exam, ExamSubject, ExamTopic, Language,
                         QuestionType, Stage, Subject, Tag, Topic)

CATEGORIES = {
    "BANKING": ("Banking", "బ్యాంకింగ్"),
    "SSC": ("SSC", "ఎస్‌ఎస్‌సీ"),
    "RAILWAYS": ("Railways", "రైల్వేలు"),
    "UPSC": ("UPSC", "యూపీఎస్సీ"),
    "STATE_GOVT": ("State Government", "రాష్ట్ర ప్రభుత్వం"),
    "DEFENCE": ("Defence", "రక్షణ"),
    "TEACHING": ("Teaching", "బోధన"),
    "POLICE": ("Police", "పోలీస్"),
}
SUBJECTS = {
    "QUANT": ("Quantitative Aptitude", "పరిమాణాత్మక సామర్థ్యం"),
    "REASONING": ("Reasoning Ability", "తార్కిక సామర్థ్యం"),
    "ENGLISH": ("English Language", "ఆంగ్ల భాష"),
    "GK": ("General Knowledge", "సాధారణ జ్ఞానం"),
    "SCIENCE": ("General Science", "సామాన్య విజ్ఞానం"),
    "CURRENT_AFFAIRS": ("Current Affairs", "సమకాలీన అంశాలు"),
    "HISTORY": ("Indian History", "భారతదేశ చరిత్ర"),
    "POLITY": ("Indian Polity", "భారత రాజకీయ వ్యవస్థ"),
    "GEOGRAPHY": ("Geography", "భూగోళ శాస్త్రం"),
    "COMPUTER": ("Computer Knowledge", "కంప్యూటర్ పరిజ్ఞానం"),
    "TELUGU": ("Telugu Language", "తెలుగు భాష"),
}
EXAMS = [
    ("BANKING", "IBPS_PO", "IBPS PO", "ఐబీపీఎస్ పీఓ", "PRELIMS"),
    ("BANKING", "SBI_PO", "SBI PO", "ఎస్‌బీఐ పీఓ", "PRELIMS"),
    ("SSC", "SSC_CGL", "SSC CGL", "ఎస్‌ఎస్‌సీ సీజీఎల్", "TIER_1"),
    ("RAILWAYS", "RRB_NTPC", "RRB NTPC", "ఆర్ఆర్‌బీ ఎన్‌టీపీసీ", "CBT_1"),
    ("STATE_GOVT", "APPSC_G2", "APPSC Group 2", "ఏపీపీఎస్సీ గ్రూప్ 2", "SCREENING"),
]
STAGES = {
    "PRELIMS": ("Preliminary", "ప్రాథమిక పరీక్ష"),
    "TIER_1": ("Tier 1", "టియర్ 1"),
    "CBT_1": ("CBT 1", "సీబీటీ 1"),
    "SCREENING": ("Screening Test", "స్క్రీనింగ్ పరీక్ష"),
}
TOPICS = {
    "QUANT": [("ARITHMETIC", "Arithmetic", "అంకగణితం", None),
              ("PERCENTAGES", "Percentages", "శాతాలు", "ARITHMETIC"),
              ("PROFIT_LOSS", "Profit and Loss", "లాభనష్టాలు", "ARITHMETIC")],
    "REASONING": [("PUZZLES", "Puzzles", "పజిల్స్", None),
                  ("SEATING", "Seating Arrangement", "సీటింగ్ అమరిక", "PUZZLES")],
    "ENGLISH": [("GRAMMAR", "Grammar", "వ్యాకరణం", None)],
}


def seed(db):
    inserted = 0

    def ensure(model, keys, **defaults):
        nonlocal inserted
        row = db.scalar(select(model).filter_by(**keys).order_by(model.id.desc()).limit(1))
        if row is None:
            row = model(**keys, **defaults)
            db.add(row)
            db.flush()
            inserted += 1
        return row.id if row.live and row.is_active else None

    def named(model, entries):
        result = {}
        for order, (code, (en, te)) in enumerate(entries.items(), 1):
            extra = {"slug": code.lower().replace("_", "-")} if model is Category else {}
            result[code] = ensure(model, {"code": code}, name_en=en, name_te=te,
                                  display_order=order, **extra)
        return result

    named(Language, {"en": ("English", "ఆంగ్లం"), "te": ("Telugu", "తెలుగు")})
    named(Difficulty, {"EASY": ("Easy", "సులభం"), "MEDIUM": ("Medium", "మధ్యస్థం"),
                       "HARD": ("Hard", "కష్టం")})
    named(QuestionType, {"SINGLE_MCQ": ("Single correct MCQ", "ఒక సరైన సమాధానం")})
    named(Tag, {"PREVIOUS_YEAR": ("Previous Year", "గత సంవత్సరం"),
                "IMPORTANT": ("Important", "ముఖ్యమైనవి")})
    categories = named(Category, CATEGORIES)
    subjects = named(Subject, SUBJECTS)
    topics = {}
    for subject, entries in TOPICS.items():
        if not subjects[subject]:
            continue
        topics[subject] = {}
        for order, (code, en, te, parent) in enumerate(entries, 1):
            parent_id = topics[subject].get(parent)
            if parent and not parent_id:
                continue
            topics[subject][code] = ensure(
                Topic, dict(subject_id=subjects[subject], code=code),
                name_en=en, name_te=te, parent_id=parent_id, display_order=order)

    for order, (category, code, en, te, stage_code) in enumerate(EXAMS, 1):
        if not categories[category]:
            continue
        exam = ensure(Exam, dict(code=code), name_en=en, name_te=te,
                      exam_category_id=categories[category], display_order=order,
                      slug=code.lower().replace("_", "-"))
        if not exam:
            continue
        stage_en, stage_te = STAGES[stage_code]
        stage = ensure(Stage, dict(exam_id=exam, code=stage_code), name_en=stage_en,
                       name_te=stage_te, display_order=1)
        if not stage or category != "BANKING":
            continue
        for subject, nodes in topics.items():
            link = ensure(ExamSubject, dict(stage_id=stage, subject_id=subjects[subject]))
            if link:
                for topic_id in nodes.values():
                    if topic_id:
                        ensure(ExamTopic, dict(exam_subject_id=link, topic_id=topic_id))
    return inserted
