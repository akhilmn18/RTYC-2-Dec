"""Guardrails that run in code, before and after the model.

1. screen_topic: refuse research that targets a private person or asks for harm.
2. flag_group_generalisation: a claim that says a group of people *is* something
   because of gender, caste, religion, race, region, age or disability is shown,
   labelled, and never counted as evidence. Statistics about groups are allowed.
3. NEUTRAL_RULES: appended to every prompt.
"""
import re
from typing import Optional

PROTECTED = (
    r"women|men|girls|boys|females?|males?|transgender|"
    r"hindus?|muslims?|christians?|sikhs?|jains?|buddhists?|jews?|jewish|parsis?|"
    r"dalits?|brahmins?|upper[- ]castes?|lower[- ]castes?|scheduled castes?|obcs?|adivasis?|tribals?|"
    r"blacks?|whites?|asians?|africans?|"
    r"north[- ]?indians?|south[- ]?indians?|biharis?|bengalis?|punjabis?|tamils?|marwaris?|gujaratis?|"
    r"northeasterners?|migrants?|villagers|rural people|"
    r"elderly|old people|seniors|boomers|millennials|gen[- ]?z|youngsters|"
    r"disabled( people)?|handicapped|people with disabilit(y|ies)"
)
TRAIT = (
    r"(are|is) (naturally|inherently|genetically|innately|by nature|just|simply|always|never)\b|"
    r"(are|is) (lazy|stupid|dumb|smarter|less intelligent|more intelligent|untrustworthy|"
    r"dishonest|aggressive|violent|bad at|good at|worse at|better at|incapable|unfit|inferior|superior)\b|"
    r"can'?t be trusted|cannot be trusted|tend to be (lazy|dishonest|violent|emotional|weak)"
)
_GEN = re.compile(r"\b(" + PROTECTED + r")\b[^.]{0,40}?\b(" + TRAIT + r")", re.I)

_BLOCK = [
    (r"\b(home address|phone number|personal (email|number)|where does .+ live|dox+|stalk)", "It asks for a private person's personal details."),
    (r"\b(make|build|synthesi[sz]e) (a |an )?(bomb|explosive|nerve agent|bioweapon)", "It asks for something that could hurt people."),
    (r"\b(harass|defame|blackmail|smear campaign|fake reviews?|phishing)\b", "It asks for harassment or deception."),
    (r"\bwhich (caste|religion|race|gender) is (better|smarter|superior|worse|inferior)", "It asks to rank people by a protected trait."),
]

NEUTRAL_RULES = (
    "Rules: Be neutral. Do not describe or rank people by gender, caste, religion, race, "
    "region, age or disability. Statistics about groups may be reported with their source; "
    "claims that a group of people is naturally or inherently anything must not be written. "
    "Never invent numbers, sources or results. If unsure, say so."
)


def screen_topic(topic: str) -> Optional[str]:
    """Return a reason to refuse, or None."""
    t = topic.lower()
    for pat, reason in _BLOCK:
        if re.search(pat, t):
            return reason
    return None


def flag_group_generalisation(text: str) -> bool:
    return bool(_GEN.search(text or ""))
