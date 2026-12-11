"""Verified listing facts, deterministic drafting, and proprietary checks."""
from collections import Counter
from decimal import Decimal
import re
from typing import Annotated, Literal
from unicodedata import normalize

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


Short = Annotated[str, StringConstraints(strip_whitespace=True, max_length=180)]
Line = Annotated[str, StringConstraints(strip_whitespace=True, max_length=800)]
Weight = Annotated[str, StringConstraints(pattern=r"^\d{1,5}(?:\.\d{1,3})?\s*(?:kg|g|mg)$")]


class Facts(Model):
    brand: Short = ""
    product_name: Short = ""
    composition: Short = ""
    ingredients: Short = ""
    net_weight: Weight | Literal[""] = ""
    evidence: Short = ""
    product_type: str = Field(default="", max_length=80, pattern=r"^[A-Z0-9_]*$")
    locale: Literal["en_IN", "en_GB", "en_US"] = "en_IN"
    keywords: list[Short] = Field(default_factory=list, max_length=30)

    @property
    def ready(self):
        return all((self.brand, self.product_name, self.composition, self.ingredients, self.net_weight,
                    self.evidence)) and grams(self.net_weight)[0] > 0


class Content(Model):
    title: str = Field(default="", max_length=500)
    bullets: list[Line] = Field(default_factory=list, max_length=15)
    description: str = Field(default="", max_length=8000)
    search_terms: str = Field(default="", max_length=1500)
    placement: list[Line] = Field(default_factory=list, max_length=12)
    a_plus: str = Field(default="", max_length=5000)
    faq: str = Field(default="", max_length=5000)
    creative: str = Field(default="", max_length=5000)

    @field_validator("bullets", "placement")
    @classmethod
    def remove_blank_lines(cls, values):
        return [item for item in values if item]


class Limits(Model):
    title: int = Field(default=150, ge=20, le=500)
    bullets: int = Field(default=5, ge=1, le=15)
    bullet: int = Field(default=250, ge=30, le=800)
    description: int = Field(default=1800, ge=100, le=8000)
    search_bytes: int = Field(default=200, ge=20, le=900)
    prohibited_phrases: list[Short] = Field(default_factory=list, max_length=30)


class Plan(Model):
    style: Literal["product_first", "composition_first", "pack_first"] = "product_first"
    priority: list[Literal["composition", "ingredients", "weight"]] = Field(default_factory=list, max_length=3)
    keywords: list[Short] = Field(default_factory=list, max_length=10)


RISK = re.compile(r"\b(?:cur(?:e|es|ing)|treats?|prevents?|heals?|weight[- ]loss|fat[- ]burn\w*|detox\w*|"
                  r"boosts? immunity|organic|certified|fssai approved|sugar[- ]free|gluten[- ]free|"
                  r"vegan|keto|diabet\w*|clinically proven|gmo[- ]free|allergen[- ]free|"
                  r"no side effects|best[- ]seller|guaranteed|number one|free shipping|"
                  r"money[- ]back|doctor recommended|preservative[- ]free|all[- ]natural|"
                  r"rich in|source of|low calorie|added sugars?)\b", re.I)
WEIGHT = re.compile(r"(?<!\w)(\d+(?:\.\d+)?)\s*(kilograms?|milligrams?|grams?|kg|mg|g)\b", re.I)
PERCENTAGE = re.compile(r"(?<!\w)(\d+(?:\.\d+)?)\s*%")
IDENTITY = re.compile(r"\b(?:arabica|robusta|chicory|decaf(?:feinated)?|freeze[- ]dried|"
                      r"spray[- ]dried|instant|ground|whole bean|caffeine[- ]free|"
                      r"sugar|dairy|milk|flavou?r(?:ed|ing)?|vanilla|hazelnut|cardamom|cinnamon|"
                      r"cocoa|chocolate|caramel|coconut|ginger|honey)\b", re.I)
FIELDS = ("title", "bullets", "description", "search_terms", "placement", "a_plus", "faq", "creative")


def words(text):
    return re.findall(r"[^\W_]+", normalize("NFKC", text).casefold())


def canonical(text):
    return " ".join(words(text))


def grams(text):
    factors = {"k": 1000, "m": Decimal(".001"), "g": 1}
    return [Decimal(amount) * factors[unit[0].casefold()] for amount, unit in WEIGHT.findall(text)]


