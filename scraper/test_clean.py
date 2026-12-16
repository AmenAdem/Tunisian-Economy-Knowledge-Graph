"""Offline checks for the cleaner. Run: scraper/.venv/bin/python scraper/test_clean.py"""

from collections import Counter

from clean import (
    canonical_url,
    clean_article,
    dedup,
    detect_lang,
    norm,
    par_byline,
    strip_junk,
    to_tunis,
)

# --- dates: ilboursa wall clock is Tunis time whatever the offset says; others are real UTC ---
assert to_tunis("2026-10-16T19:15:10+02:00", "ilboursa") == "2026-10-16T19:15:10+01:00"
assert to_tunis("2025-12-22T09:00:00+01:00", "ilboursa") == "2025-12-22T09:00:00+01:00"
assert to_tunis("2026-10-16T19:15:10&#x2B;02:00", "ilboursa") == "2026-10-16T19:15:10+01:00"
assert to_tunis("2026-10-16T19:15:10Z", "ilboursa") == "2026-10-16T19:15:10+01:00"
assert to_tunis("2026-10-12T21:04:54+00:00", "webmanagercenter") == "2026-10-12T22:04:54+01:00"
assert to_tunis("2026-10-12T23:30:00+00:00", "businessnews") == "2026-10-13T00:30:00+01:00"  # crosses midnight
assert to_tunis("17 octobre 2026 à 10:32", "businessnews") == "2026-10-17T10:32:00+01:00"
assert to_tunis("16 octobre 2026, 17h48", "businessnews") == "2026-10-16T17:48:00+01:00"
assert to_tunis("16/10/26 18:52", "ilboursa") == "2026-10-16T18:52:00+01:00"
assert to_tunis(None, "ilboursa") is None and to_tunis("n/a", "ilboursa") is None

# --- text / urls / lang ---
assert norm("L’Etat  &amp;  « BCT »") == "L'Etat & « BCT »"
assert norm("Café") == "Café"  # NFC
assert canonical_url("https://WWW.ilboursa.com/marches/x_1?utm_source=fb&id=3&fbclid=abc#top") == \
    "https://www.ilboursa.com/marches/x_1?id=3"
assert detect_lang("البنك المركزي التونسي") == "ar" and detect_lang("La Banque centrale") == "fr"

# --- junk: one example per pattern type ---
ILBOURSA = """<article><p><strong>ASSAD publie ses indicateurs.</strong></p><p> </p>
<p style="text-align:center"><img src="x.jpg"></p>
<p>Les ventes s’établissent à 22,8 MDT.</p><h2>Un marché local</h2>
<p><span>▐</span> Lire aussi : <a href="/marches/y_1">ASSAD résiste</a></p>
<p>▐ Lire aussi :</p><p><a href="/marches/z_2">PLF 2027 : Pas d'impôts nouveaux</a></p>
<p>TUNINDEX 18638,99 -0,36%</p>
<p>La marge reste au-dessus de 40 %.</p>
<p>Omar EL Oudi</p>
<p class="dt_sign">Publié le 16/10/26 18:52</p>
<p>ACTUALITES RELATIVES</p><p>16/10/2026</p><p>Accord franco-allemand</p><p>WE ARE SOCIAL</p></article>"""
a = clean_article({"url": "https://www.ilboursa.com/marches/assad_65014?utm_medium=x", "title": "ASSAD",
                   "published_at": None, "html": ILBOURSA, "scraped_at": "2026-10-17T10:00:00+01:00"}, "ilboursa")
assert a["body_text"] == ("ASSAD publie ses indicateurs.\n\nLes ventes s'établissent à 22,8 MDT.\n\n"
                          "Un marché local\n\nLa marge reste au-dessus de 40 %."), a["body_text"]
assert a["lead"] == "ASSAD publie ses indicateurs."
assert a["author"] == "Omar EL Oudi"  # byline line before 'Publié le'
assert a["published_at"] == "2026-10-16T18:52:00+01:00"  # fallback from 'Publié le'
assert a["url"] == "https://www.ilboursa.com/marches/assad_65014" and a["lang"] == "fr"

body, byline, _ = strip_junk(["Texte.", "Communiqué", "Publié le 01/02/26 10:00"])
assert body == ["Texte."] and byline == "Communiqué"

# businessnews: stray quote glyphs join their neighbours, initials sign-off dropped, paywall banner dropped
body, _, _ = strip_junk(["Le PDG a déclaré", "«", "nous restons confiants", "»", "Article réservé aux abonnés",
                         "Fin.", "M.B.Z"])
