"""Image text that holds an old form being renamed: listed in the preview, never edited.

Image text comes from generation (ai.vision image_pages: images on pages with a text layer, DOCX media) and is
model-transcribed, so a report is a pointer for the reviewer to fix the image in the source, not evidence that
the image says exactly this. Matching follows exact completion (whole words, abbreviation case, no hyphenated
compounds); the request's document scope applies.
"""
from .ai.completion import pattern


def image_reports(project, normalized, scope='both'):
    regexes = [(old, pattern(old)) for old, _ in normalized.values()]
    reports = []
    for doc in project['documents']:
        if scope != 'both' and doc['role'] != scope:
            continue
        for item in doc.get('image_text', []):
            forms = [old for old, regex in regexes if regex.search(item['text'])]
            if forms:
                reports.append({'role': doc['role'], 'source': item['source'], 'page': item['page'],
                                'text': item['text'], 'forms': forms})
    return reports