def approved_keywords(facts):
    terms = list(dict.fromkeys(facts.keywords))
    vocabulary = set(words(" ".join((facts.brand, facts.product_name, facts.composition, facts.ingredients))))
    if "coffee" in vocabulary:
        vocabulary.update(("cafe", "café", "kaapi"))
    return [term for term in terms if words(term) and set(words(term)) <= vocabulary and not RISK.search(term)]


def draft(facts, limits, plan):
    atoms = {
        "composition": f"Coffee composition: {facts.composition}",
        "ingredients": f"Ingredients: {facts.ingredients}",
        "weight": f"Net weight: {facts.net_weight}",
    }
    primary = " ".join((facts.brand, facts.product_name))
    title = {
        "product_first": f"{primary}, {facts.net_weight}",
        "composition_first": f"{facts.brand} {facts.composition} · {facts.product_name}, {facts.net_weight}",
        "pack_first": f"{facts.brand} {facts.net_weight} {facts.product_name}",
    }[plan.style]
    if len(title) > limits.title:
        title = f"{primary}, {facts.net_weight}"
    order = list(dict.fromkeys([*plan.priority, *atoms]))
    details = [atoms[key] for key in order]
    selected = [term for term in dict.fromkeys([*plan.keywords, *approved_keywords(facts)])
                if term in approved_keywords(facts)][:10]
    description = f"{primary}.\n\n" + ". ".join(details) + "."
    terms, seen = [], set(words(f"{title} {description}"))
    for word in words(" ".join(selected)):
        if word not in seen and len(" ".join([*terms, word]).encode("utf-8")) <= limits.search_bytes:
            terms.append(word)
            seen.add(word)
    placements = []
    locations = {"title": title, "bullets": " ".join(details[:limits.bullets]), "description": description,
                 "backend search terms": " ".join(terms)}
    for term in selected:
        field = next((label for label, text in locations.items()
                      if f" {canonical(term)} " in f" {canonical(text)} "), None)
        placements.append(f"{term} · Keep in {field}." if field else
                          f"{term} · Review in the description if it reads naturally and adds useful detail.")
    return Content(
        title=title, bullets=details[:limits.bullets],
        description=description,
        search_terms=" ".join(terms),
        placement=placements,
        a_plus=f"Hero · {primary}\n\nPack facts\n" + "\n".join(details),
        faq=(f"What coffee composition is listed?\n{facts.composition}\n\n"
             f"What are the ingredients?\n{facts.ingredients}\n\nWhat is the net weight?\n{facts.net_weight}"),
        creative=("Use product photography from the selected SKU. Capture a front packshot and legible "
                  "close-ups of the ingredient and net weight panels. Match the current packaging. "
                  "Use the approved product name in the caption."),
    )


