from django.conf import settings

SEVERITY_LEVELS = ("low", "medium", "high", "critical")
SEVERITY_RANK = {level: rank for rank, level in enumerate(SEVERITY_LEVELS)}

DEFAULT_UPVOTE_THRESHOLDS = {"medium": 3, "high": 6, "critical": 10}

def upvote_thresholds():
    """
    Returns the configured thresholds as ``[(severity, upvotes), ...]``, least severe first
    """
    thresholds = getattr(
        settings, "SEVERITY_UPVOTE_THRESHOLDS",
        DEFAULT_UPVOTE_THRESHOLDS
    )
    return sorted(thresholds.items(), key=lambda item: SEVERITY_RANK[item[0]])


def severity_from_upvotes(upvotes):
    """
    The severity a given number of upvotes alone justifies
    """
    reached = [level for level, needed in upvote_thresholds() if upvotes >= needed]
    return reached[-1] if reached else SEVERITY_LEVELS[0]

def effective_severity(reported_severity, upvotes):
    """
    The more severe of the reporter's choice and the community's escalation
    """
    return max(
        reported_severity, severity_from_upvotes(upvotes),
        key=SEVERITY_RANK.__getitem__
    )

def next_escalation(current_severity, upvotes):
    """
    The next level upvotes can escalate an incident to, and how many more votes that takes
    """
    for level, needed in upvote_thresholds():
        if SEVERITY_RANK[level] > SEVERITY_RANK[current_severity]:
            return {
                "severity": level,
                "threshold": needed,
                "upvotes_needed": max(needed - upvotes, 0)
            }
    return None