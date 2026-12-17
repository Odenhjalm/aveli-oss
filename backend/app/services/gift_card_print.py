"""Printable transactional gift cards. Codes stay out of URLs and external assets."""
from html import escape


def printable_gift_mail(*, subject, introduction, cards, action_label, action_url):
    cutouts = []
    for title, code, instructions in cards:
        cutouts.append(f"""
          <div style="break-inside:avoid;page-break-inside:avoid;margin:18px 0;padding:22px;
                      border:1px dashed #754554;background:#fffaf0;color:#482332">
            <p style="font-size:13px;letter-spacing:2px;margin:0">PRESENTKORT FRÅN AVELI</p>
            <h2 style="font:normal 24px Georgia,serif;margin:16px 0">{escape(title)}</h2>
            <p style="font:normal 16px monospace;overflow-wrap:anywhere">{escape(code)}</p>
            <p style="font-size:13px">{escape(instructions)}</p>
            <p style="font-size:14px">Till ____________________ &nbsp; Från ____________________</p>
          </div>""")
    return f"""<!doctype html><html lang="sv"><head><meta charset="utf-8">
        <title>{escape(subject)}</title></head><body style="margin:22px;font:16px/1.45 Arial,sans-serif">
        <main style="max-width:570px;margin:auto"><p>{escape(introduction)}</p>
        <p>Skriv ut mejlet och klipp längs den streckade kanten om du vill ge bort kortet på papper.</p>
        {''.join(cutouts)}
        <p><a href="{escape(action_url, quote=True)}">{escape(action_label)}</a></p></main></body></html>"""