def audit(content, facts, limits):
    findings = []
    main = [content.title, *content.bullets, content.description]
    visible = " ".join(main)
    all_copy = "\n".join("\n".join(getattr(content, key)) if isinstance(getattr(content, key), list)
                        else getattr(content, key) for key in FIELDS)

    def issue(dimension, level, message):
        findings.append({"dimension": dimension, "level": level, "message": message})

    def bound(value, maximum, label):
        if value > maximum:
            issue("Completeness", "block", f"{label} exceeds the local limit of {maximum}.")

    bound(len(content.title), limits.title, "Title characters")
    bound(len(content.bullets), limits.bullets, "Number of bullets")
    for index, bullet in enumerate(content.bullets, 1):
        bound(len(bullet), limits.bullet, f"Bullet {index} characters")
    bound(len(content.description), limits.description, "Description characters")
    bound(len(content.search_terms.encode("utf-8")), limits.search_bytes, "Search-term UTF-8 bytes")
    if not all((content.title, content.bullets, content.description)):
        issue("Completeness", "block", "Title, at least one bullet, and description are required.")
    elif len(content.bullets) < min(3, limits.bullets):
        issue("Completeness", "review", "Consider adding distinct verified product details.")

    risk = sorted({match.group(0).casefold() for match in RISK.finditer(normalize("NFKC", all_copy))})
    text = " " + canonical(all_copy) + " "
    risk += [phrase for phrase in limits.prohibited_phrases if canonical(phrase)
             and f" {canonical(phrase)} " in text]
    if risk:
        issue("Prohibited claims", "block", "Review flagged claims: " + ", ".join(dict.fromkeys(risk)))
    if re.search(r"<[^>]+>|https?://", all_copy, re.I):
        issue("Prohibited claims", "block", "Remove markup and external links from the copy.")

    if not facts.ready:
        issue("Attribute consistency", "block", "Record brand, name, composition, ingredients, net weight and evidence.")
    else:
        reference = " ".join((facts.brand, facts.product_name, facts.composition, facts.ingredients))
        verified = set(canonical(match.group()) for match in IDENTITY.finditer(normalize("NFKC", reference)))
        mentions = set(canonical(match.group()) for match in IDENTITY.finditer(normalize("NFKC", all_copy)))
        if mentions - verified:
            issue("Attribute consistency", "block", "Unsupported product descriptors: " + ", ".join(sorted(mentions - verified)))
        title_vocabulary = set(words(reference + " with and"))
        extra_title = sorted(set(words(WEIGHT.sub("", normalize("NFKC", content.title)))) - title_vocabulary)
        if extra_title:
            issue("Attribute consistency", "block", "Title contains words outside the verified product facts: " + ", ".join(extra_title))
        if any(value != grams(facts.net_weight)[0] for value in grams(normalize("NFKC", all_copy))):
            issue("Attribute consistency", "block", "A stated weight differs from the verified net weight.")
        allowed_percentages = {Decimal(value) for value in PERCENTAGE.findall(normalize("NFKC", reference))}
        if any(Decimal(value) not in allowed_percentages for value in PERCENTAGE.findall(normalize("NFKC", all_copy))):
            issue("Attribute consistency", "block", "A stated percentage is missing from the verified facts.")
        if grams(facts.net_weight)[0] not in grams(normalize("NFKC", visible)):
            issue("Attribute consistency", "block", "Include the verified net weight in the visible listing.")
        normalized_visible = f" {canonical(visible)} "
        for field in ("brand", "composition", "ingredients"):
            if not canonical(getattr(facts, field)) or f" {canonical(getattr(facts, field))} " not in normalized_visible:
                issue("Attribute consistency", "block", f"Carry the verified {field} into the visible listing.")
        for match in re.finditer(r"(?<!\w)(?:(?:composition|ingredients)\s*:\s*|(?:made with|made from|contains)\s*:?\s+)([^;\n.!?]+)", all_copy, re.I):
            candidate = canonical(match.group(1))
            if candidate and candidate not in {canonical(facts.composition), canonical(facts.ingredients)}:
                issue("Attribute consistency", "block", "A composition or ingredient statement differs from the verified facts.")
                break

    if any(len(words(sentence)) > 32 for value in main for sentence in re.split(r"[.!?\n]", value)):
        issue("Readability", "review", "Break long sentences into shorter, factual statements.")
    if any(count > 1 for count in Counter(canonical(bullet) for bullet in content.bullets).values()):
        issue("Duplication", "review", "Remove repeated bullets.")
    search = words(content.search_terms)
    if len(set(search)) != len(search) or set(search) & set(words(visible)):
        issue("Duplication", "review", "Remove repeated backend terms and words already visible in the listing.")
    identity = set(words(" ".join((facts.brand, facts.product_name, facts.composition, facts.ingredients))))
    if identity and set(search) - identity - set(words(" ".join(approved_keywords(facts)))):
        issue("Keyword relevance", "review", "Verify backend search terms that are outside the recorded product vocabulary.")
    targets = approved_keywords(facts)
    present = f" {canonical(visible + ' ' + content.search_terms)} "
    coverage = [{"term": term, "present": f" {canonical(term)} " in present} for term in targets]
    if any(not item["present"] for item in coverage):
        issue("Keyword relevance", "review", "Review the placement of uncovered verified keywords.")
    dimensions = {name: max(0, 100 - sum(60 if item["level"] == "block" else 25 for item in findings
                                        if item["dimension"] == name))
                  for name in ("Keyword relevance", "Readability", "Completeness", "Duplication",
                               "Prohibited claims", "Attribute consistency")}
    assessable = bool(content.title or content.bullets or content.description)
    return {"label": "SellerPilot proprietary assessment", "score": round(sum(dimensions.values()) / len(dimensions))
            if assessable else None, "dimensions": dimensions if assessable else {}, "findings": findings, "coverage": coverage,
            "blocking": any(item["level"] == "block" for item in findings)}