assert body == ["Le PDG a déclaré", "« nous restons confiants »", "Fin."], body
assert strip_junk(["Fin.", "I.N."])[0] == ["Fin."] and strip_junk(["La BIAT", "BIAT"])[0] == ["La BIAT", "BIAT"]

# webmanagercenter: share block, empty p/div, iframe, photo credit; 'Crédit bancaire' is body text
WMC = """<div class="td-post-content"><p> </p><p>Le crédit progresse.</p><div class=""> </div>
<p>Crédit bancaire en hausse de 3 %.</p><p>Photo : TAP</p><iframe src="v"><p>x</p></iframe>
<div class="essb_links essb_counter"><ul><li>Facebook</li><li>Twitter</li></ul></div></div>"""
w = clean_article({"url": "https://www.webmanagercenter.com/2026/10/12/1/a/", "title": "t", "lang": "fr-FR",
                   "published_at": "2026-10-12T21:04:54+00:00", "category": {"0": "Bourse", "1": "Tunisie"},
                   "html": WMC}, "webmanagercenter")
assert w["body_text"] == "Le crédit progresse.\n\nCrédit bancaire en hausse de 3 %.", w["body_text"]
assert w["category"] == ["Bourse", "Tunisie"] and w["lang"] == "fr"
stub = '<div class="td-post-content"><p>La suite de l’article sur : http://www.infotunisie.com/x.html</p></div>'
assert clean_article({"url": "u", "html": stub}, "webmanagercenter") is None  # legacy redirect stub -> empty
assert clean_article({"url": "u", "html": None}, "ilboursa") is None

# --- dedup: id (latest scrape wins), content hash, near-duplicate titles across sources within 2 days ---
def art(url, source, title, body, published, scraped="2026-10-17T10:00:00+01:00"):
    return clean_article({"url": url, "title": title, "published_at": published, "scraped_at": scraped,
                          "html": f"<p>{body}</p>"}, source)

rows = [
    art("https://ilboursa.com/a_1", "ilboursa", "BIAT : résultats", "v1", "2026-10-10T10:00:00+01:00", "2026-10-17T09:00:00+01:00"),
    art("https://ilboursa.com/a_1?utm_source=x", "ilboursa", "BIAT : résultats", "v2", "2026-10-10T10:00:00+01:00", "2026-10-17T11:00:00+01:00"),
    art("https://wmc.com/b", "webmanagercenter", "Autre titre", "v2", "2026-10-10T12:00:00+00:00"),  # same body as v2
    art("https://bn.com/c", "businessnews", "La BCT maintient son taux directeur à 7,5%", "x", "2026-10-11T08:00:00+00:00"),
    art("https://wmc.com/d", "webmanagercenter", "La BCT maintient son taux directeur à 7,5 %", "y", "2026-10-12T09:00:00+00:00"),
    art("https://ilboursa.com/e_2", "ilboursa", "La BCT maintient son taux directeur à 7,5%", "z", "2026-10-20T09:00:00+01:00"),  # > 2 days
    art("https://bn.com/f", "businessnews", "La BCT maintient son taux directeur à 7,5%!", "w", "2026-10-11T09:00:00+00:00"),  # same source
]
stats = Counter()
out = {a["url"]: a for a in dedup(rows, stats)}
assert (stats["deduped_id"], stats["deduped_hash"], stats["deduped_title"]) == (1, 1, 1), stats
assert out["https://ilboursa.com/a_1"]["body_text"] == "v2"  # latest scraped_at kept
assert out["https://ilboursa.com/a_1"]["also_published_at"] == ["https://wmc.com/b"]  # earliest copy kept
assert out["https://bn.com/c"]["also_published_at"] == ["https://wmc.com/d"]
assert "https://ilboursa.com/e_2" in out and "https://bn.com/f" in out and len(out) == 4
print("ok")

# audit 2026-10-17 (ilboursa): inline "Par X" byline, "Lire aussi aussi" typo, link text taken as byline
body, byline, _ = strip_junk(["Texte.", "Par Hakim CHERIF", "Suite.", "▐ Lire aussi aussi : L'OCDE relève ses prévisions"])
assert body == ["Texte.", "Suite."] and byline == "Hakim CHERIF", (body, byline)
body, byline, _ = strip_junk(["Texte.", "Lire l'intégralité de l'analyse", "Publié le 16/10/26 18:52"])
assert byline is None and body[-1] == "Lire l'intégralité de l'analyse", (body, byline)
assert strip_junk(["Par ailleurs, la BCT a relevé son taux."])[0] == ["Par ailleurs, la BCT a relevé son taux."]
print("ok audit fixes")

