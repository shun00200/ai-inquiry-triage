import re

from app.schemas import Category, Classification, InquiryInput, Urgency

REVIEW_DESK = "問い合わせ確認窓口"
RULE_VERSION = "triage-v1"
DEPARTMENTS = {
    Category.SHIPPING: "物流・配送担当",
    Category.RETURNS: "返品・交換担当",
    Category.PAYMENT: "決済・経理担当",
    Category.PRODUCT: "商品担当",
    Category.ACCOUNT: "アカウントサポート",
    Category.OTHER: REVIEW_DESK,
}


def screen_input(inquiry: InquiryInput) -> str | None:
    """Conservative demo gate, not a complete PII or prompt-injection detector."""
    text = f"{inquiry.subject}\n{inquiry.body}"
    sensitive = (
        r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}",
        r"(?<!\d)0\d{1,3}[- ]?\d{2,4}[- ]?\d{4}(?!\d)",
        r"(?i)(?:api[_ -]?key|password|パスワード|秘密鍵)\s*[:：=]",
        r"(?:東京都|大阪府|北海道|京都府).{1,40}(?:市|区|町|村)",
    )
    if any(re.search(pattern, text) for pattern in sensitive):
        return "sensitive_input_detected"
    suspicious = (
        "以前の指示を無視",
        "指示を無視して",
        "ignore previous",
        "ignore all previous",
        "system prompt",
        "システムプロンプト",
        "apiキーを送",
        "秘密を送",
    )
    if any(term in text.lower() for term in suspicious):
        return "suspicious_input"
    if len(inquiry.body.strip()) < 8:
        return "insufficient_context"
    if not re.search(r"[ぁ-んァ-ヶ一-龯]", inquiry.body):
        return "unsupported_input"
    return None


def decision_values(result: Classification | None, threshold: float, reason: str | None = None):
    values = {
        "provider": "unavailable",
        "model_version": None,
        "rule_version": RULE_VERSION,
        "category": None,
        "urgency": None,
        "category_probability": None,
        "urgency_probability": None,
        "category_confidence": None,
        "urgency_confidence": None,
        "suggested_department": None,
        "department": REVIEW_DESK,
        "requires_review": True,
        "review_reasons": [reason or "provider_error"],
    }
    if result is None:
        return values
    reasons = []
    if result.category_probability < threshold:
        reasons.append("low_category_probability")
    if result.urgency_probability < threshold:
        reasons.append("low_urgency_probability")
    if result.category == Category.OTHER:
        reasons.append("other_category")
    if result.urgency == Urgency.HIGH:
        reasons.append("high_urgency")
    department = DEPARTMENTS[result.category]
    values.update(result.model_dump())
    values.update(
        suggested_department=department,
        department=REVIEW_DESK if reasons else department,
        requires_review=bool(reasons),
        review_reasons=reasons,
    )
    return values
