def classify(matches):
    categories = sorted({m["category"] for m in matches})
    return categories