# audit 2026-10-17 (webmanagercenter): kiosque download block
assert strip_junk(["Texte.", "[Télécharger] [Retour au Kiosque]", "Télécharger (PDF, Inconnu)", "Accès : kiosque WMC"])[0] == ["Texte."]
print("ok wmc kiosque")

# audit 2026-10-17 (businessnews): glued teaser titles, photo captions (incl. typo), sign-off initials after them
body = strip_junk(["Texte.", "Lire aussiDélestages : 194 localités", "Suite.", "I.N.", "*Phtoto d'illustration",
                   "Lire également Eau coupée", "Crédit photo : TAP"])[0]
assert body == ["Texte.", "Suite."], body
assert strip_junk(["Lire aussi :", "Titre du lien", "Texte."])[0] == ["Texte."]
assert strip_junk(["À lire les chiffres, la BCT s'inquiète."])[0] == ["À lire les chiffres, la BCT s'inquiète."]
print("ok businessnews junk")
assert strip_junk(["Texte.", "I.N.", "*Photo d'illustrtaion", "Images : Business News", "N.J", "N.J"])[0] == ["Texte."]
print("ok businessnews junk 2")

# inline "Par <name>" bylines: shapes seen in the 2026-10-17 data (title, particles, job title, last paragraph)
for line, name in [("Par Hakim CHERIF", "Hakim CHERIF"), ("Par Dr. Anis Wahabi", "Dr. Anis Wahabi"),
                   ("Par Dr Abdelbasset Sammari", "Dr Abdelbasset Sammari"),
                   ("Par Mohamed Salah Ben Ammar", "Mohamed Salah Ben Ammar"),
                   ("Par Amin Ben Khaled, avocat au barreau de Tunis", "Amin Ben Khaled"),
                   ("**Par Omar Besbes**", "Omar Besbes"), ("Par Sofiène WERIEMI", "Sofiène WERIEMI")]:
    assert par_byline(line) == name, (line, par_byline(line))
# ordinary sentences are never bylines
for line in ["Par ailleurs, la BCT a relevé son taux.", "Par rapport à 2025, les ventes reculent.",
             "Par conséquent, le dinar baisse.", "Par décision du ministre, la mesure est suspendue.",
             "Par Rapport à 2025", "Par Ailleurs", "Par un logiciel qui remplace une tâche.",
             "Par Mohamed Salah Ben Ammar Ali Hassan Saïd", "Hakim CHERIF", "Par Hakim CHERIF a annoncé hier que."]:
    assert par_byline(line) is None, line
body, byline, _ = strip_junk(["Lead.", "Par Dr. Anis Wahabi", "Suite.", "Par ailleurs, la BCT agit."])
assert body == ["Lead.", "Suite.", "Par ailleurs, la BCT agit."] and byline == "Dr. Anis Wahabi", (body, byline)
body, byline, _ = strip_junk(["Texte.", "Suite.", "Fin.", "Par Abdelbasset Sammari"])  # closing byline
assert body == ["Texte.", "Suite.", "Fin."] and byline == "Abdelbasset Sammari"
body, byline, _ = strip_junk(["Un.", "Deux.", "Trois.", "Par Hakim CHERIF", "Fin."])  # mid-article: not a byline position
assert byline is None and "Par Hakim CHERIF" in body
r = clean_article({"url": "u", "html": "<p>Lead.</p><p>Par Omar Besbes</p><p>Texte.</p>"}, "ilboursa")
assert r["author"] == "Omar Besbes" and r["body_text"] == "Lead.\n\nTexte."
r = clean_article({"url": "u", "author": "Nadya Daoud", "html": "<p>Par Ridha Zahrouni</p><p>Texte.</p>"}, "businessnews")
assert r["author"] == "Nadya Daoud" and r["body_text"] == "Texte."  # a page author wins; the byline is still dropped
print("ok inline bylines")

# empty category/tags are null, filled ones stay lists
r = clean_article({"url": "u", "category": [], "tags": None, "html": "<p>x</p>"}, "ilboursa")
assert r["category"] is None and r["tags"] is None
r = clean_article({"url": "u", "category": "", "tags": {}, "html": "<p>x</p>"}, "webmanagercenter")
assert r["category"] is None and r["tags"] is None
r = clean_article({"url": "u", "category": ["A", " "], "tags": "x, y", "html": "<p>x</p>"}, "businessnews")
assert r["category"] == ["A"] and r["tags"] == ["x", "y"]
print("ok null lists")

# apostrophe/quote policy: typographic -> ASCII, guillemets kept
assert norm("l’État “x” ‘y’ « z »") == "l'État \"x\" 'y' « z »"
print("ok quote policy")
