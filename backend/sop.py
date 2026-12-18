SOP = {
    "QA": [
        "Lighting",
        "Door lock and closer",
        "Glass and furniture",
        "Bathroom",
        "Cleanliness",
    ],
    "KIT": ["Bedside lamp", "Toiletries", "Towels", "Furniture", "Full kit received"],
}


def sample_items(kind, ref):
    """Illustrative answers for the original aggregate demo exports only."""
    items = dict.fromkeys(SOP[kind], True)
    if ref == "K04":
        items["Bedside lamp"] = items["Full kit received"] = False
    elif ref == "Q05A":
        items["Cleanliness"] = False
    return items
