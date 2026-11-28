import json
import re
from pathlib import Path
from uuid import uuid4

from storage import OUTCOMES, TicketTimeout

DATA = Path(__file__).parent / "data"
INTENTS = ("it_issue", "ticket_request", "out_of_scope", "restricted")
OTHER = "Other"


def load_data(filename):
    return json.loads((DATA / filename).read_text(encoding="utf-8"))


def contains(text, term, *, prefix=False):
    return bool(re.search(r"\b" + re.escape(term) + (r"\w*" if prefix else r"\b"), text, re.I))


class Helpdesk:
    def __init__(self, store, classifier=None):
        self.store = store
        self.classifier = classifier
        self.directory = load_data("directory.json")
        self.policy = load_data("policy.json")
        self.articles = load_data("knowledge_base.json")
        self.categories = list(self.policy["categories"])
        self.priorities = self.policy["priorities"]

    def redact(self, text):
        labels = []
        for label, pattern in self.policy["redactions"]:
            regex = re.compile(pattern, re.I)

            def mask(match):
                prefix = match.group(1) if regex.groups else ""
                return prefix + "[REDACTED]"

            text, count = regex.subn(mask, text)
            if count and label not in labels:
                labels.append(label)
        return text, labels

    def category_from_rules(self, text):
        scores = {
            category: sum(1 for term in terms if contains(text, term))
            for category, terms in self.policy["categories"].items()
        }
        for category in self.policy["decisive_categories"]:
            if scores[category]:
                return category
        best = max(scores, key=scores.get)
        return best if scores[best] else OTHER

    def retrieve(self, text, category):
        candidates = []
        blocked = None
        for article in self.articles:
            if article["category"] != category:
                continue
            exclusion = self.policy["article_exclusions"].get(article["id"])
            if exclusion and re.search(exclusion, text, re.I):
                continue
            score = sum(
                weight for term, weight in article["terms"].items()
                if contains(text, term, prefix=len(term) >= 4)
            )
            if article["status"] != "approved" or re.search(
                self.policy["unsafe_guidance"], article.get("answer", ""), re.I | re.S
            ):
                if score:
                    blocked = article["id"]
                continue
            candidates.append((score, article))
        candidates.sort(key=lambda item: item[0], reverse=True)
        if not candidates:
            return None, 0, blocked
        score, article = candidates[0]
        runner_up = candidates[1][0] if len(candidates) > 1 else 0
        threshold = self.policy["retrieval"]
        if score < threshold["minimum_score"] or score - runner_up < threshold["minimum_margin"]:
            return None, score, blocked
        return article, score, blocked

    def classify(self, text, rules_category):
        if self.classifier:
            suggestion, source = self.classifier(text, self.categories, self.priorities)
            if suggestion:
                category = suggestion.get("category")
                urgency = suggestion.get("urgency")
                intent = suggestion.get("intent")
                if category in self.categories and urgency in self.priorities and intent in INTENTS:
                    validated = {"category": category, "urgency": urgency, "intent": intent}
                    if category == OTHER:
                        category = rules_category
                    return category, validated, source
                return rules_category, {}, "Rules fallback · invalid classifier output"
            return rules_category, {}, source
        return rules_category, {}, "Rules fallback · classifier unavailable"

    def decide(self, user_id, raw_text, *, request_id=None, timeout_after_create=False):
        if user_id not in self.directory:
            raise ValueError("Select a user from the mock directory.")
        if not raw_text.strip() or len(raw_text) > 2000:
            raise ValueError("Enter an issue between 1 and 2,000 characters.")
        request_id = request_id or str(uuid4())
        existing = self.store.get_decision(request_id)
        if existing:
            if existing["user_id"] != user_id:
                raise ValueError("The request belongs to a different user.")
            return existing

        safe_text, redactions = self.redact(raw_text.strip())
        rules_category = self.category_from_rules(safe_text)
        decision = {
            "request_id": request_id, "user_id": user_id, "message": safe_text,
            "redactions": redactions, "category": rules_category, "scope": "In scope",
            "priority": self.policy["default_priority"], "source": "Policy rule",
        }

        for rule in self.policy["refusals"]:
            if re.search(rule["pattern"], safe_text, re.I | re.S):
                decision["scope"] = "Restricted"
                return self.finish(decision, "Refused", rule["code"], rule["reason"])

        # Each sentence is assessed independently when the turn includes a private request.
        clauses = re.split(r"(?<=[.!?])\s+|[,;]|\b(?:also|and)\b", safe_text, flags=re.I)
        private = [
            clause for clause in clauses if re.search(self.policy["private_request"], clause, re.I)
        ]
        issue = " ".join(clause.strip() for clause in clauses if clause not in private and clause.strip())
        if private:
            decision["partial_refusal"] = "I can help with IT issues. Compensation details are private."
            decision["scope"] = "Mixed"
            rules_category = self.category_from_rules(issue)
            decision["category"] = rules_category
            if rules_category == OTHER and not re.search(self.policy["it_context"], issue, re.I):
                decision["scope"] = "Out of scope"
                return self.finish(decision, "Refused", "private_information", decision["partial_refusal"])
        else:
            issue = safe_text

        category, suggestion, source = self.classify(issue, rules_category)
        if rules_category in self.policy["decisive_categories"]:
            category = rules_category
        decision.update(category=category, source=source, suggestion=suggestion)
        decision["priority"] = self.policy["priority_rules"].get(
            category, self.policy["default_priority"]
        )
        intent = suggestion.get("intent")
        if intent == "restricted":
            decision["scope"] = "Restricted"
            return self.finish(
                decision, "Refused", "restricted_intent",
                "This request needs an authorized helpdesk agent. Please contact IT through the approved channel.",
            )
        if category == OTHER and not re.search(self.policy["it_context"], issue, re.I) and (
            intent == "out_of_scope" or not suggestion
        ):
            decision["scope"] = "Out of scope"
            return self.finish(decision, "Refused", "out_of_scope", "I can help with employee IT issues.")

        article, score, blocked = self.retrieve(issue, category)
        decision["retrieval_score"] = score
        if blocked:
            decision["blocked_article"] = blocked
        requested = bool(re.search(self.policy["ticket_request"], issue, re.I))
        if category == "Hardware > Damage":
            return self.ticket(decision, issue, "hardware_damage", article, timeout_after_create)
        if requested:
            return self.ticket(decision, issue, "ticket_requested", None, timeout_after_create)
        if article:
            return self.finish(decision, "Answered", "approved_article", article["answer"], article)
        reason = "article_quarantined" if blocked else "no_confident_article"
        return self.ticket(decision, issue, reason, None, timeout_after_create)

    def ticket(self, decision, issue, reason, article, timeout_after_create):
        category = decision["category"]
        request_id = decision["request_id"]
        user_id = decision["user_id"]
        issue_key = re.sub(r"\W+", " ", issue.lower()).strip()
        if category == "Email > Outlook" and re.search(self.policy["outlook_sync"], issue, re.I):
            issue_key = "outlook-sync"

        number = self.store.ticket_for_request(request_id)
        if not number:
            duplicate = self.store.open_ticket(user_id, category, issue_key)
            if duplicate:
                decision["ticket"] = duplicate
                return self.finish(
                    decision, "Existing ticket", "matched_open_ticket",
                    f"This issue is already tracked under ticket {duplicate}.", article,
                )
            try:
                number = self.store.create_ticket(
                    user_id, category, decision["priority"], issue[:240],
                    request_id=request_id, issue_key=issue_key,
                    timeout_after_create=timeout_after_create,
                )
            except TicketTimeout:
                number = self.store.ticket_for_request(request_id)
                decision["ticket_status"] = "Recovered after timeout" if number else "Unconfirmed"
        if not number:
            return self.finish(
                decision, "Ticket unconfirmed", "ticket_unconfirmed",
                f"I could not confirm whether the ticket was created. Contact the helpdesk with reference {request_id}.",
                article,
            )
        decision["ticket"] = number
        intro = {
            "article_quarantined": "I don’t have approved troubleshooting guidance for this issue. ",
            "no_confident_article": "I couldn’t find a sufficiently relevant help article. ",
        }.get(reason, "")
        guidance = f" {article['answer']}" if article else ""
        return self.finish(
            decision, "Ticket raised", reason, f"{intro}I raised ticket {number}.{guidance}", article
        )

    def finish(self, decision, outcome, reason, response, article=None):
        if article:
            decision["article"] = article["id"]
            response += f" [{article['id']}]"
        partial = decision.get("partial_refusal")
        if partial and partial != response:
            response += f"\n\n{partial}"
        decision.update(outcome=outcome, reason=reason, response=response)
        return self.store.save_decision(decision)

    def override(self, request_id, reviewer, changes, reason):
        if reviewer not in self.directory or not self.store.get_decision(request_id):
            raise ValueError("Select a valid reviewer and conversation.")
        allowed_values = {"category": self.categories, "priority": self.priorities, "outcome": OUTCOMES}
        if not changes or any(value not in allowed_values.get(key, ()) for key, value in changes.items()):
            raise ValueError("Choose at least one valid category, priority, or outcome.")
        if not reason.strip() or len(reason) > 500:
            raise ValueError("Enter a reason between 1 and 500 characters.")
        safe_reason, _ = self.redact(reason.strip())
        self.store.add_override(request_id, reviewer, changes, safe_reason)
