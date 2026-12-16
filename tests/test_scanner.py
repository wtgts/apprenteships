"""Run with:  python -m pytest -q"""
import json
from datetime import date, timedelta
from pathlib import Path

import pytest
import requests

from scanner.cli import relative_dates
from scanner.evaluate import assess
from scanner.models import Opportunity
from scanner.region import classify, point_in_sw, postcode_in_sw
from scanner.requirements import analyse, parse_ucas
from scanner.sources.base import parse_text_date
from scanner.sources.faa import _parse_listing, _vacancy_to_opp
from scanner.sources.pages import _page_status, extract_links

HELD = ["Economics", "Business", "Geography"]
PROFILE = {"a_levels": HELD, "max_ucas_points": 112, "levels": [6, 7], "min_fit": "possible",
           "exclude_if_degree_required": True, "exclude_internal_only": True, "gcse": {}}
FIX = Path(__file__).parent / "fixtures"


# ------------------------------------------------------------------ UCAS / grade parsing
@pytest.mark.parametrize("text,expected", [
    ("Minimum of 112 UCAS points from top three A levels.", 112),
    ("You will need 120 UCAS points (BBB at A level or equivalent).", 120),
    ("Three A levels at BBC or equivalent", 112),
    ("128 UCAS points (ABB at A-Level or equivalent)", 128),
    ("UCAS points in: any (grade 96)", 96),
    ("A Level in any subject at grade C (96 UCAS Points)", 96),
    ("3 A levels at grades A*-C", 96),
    ("Two A levels at grade C or above", 64),
    ("BTEC Extended Diploma DMM or A levels BBB", 112),
    ("A levels CCC (or 96 UCAS points)", 96),
    ("Typical offer AAB at A level", 136),
    ("A*AA at A level", 152),
    ("Watch BBC News tonight. Great team.", None),
    ("We do not use UCAS points.", None),
    ("old tariff 260 UCAS points", None),
    ("Work 37.5 hours per week, 25 days holiday", None),
    ("A level any subject, grade C (96 UCAS)", 96),
    ("GCSE Maths & English grade 4; up to 112 UCAS reported", 112),
    ("minimum 96 UCAS", 96),
    ("Applications open in 2027 UCAS", None),
    # Find an Apprenticeship advert pages
    ("GCSE in: English (grade 4-9) Maths (grade 4-9) UCAS points in: any (grade 96)", 96),
    ("Essential qualifications A Level in: any (grade B) any (grade B) any (grade C)", 112),
    ("A Level in: Economics (grade B) any (grade C) any (grade C)", 104),
    ("A Level in: Maths (grade B)", None),
])
def test_ucas(text, expected):
    assert parse_ucas(text)[0] == expected


def test_required_subject_detected():
    info = analyse("Minimum 112 UCAS points including Maths A Level, grade BBC.", held=HELD)
    assert "Maths" in info.required_missing_subjects


def test_gcse_maths_not_treated_as_a_level():
    info = analyse("GCSE Maths grade 6 and English grade 4; A levels CCC (or 96 UCAS points)", held=HELD,
                   gcse_profile={"maths": 5})
    assert info.required_missing_subjects == []
    assert info.min_ucas == 96
    assert info.gcse_short  # maths 6 needed, user has 5


def test_preferred_subject_is_not_required():
    info = analyse("A levels: Maths, Economics or Geography preferred. 104 UCAS points.", held=HELD)
    assert info.required_missing_subjects == []
    assert set(info.matched_subjects) >= {"Economics", "Geography"}


def test_degree_required_and_not():
    assert analyse("You must hold an honours degree at 2:1 or above.", held=HELD).degree_required
    assert not analyse("You must not already have a degree.", held=HELD).degree_required
    assert not analyse("You will graduate with a BSc (Hons) degree.", held=HELD).degree_required


def test_internal_only():
    assert analyse("This vacancy is only open to existing staff.", held=HELD).internal_only


def test_structured_quals():
    info = analyse("", quals=[{"qualificationType": "A Level", "subject": "Maths", "grade": "B", "weighting": "Essential"}],
                   held=HELD)
    assert info.required_missing_subjects and "Maths" in info.required_missing_subjects[0]
    info = analyse("", quals=[{"qualificationType": "A Level", "subject": "Geography", "grade": "C", "weighting": "Desired"}],
                   held=HELD)
    assert info.matched_subjects == ["Geography"] and info.min_ucas == 96 and not info.ucas_firm


# ------------------------------------------------------------------ region
@pytest.mark.parametrize("pc,ok", [("BS16 1EJ", True), ("EX2 7HY", True), ("TR1 3AY", True), ("GL50 1QA", True),
                                   ("SP10 1AA", False), ("BH24 1AA", False), ("CF10 1AA", False), ("SW1A 2HQ", False)])
def test_postcodes(pc, ok):
    assert postcode_in_sw(pc) is ok


@pytest.mark.parametrize("name,lat,lon,ok", [
    ("Penzance", 50.118, -5.537, True), ("Cheltenham", 51.8994, -2.0783, True), ("Swindon", 51.5558, -1.7797, True),
    ("Bournemouth", 50.7192, -1.8808, True), ("Cardiff", 51.4816, -3.1791, False), ("Southampton", 50.9097, -1.4044, False),
    ("Andover", 51.2111, -1.4919, False), ("Oxford", 51.752, -1.2577, False), ("Hereford", 52.0565, -2.716, False),
])
def test_polygon(name, lat, lon, ok):
    assert point_in_sw(lat, lon) is ok, name


def test_classify_text():
    assert classify(location_text="Bristol, Avon")[0] == "yes"
    assert classify(location_text="London")[0] == "no"
    assert classify(body_text="Office in Exeter (EX2 7HY)")[0] == "yes"
    assert classify(location_text="Somerset House, London")[0] == "no"


# ------------------------------------------------------------------ whole assessment on sample API data
def _sample():
    data = json.loads((FIX / "faa_sample.json").read_text())
    relative_dates(data["vacancies"])
    return {o.title: o for o in (_vacancy_to_opp(v) for v in data["vacancies"])}


def test_sample_buckets():
    opps = _sample()
    got = {t: assess(o, PROFILE).bucket for t, o in opps.items()}
    assert got["Chartered Surveyor Degree Apprentice"] == "match"
    assert got["Business Management Degree Apprentice"] == "match"
    assert got["Town Planning Degree Apprentice"] == "match"
    assert got["Audit & Assurance Apprentice (ACA)"] == "likely"
    assert got["Environmental Practitioner Degree Apprentice"] == "check"
    for t in ["Solicitor Apprentice", "Data Scientist Degree Apprentice", "Economist Degree Apprentice",
              "Business Administrator Apprentice", "MSc Level 6 Chartered Surveyor Apprentice",
              "Registered Nurse Degree Apprentice", "Supply Chain Degree Apprentice"]:
        assert got[t] == "excluded", t


def test_raise_threshold_lets_128_through():
    o = _sample()["Solicitor Apprentice"]
    assert assess(o, dict(PROFILE, max_ucas_points=128)).bucket in ("match", "likely")


# ------------------------------------------------------------------ HTML parsing
FAA_LISTING = """
<html><body><ul>
<li class="das-search-results__list-item">
  <h2><a href="/apprenticeship/VAC2000068272">Quantity Surveyor Degree Apprentice - Swindon</a></h2>
  <p>AtkinsRéalis</p><p>Swindon (SN1 1EP)</p>
  <p>Training course Chartered surveyor (degree) (level 6)</p>
  <p>Closes on Thursday 25 February 2027</p><p>Start date Monday 6 September 2027</p>
</li>
<li><h2><a href="/apprenticeship/VAC2000000001">Business Administrator</a></h2><p>Some Ltd</p>
  <p>Bristol (BS1 4DJ)</p><p>Training course Business administrator (level 3)</p><p>Closes in 10 days</p></li>
</ul></body></html>"""


def test_faa_listing_parser():
    items = _parse_listing(FAA_LISTING, "https://www.findapprenticeship.service.gov.uk")
    assert [i.key for i in items] == ["2000068272", "2000000001"]
    a = items[0]
    assert a.level == 6 and a.postcodes == ["SN1 1EP"] and a.closing_date == "2027-02-25"
    assert a.employer == "AtkinsRéalis"
    assert items[1].level == 3


def test_extract_links_and_status():
    html = """<html><body><nav><a href='/apprenticeships'>Apprenticeships</a></nav>
    <div><h3>Degree Apprenticeship - Business Management (Bristol)</h3><a href='/jobs/123'>Read more</a></div>
    <a href='/jobs/456?utm_source=x'>Solicitor Apprenticeship - Exeter 2027</a>
    <a href='/privacy'>Apprenticeship privacy notice</a>
    <p>Applications for our 2027 degree apprenticeships are now open. Apply now!</p></body></html>"""
    links = extract_links(html, "https://example.org/careers", ["apprentic"])
    titles = [t for _, t, _ in links]
    assert "Degree Apprenticeship - Business Management (Bristol)" in titles
    assert "Solicitor Apprenticeship - Exeter 2027" in titles
    assert all("privacy" not in u for u, _, _ in links)
    assert all("utm_source" not in u for u, _, _ in links)
    assert _page_status("Applications for 2027 are now open. Apply now")[0] == "open"
    assert _page_status("Applications are closed. Register your interest for 2027.")[0] == "soon"
    assert _page_status("Applications open in October 2027.")[0] == "soon"
    assert _page_status("Applications have now closed.")[0] == "closed"


def test_text_dates():
    assert parse_text_date("Friday 6 January 2027") == "2027-01-06"
    assert parse_text_date("19th Feb 2027") == "2027-02-19"
    assert parse_text_date("February 19th, 2027") == "2027-02-19"
    assert parse_text_date("Closes in 10 days") == (date.today() + timedelta(days=10)).isoformat()


# ------------------------------------------------------------------ repeat scans keep details, notify once
def test_repeat_scans_keep_details_and_notify_once(tmp_path):
    from scanner import config as config_mod
    from scanner.pipeline import scan
    from scanner.sources.base import SourceResult

    cfg = config_mod.load(str(tmp_path / "missing.yaml"))
    cfg["_root"] = str(tmp_path)
    cfg["_secrets"] = {}
    cfg["notify"]["desktop"] = False
    cfg["sources"]["watchlist"]["file"] = "none.yaml"

    def result(detailed: bool):
        o = Opportunity(source="page:test", key="https://x.org/job/1", title="Business Management Degree Apprenticeship",
                        url="https://x.org/job/1", location="Bristol", region_hint="south_west",
                        text="Level 6. Entry: 104 UCAS points." if detailed else "", needs_details=not detailed)
        r = SourceResult("pages")
        r.opportunities = [o]
        return [r]

    s1 = scan(cfg, notify=False, results=result(True))
    assert s1["buckets"] == {"match": 1} and s1["notified"] == 1
    s2 = scan(cfg, notify=False, results=result(False))   # details not re-downloaded
    assert s2["buckets"] == {"match": 1} and s2["notified"] == 0


# ------------------------------------------------------------------ FAA website crawl with a fake web
class _Resp:
    def __init__(self, text, status=200):
        self.text, self.status_code, self.ok = text, status, status < 400

    def raise_for_status(self):
        if not self.ok:
            raise RuntimeError(self.status_code)


class _FakeFetcher:
    def __init__(self):
        self.calls = []

    def get(self, url, **kw):
        self.calls.append(url)
        if "/apprenticeships?" in url:
            return _Resp(FAA_LISTING)          # every page returns the same results -> must stop
        return _Resp("<html><body><p>Qualifications</p><p>UCAS points in: any (grade 96)</p>"
                     "<p>Closes on Thursday 25 February 2027</p><p>Swindon SN1 1EP</p></body></html>")


def test_faa_website_crawl_stops_and_reads_details():
    from scanner import config as config_mod
    from scanner.sources.base import Context
    from scanner.sources.faa import fetch_website

    cfg = config_mod.load("does-not-exist.yaml")
    cfg["region"]["search_centres"] = cfg["region"]["search_centres"][:2]
    f = _FakeFetcher()
    res = fetch_website(Context(cfg, f, None), api_ok=False)
    listing_calls = [c for c in f.calls if "/apprenticeships?" in c]
    assert len(listing_calls) == 4                     # 2 pages per centre, then stops
    assert [o.key for o in res.opportunities] == ["2000068272"]   # level 3 advert dropped
    o = res.opportunities[0]
    assert o.qualifications and o.qualifications[0]["grade"] == "96"
    assert assess(o, PROFILE).bucket == "match"


# ------------------------------------------------------------------ link checking + company names
from scanner.linkcheck import check as check_link  # noqa: E402
from scanner.notify import headline  # noqa: E402
from scanner.sources.base import employer_from_text, job_posting  # noqa: E402


class _WebResp:
    def __init__(self, text="", status=200, url=""):
        self.text, self.status_code, self.url = text, status, url


class _Web:
    """Fake internet: url -> (html, status, final_url) or an exception to raise."""

    def __init__(self, pages):
        self.pages, self.calls = pages, []

    def get(self, url, **kw):
        self.calls.append(url)
        page = self.pages.get(url, ("", 404, url))
        if isinstance(page, Exception):
            raise page
        html, status, final = page
        return _WebResp(html, status, final or url)

    def render(self, url):
        return None

    def close(self):
        pass


def _advert(body, ld=None, title="Apprenticeship advert"):
    script = f"<script type='application/ld+json'>{json.dumps(ld)}</script>" if ld else ""
    filler = "<p>" + ("About the role. You will learn on the job and study for a degree. " * 8) + "</p>"
    return f"<html><head><title>{title}</title>{script}</head><body><main>{body}{filler}</main></body></html>"


FUTURE = (date.today() + timedelta(days=30)).isoformat()
PAST = (date.today() - timedelta(days=3)).isoformat()
LIVE_LD = {"@context": "https://schema.org", "@type": "JobPosting", "title": "Business Degree Apprentice",
           "validThrough": FUTURE + "T23:59:00", "hiringOrganization": {"@type": "Organization", "name": "Acme Ltd"},
           "jobLocation": {"@type": "Place", "address": {"addressLocality": "Bristol", "postalCode": "BS1 4QA"}}}


def test_link_live_reads_company_and_closing_date():
    url = "https://jobs.example/job/1"
    st = check_link(_Web({url: (_advert("<h1>Business Degree Apprentice</h1>", LIVE_LD), 200, url)}), url)
    assert st.state == "live" and st.employer == "Acme Ltd" and st.closing_date == FUTURE


@pytest.mark.parametrize("page, state", [
    ((_advert("<p>x</p>", title="You can no longer apply for this apprenticeship"), 200, None), "closed"),
    ((_advert("<h1>Sorry, this vacancy has expired</h1>"), 200, None), "closed"),
    ((_advert("<p>Applications have now closed.</p>"), 200, None), "closed"),
    ((_advert("<p>x</p>", dict(LIVE_LD, validThrough=PAST)), 200, None), "closed"),
    (("Not found", 404, None), "gone"),
    (("<html>search results</html>", 200, "https://jobs.example/jobs?q=apprentice"), "gone"),
    (("<html>home</html>", 200, "https://jobs.example/"), "gone"),
    (("Forbidden", 403, None), "unreachable"),
])
def test_link_states(page, state):
    url = "https://jobs.example/job/2"
    html, status, final = page
    assert check_link(_Web({url: (html, status, final or url)}), url).state == state


def test_link_error_page_is_not_counted_as_live():
    # A careers site returned this (with HTTP 200) instead of the advert
    url = "https://careers.example/job/7"
    page = _advert("<p>We are sorry an error has occurred, please try again later.</p>",
                   title="Lloyds Banking Group - Error")
    st = check_link(_Web({url: (page, 200, url)}), url)
    assert st.state == "unreachable" and st.available


def test_closed_advert_reports_the_date_it_closed():
    # Wording from a Find an Apprenticeship advert that closed before its advertised date
    url = "https://www.findapprenticeship.service.gov.uk/apprenticeship/VAC2000064590"
    page = _advert("<h1>You can no longer apply for this apprenticeship</h1><p>Apprentice Quantity Surveyor "
                   "Arcadis Bristol (BS2 0JJ)</p><p>This apprenticeship closed on Monday 30 November 2026.</p>",
                   title="You can no longer apply for this apprenticeship")
    st = check_link(_Web({url: (page, 200, url)}), url)
    assert st.state == "closed" and st.closing_date == "2026-11-30" and "closed 2026-11-30" in st.reason


def test_old_rounds_on_an_information_page_do_not_close_it():
    # gov.uk programme pages keep a history of earlier rounds under the current dates
    url = "https://www.gov.uk/government/publications/example-apprenticeship"
    nxt = date.today() + timedelta(days=21)
    page = _advert(f"<p>The programme is open for applications from 9 December 2026 to "
                   f"{nxt.day} {nxt.strftime('%B %Y')}.</p><h2>Updates</h2>"
                   "<p>20 February 2023: applications closed on 14 February 2023.</p>")
    st = check_link(_Web({url: (page, 200, url)}), url)
    assert st.state == "live" and st.closing_date == nxt.isoformat()


def test_pages_without_a_charset_are_read_as_utf8():
    from scanner.http import fix_encoding
    r = requests.models.Response()
    r._content = "Who we’re looking for".encode("utf-8")
    r.headers["Content-Type"] = "text/html"
    r.encoding = "ISO-8859-1"
    assert fix_encoding(r).text == "Who we’re looking for"


def test_link_unreachable_on_network_error():
    import requests
    url = "https://jobs.example/job/3"
    assert check_link(_Web({url: requests.ConnectionError("boom")}), url).state == "unreachable"


def test_other_intake_closed_wording_far_down_page_is_not_closed():
    url = "https://jobs.example/job/4"
    body = "<h1>Audit Apprentice 2027</h1>" + "<p>Great role.</p>" * 400 + \
           "<p>Applications for our 2026 intake are now closed.</p>"
    assert check_link(_Web({url: (_advert(body, LIVE_LD), 200, url)}), url).state == "live"


def test_employer_helpers_and_headline():
    assert job_posting(_advert("", LIVE_LD))["postcodes"] == ["BS1 4QA"]
    assert employer_from_text("Location\nBristol\nEmployer\nDalcour Maclaren Limited\nWage") == "Dalcour Maclaren Limited"
    o = Opportunity(source="x", key="1", title="Supply Chain Degree Apprenticeship", url="u", employer="Rolls-Royce plc")
    assert headline(o) == "Rolls-Royce plc – Supply Chain Degree Apprenticeship"
    o.title = "Rolls-Royce Supply Chain Degree Apprenticeship"
    assert headline(o) == "Rolls-Royce Supply Chain Degree Apprenticeship"
    o.employer = ""
    assert "company not stated" in headline(o)


def _scan_cfg(tmp_path):
    from scanner import config as config_mod
    cfg = config_mod.load(str(tmp_path / "missing.yaml"))
    cfg["_root"] = str(tmp_path)
    cfg["_secrets"] = {}
    cfg["notify"]["desktop"] = False
    cfg["sources"]["watchlist"]["file"] = "none.yaml"
    cfg["http"]["delay_seconds"] = 0
    return cfg


def test_scan_drops_closed_links_and_fills_company(tmp_path):
    from scanner.pipeline import scan
    from scanner.sources.base import SourceResult

    live, dead = "https://jobs.example/job/live", "https://jobs.example/job/dead"
    web = _Web({live: (_advert("<h1>Business Management Degree Apprenticeship</h1>", LIVE_LD), 200, live),
                dead: (_advert("<p>x</p>", title="You can no longer apply for this apprenticeship"), 200, dead)})

    def opp(url, title):
        return Opportunity(source="page:test", key=url, title=title, url=url, location="Bristol",
                           region_hint="south_west", text="Level 6 degree apprenticeship. Entry: 104 UCAS points.")
    r = SourceResult("pages")
    r.opportunities = [opp(live, "Business Management Degree Apprenticeship"),
                       opp(dead, "Business Analyst Degree Apprenticeship")]
    s = scan(_scan_cfg(tmp_path), notify=False, results=[r], fetcher=web)
    assert s["notified"] == 1 and s["buckets"].get("excluded") == 1
    from scanner.store import Store
    st = Store(tmp_path / "state" / "scanner.db")
    rows = {o.url: (o, a) for o, a, _ in st.all()}
    assert rows[live][0].employer == "Acme Ltd" and rows[live][1]["bucket"] == "match"
    assert rows[dead][1]["bucket"] == "excluded" and "no longer available" in rows[dead][1]["reasons"][0]
    st.close()
    # second scan: closed result is cached, live result is fresh -> no new requests
    calls = len(web.calls)
    scan(_scan_cfg(tmp_path), notify=False, results=[r], fetcher=web)
    assert len(web.calls) == calls


def test_leads_hidden_when_closed_and_reminded_once(tmp_path):
    from scanner.pipeline import scan
    soon = (date.today() + timedelta(days=2)).isoformat()
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "leads.yaml").write_text(
        f"- company: Old Co\n  role: Closed Apprenticeship\n  closes: '{PAST}'\n  url: https://jobs.example/old\n"
        f"- company: Soon Co\n  role: Closing Apprenticeship\n  closes: '{soon}'\n  url: https://jobs.example/soon\n"
        f"- company: Gone Co\n  role: Removed Apprenticeship\n  closes: '{FUTURE}'\n  url: https://jobs.example/gone\n",
        encoding="utf-8")
    web = _Web({"https://jobs.example/soon": (_advert("<h1>Closing Apprenticeship</h1>"), 200, None)})
    s1 = scan(_scan_cfg(tmp_path), notify=False, results=[], fetcher=web)
    state = {l["company"]: (l["available"], l["link_state"]) for l in s1["leads"]}
    assert state == {"Old Co": (False, "closed"), "Soon Co": (True, "live"), "Gone Co": (False, "gone")}
    assert [a["kind"] for a in s1["alerts"]] == ["closing"]
    assert "Soon Co" in s1["alerts"][0]["name"]
    s2 = scan(_scan_cfg(tmp_path), notify=False, results=[], fetcher=web)
    assert s2["alerts"] == []                                    # reminder sent once only
    html = (tmp_path / "output" / "report.html").read_text(encoding="utf-8")
    assert "Soon Co" in html and "No longer available (2)" in html


def test_dead_site_is_only_tried_once_per_scan():
    import requests
    from scanner.linkcheck import LinkChecker
    web = _Web({"https://down.example/a": requests.ConnectionError("x"),
                "https://down.example/b": requests.ConnectionError("x")})
    lc = LinkChecker(web, None)
    assert lc.status("https://down.example/a").state == "unreachable"
    assert lc.status("https://down.example/b").state == "unreachable"
    assert len(web.calls) == 1


@pytest.mark.parametrize("text, quals, expected", [
    # Forestry Commission's real advert: GCSEs only, so any A level grades will do
    ("Requirements Essential qualifications GCSE in: English and Maths (grade C) Share if you have other", (), True),
    ("Essential qualifications GCSE in: English (grade 4-9) UCAS points in: any (grade 96) Share", (), False),
    ("Essential qualifications GCSE in: Maths (grade 4) Desirable qualifications A Level in: Geography (grade B)",
     (), True),
    ("No A level grades asked for - GCSE English and Maths only", (), True),
    ("We are looking for enthusiastic people who love the outdoors.", (), False),   # just not mentioned
    ("", [{"qualificationType": "GCSE", "subject": "Maths", "grade": "4", "weighting": "Essential"}], True),
    ("", [{"qualificationType": "GCSE", "subject": "Maths", "grade": "4", "weighting": "Essential"},
          {"qualificationType": "A Level", "subject": "Any", "grade": "C", "weighting": "Essential"}], False),
])
def test_gcse_only_adverts(text, quals, expected):
    assert analyse(text, quals).no_alevels_needed is expected


def test_gcse_only_advert_is_a_match():
    opp = Opportunity(source="faa_web", key="x", title="Development Woodland Officer - Degree Apprenticeship",
                      url="https://example.org/x", employer="Forestry Commission", location="Exeter (EX2 7LL)",
                      postcodes=["EX2 7LL"], level=6,
                      text="Professional forester (level 6). Woodland management and land use. "
                           "Essential qualifications GCSE in: English and Maths (grade C) Share if you have other")
    a = assess(opp, PROFILE)
    assert a.bucket == "match", a.reasons
    assert "No A level grades asked for (GCSEs only)" in a.highlights


@pytest.mark.parametrize("title, location, body, expected", [
    # Forestry Commission posts one advert per region, all "Recruiting nationally"
    ("Development Woodland Officer - Degree Apprenticeship - North West West Midlands", "",
     "Recruiting nationally. GCSE English and Maths.", "no"),
    ("Development Woodland Officer - Degree Apprenticeship - South East and London", "",
     "Recruiting nationally.", "no"),
    ("Development Woodland Officer - Degree Apprenticeship - South West", "",
     "Recruiting nationally. The post will be located within the South West Forest Services Area - "
     "working out of the Bullers Hill (Exeter) or Bristol offices.", "yes"),
    # national roles with no South West base named
    ("2027 Quantity Surveying Apprenticeship", "",
     "Recruiting nationally. This role may require you to work at project sites across the UK.", "national"),
    ("Sales Degree Apprentice", "", "This is a mobile role, and you could be placed in any area of the UK.",
     "national"),
    ("Degree Apprentice - London or Bristol", "", "", "yes"),
])
def test_region_from_title_and_national_wording(title, location, body, expected):
    verdict, _ = classify(location_text=location, body_text=body, title=title)
    assert verdict == expected


@pytest.mark.parametrize("subject, missing", [
    ("3 A-Levels", False), ("Another subject", False), ("Any", False), ("Two A levels", False),
    ("Another STEM subject", True), ("Maths", True),
])
def test_generic_a_level_subject_names(subject, missing):
    from scanner.requirements import parse_structured
    info = parse_structured([{"qualificationType": "A Level", "subject": subject, "grade": "C",
                              "weighting": "Essential"}], ["Economics", "Business", "Geography"])
    assert bool(info.required_missing_subjects) is missing


# ------------------------------------------------------------------ Level 5 (higher apprenticeships)
from scanner.relevance import detect_level  # noqa: E402

PROFILE5 = dict(PROFILE, levels=[5, 6, 7])


@pytest.mark.parametrize("level, title, course, text, min_level, expected", [
    (5, "Operations Manager Apprentice", "", "", 5, (5, "confirmed")),
    (5, "Operations Manager Apprentice", "", "", 6, (5, "lower")),
    (None, "Higher Apprentice", "Operations or departmental manager (level 5)", "", 5, (5, "confirmed")),
    (None, "Business Apprentice - Foundation Degree", "", "", 5, (5, "confirmed")),
    (None, "Business Apprentice - Foundation Degree", "", "", 6, (None, "lower")),
    (None, "Accounts Apprentice", "Professional accounting or taxation technician (level 4)", "", 5, (4, "lower")),
    (None, "Higher Apprenticeship in Business", "", "", 5, (None, "unknown")),   # could be 4-7
    (None, "Advanced Apprenticeship", "", "", 5, (None, "lower")),
    (None, "Trainee", "", "Starts at Level 4, then the Level 5 diploma.", 5, (5, "degree_hint")),
])
def test_detect_level_with_level_5(level, title, course, text, min_level, expected):
    assert detect_level(level, title, course, text, min_level=min_level) == expected


def _sw_opp(title, course, level, text):
    return Opportunity(source="faa_web", key=title, title=title, url="https://example.org/" + title,
                       employer="Acme Ltd", location="Bristol (BS1 4QA)", postcodes=["BS1 4QA"],
                       level=level, course=course, text=text)


def test_level_5_is_a_match_when_wanted_and_filtered_when_not():
    opp = _sw_opp("Operations Manager Apprentice", "Operations or departmental manager (level 5)", 5,
                  "Business operations team. Entry requirements: 96 UCAS points.")
    assert assess(opp, PROFILE5).bucket == "match"
    a = assess(opp, PROFILE)            # Levels 6 and 7 only
    assert a.bucket == "excluded" and any("level 5" in r for r in a.reasons)


def test_level_4_still_filtered_with_level_5_on():
    opp = _sw_opp("Accounts Apprentice", "Professional accounting or taxation technician (level 4)", 4,
                  "Finance team. 96 UCAS points.")
    a = assess(opp, PROFILE5)
    assert a.bucket == "excluded" and any("level 4" in r for r in a.reasons)


def test_category_info_and_wrapped_links_are_not_adverts():
    # Links seen on real listing and employer pages during a full scan (Dec 2026)
    html = """<main>
      <a href="/apprenticeships/social-care">Social care 28</a>
      <a href="/apprenticeships-in/bath">Bath 138 live roles</a>
      <a href="https://higherin.com/search-jobs/apprenticeships/business">Business Apprenticeships</a>
      <a href="/apprentice/parents-carers-and-teachers">Parents or teachers? Discover more</a>
      <a href="/apprentice/applying-to-kpmg">Applying to KPMG apprenticeship</a>
      <a href="https://www.kent.ac.uk/courses/undergraduate/3740/professional-economist">University of Kent apprenticeship</a>
      <a href="https://skillsengland.education.gov.uk/apprenticeships/st0778-v1-1">Environmental practitioner (Degree) apprenticeship standard</a>
      <a href="/forms/fos?pageUrl=x">Tell us about your apprenticeship experience</a>
      <a href="https://eur03.safelinks.protection.outlook.com/?url=https%3A%2F%2Fwww.civilservicejobs.service.gov.uk%2Fcsr%2F123&amp;data=x">Environmental Practitioner Degree Apprenticeship</a>
      <a href="/job/6618557/trainee-chartered-accountant/">Trainee Chartered Accountant apprenticeship</a>
      <a href="https://www.totaljobs.com/job/degree-apprentice-quantity-surveyor/m-group-job108335096">Degree Apprentice Quantity Surveyor</a>
      <a href="/vacancy/123">Business Apprentice Level 5</a>
    </main>"""
    links = {title: url for url, title, _ in extract_links(html, "https://jobs.example/list", ["apprentic"])}
    assert set(links) == {"Environmental Practitioner Degree Apprenticeship", "Trainee Chartered Accountant apprenticeship",
                          "Degree Apprentice Quantity Surveyor", "Business Apprentice Level 5"}
    assert links["Environmental Practitioner Degree Apprenticeship"] == "https://www.civilservicejobs.service.gov.uk/csr/123"


@pytest.mark.parametrize("title, label", [
    ("The Government Economic Service Degree Level Apprenticeship", "economics"),   # was missed: "Economic"
    ("Deutsche Bank Apprenticeship Program", "finance / banking"),
    ("Improvement Specialist Apprenticeship", "business improvement"),              # Level 5 standard
])
def test_fit_keywords_found_in_full_scan(title, label):
    from scanner.relevance import fit_score
    fit, _, labels = fit_score(title, "", "", "")
    assert label in labels and fit in ("good", "strong")


def test_food_bank_is_not_banking():
    from scanner.relevance import fit_score
    assert "finance / banking" not in fit_score("Food bank coordinator apprentice", "", "", "")[2]


def test_data_engineer_is_not_penalised_as_engineering():
    from scanner.relevance import fit_score
    fit, _, labels = fit_score("Degree Apprentice - Data Analytics Engineer", "Data engineer (level 5)")
    assert fit != "poor" and "engineering" not in labels
    fit, _, labels = fit_score("Civil Engineering Degree Apprentice")
    assert "engineering" in labels


def test_closing_date_on_the_next_line_and_repeated_phrase():
    from scanner.sources.base import find_closing_dates
    assert find_closing_dates("Closing date\n\nThe closing date to apply for this opportunity is\n1st December 2026\n.") \
        == ["2026-12-01"]
    assert find_closing_dates("Closing date: 6 January 2027\n\nOld round 2023") == ["2027-01-06"]


def test_stated_qualification_level_anywhere_on_a_long_page():
    from scanner.relevance import detect_level
    menu = "Degree apprenticeships Graduates Internships " * 300          # a long menu first
    assert detect_level(None, "Risk Apprenticeship", "", menu + "Qualifications Level 3 Compliance & Risk "
                        "apprenticeship with Kaplan.", min_level=5) == (3, "lower")
    assert detect_level(None, "Audit Practitioner Apprenticeship", "", menu + "You'll work towards the Level 4 "
                        "Internal Audit Practitioner qualification.", min_level=5)[1] == "lower"


def test_titles_naming_towns_outside_the_south_west():
    from scanner.region import classify
    assert classify(title="Deutsche Bank Apprenticeship - Birmingham - 2027")[0] == "no"
    assert classify(title="Business Services Apprenticeship - Ashbourne 2027")[0] == "no"
    assert classify(title="Degree Apprentice - Bristol or Birmingham")[0] == "yes"
    assert classify(location_text="Exeter", title="Kent House admin apprentice")[0] == "yes"


def test_not_open_yet_pages_count_as_closed():
    from scanner.linkcheck import closed_reason
    assert closed_reason("Consulting apprenticeship\nSign up to hear first when we open\n", head_only=True)


def test_national_leads_go_to_check(tmp_path):
    from scanner.cli import leads_as_opportunities
    from scanner.evaluate import assess
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "leads.yaml").write_text(
        "- company: Acme\n  role: GIS Degree Apprentice (Level 6)\n  location: National role\n  region: national\n"
        "  closes: 2099-01-01\n  status: open\n  level: 6\n  entry: \"96 UCAS points\"\n  fit: Geography\n"
        "  url: https://example.com/a\n  note: \"Ask where you'd be based.\"\n", encoding="utf-8")
    (opp,) = leads_as_opportunities(tmp_path)
    assert opp.national and assess(opp, PROFILE5).bucket == "check"


# ------------------------------------------------------------------ phone app + notifications
import base64 as _b64  # noqa: E402
import hashlib as _hl  # noqa: E402


def _push_code(endpoint="https://web.push.apple.com/QAbc123", contact="https://me.github.io/scanner/"):
    d = {"s": {"endpoint": endpoint, "keys": {"p256dh": "BPk3", "auth": "a1b2"}}, "k": "privkey", "p": "BPub",
         "c": contact}
    return "SWAPP1." + _b64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")


def test_push_codes_are_read_from_the_secret():
    from scanner.notify import parse_push_codes
    raw = f"{_push_code()}\n\n  {_push_code('https://fcm.googleapis.com/x', 'mailto:me@example.com')}\nSWAPP1.@@@ nonsense"
    codes = parse_push_codes(raw)
    assert [c["sub"]["endpoint"] for c in codes] == ["https://web.push.apple.com/QAbc123", "https://fcm.googleapis.com/x"]
    assert codes[0]["contact"] == "https://me.github.io" and codes[0]["key"] == "privkey"
    assert codes[1]["contact"] == "https://github.com"          # only an https contact is sent to Apple
    assert parse_push_codes("SWAPP1." + _b64.urlsafe_b64encode(b'{"s":{"endpoint":"http://x"}}').decode()) == []
    assert parse_push_codes("") == []


class _PushResp:
    def __init__(self, code):
        self.status_code, self.text = code, ""


def _fake_webpush(monkeypatch, fail_with=None):
    pw = pytest.importorskip("pywebpush")
    sent = []

    def fake(sub, data, vapid_private_key, vapid_claims, ttl, timeout, headers):
        if fail_with:
            raise pw.WebPushException("Push failed", response=_PushResp(fail_with))
        sent.append({"to": sub["endpoint"], "data": json.loads(data), "key": vapid_private_key,
                     "claims": dict(vapid_claims), "ttl": ttl, "headers": headers})
    monkeypatch.setattr(pw, "webpush", fake)
    return sent


def _match_opp(i=0):
    o = Opportunity(source="faa", key=f"k{i}", title=f"Business Analyst Degree Apprenticeship {i}",
                    url=f"https://www.findapprenticeship.service.gov.uk/apprenticeship/VAC{i}", employer="Acme Ltd",
                    location="Bristol, BS1 4DJ", closing_date="2099-03-01", region_hint="south_west",
                    text="Level 6 degree apprenticeship. Entry: 104 UCAS points in any subject.")
    return o, assess(o, PROFILE)


def test_phone_notifications_are_sent_for_each_new_advert(monkeypatch):
    from scanner.notify import Notifier, opp_item
    from scanner.webapp import ad_id
    sent = _fake_webpush(monkeypatch)
    cfg = {"notify": {"desktop": False, "max_individual_push": 2}, "_secrets": {"PUSH_SETUP": _push_code()}}
    items = [opp_item(*_match_opp(i)) for i in range(3)]
    n = Notifier(cfg)
    assert n.send(items, "3 new") == ["phone app"]
    assert len(sent) == 3                                       # 2 adverts + "+1 more"
    first = sent[0]["data"]
    assert first["title"] == "New match · Acme Ltd"
    assert first["body"] == "Business Analyst Degree Apprenticeship 0\nBristol · closes 1 Mar · 104 UCAS"
    assert first["id"] == ad_id(items[0].url) and first["url"] == items[0].url and first["n"] == 3
    assert sent[2]["data"]["title"] == "+1 more" and sent[2]["data"]["id"] == ""
    assert sent[0]["claims"] == {"sub": "https://me.github.io"} and sent[0]["key"] == "privkey"
    assert sent[0]["headers"] == {"Urgency": "high"} and sent[0]["ttl"] == 2 * 86400
    assert n.push_status["sent"] == 3 and n.push_status["last_ok"] and not n.push_status["error"]


def test_phone_that_turned_notifications_off_is_reported(monkeypatch):
    from scanner.notify import Notifier, opp_item
    _fake_webpush(monkeypatch, fail_with=410)
    n = Notifier({"notify": {"desktop": False}, "_secrets": {"PUSH_SETUP": _push_code()}})
    assert n.send([opp_item(*_match_opp())], "1 new") == []
    assert "no longer accepts notifications" in n.push_status["error"] and n.push_status["sent"] == 0
    n = Notifier({"notify": {"desktop": False}, "_secrets": {"PUSH_SETUP": "pasted the wrong thing"}})
    assert n.send([opp_item(*_match_opp())], "1 new") == []
    assert "doesn't contain a code" in n.push_status["error"]


def test_push_status_keeps_the_last_success_and_fingerprints(tmp_path):
    from scanner.pipeline import save_push_status
    cfg = {"_secrets": {"PUSH_SETUP": _push_code()}}
    save_push_status(tmp_path, cfg, {"last_attempt": "2026-12-16T09:00:00+00:00", "last_ok": "2026-12-16T09:00:00+00:00",
                                     "error": "", "sent": 2})
    st = save_push_status(tmp_path, cfg, {"last_attempt": "2026-12-16T10:00:00+00:00", "error": "HTTP 500", "sent": 0})
    assert st["last_ok"] == "2026-12-16T09:00:00+00:00" and st["error"] == "HTTP 500"
    assert st["devices"] == 1 and st["configured"] is True
    assert st["fingerprints"] == [_hl.sha1(b"https://web.push.apple.com/QAbc123").hexdigest()[:10]]
    assert "privkey" not in (tmp_path / "push_status.json").read_text()     # the secret never leaves GitHub
    assert save_push_status(tmp_path, {"_secrets": {}}, {})["configured"] is False


def test_scan_builds_the_phone_app(tmp_path):
    from scanner.pipeline import scan
    from scanner.sources.base import SourceResult
    from scanner.webapp import ad_id
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "leads.yaml").write_text(
        "- company: Old Co\n  role: Finance Degree Apprentice\n  location: Exeter\n  closes: 2020-01-01\n"
        "  status: open\n  level: 6\n  entry: \"96 UCAS points\"\n  fit: Economics\n  url: https://example.com/old\n"
        "  note: \"\"\n", encoding="utf-8")
    o, _ = _match_opp(7)
    r = SourceResult("faa_api")
    r.opportunities = [o]
    s = scan(_scan_cfg(tmp_path), notify=False, results=[r],
             fetcher=_Web({o.url: (_advert("<h1>Business Analyst Degree Apprenticeship</h1>", LIVE_LD), 200, o.url)}))
    app = Path(s["app"]).parent
    for f in ("index.html", "app.js", "app.css", "sw.js", "manifest.webmanifest", "icons/apple-touch-icon.png",
              "report.html", ".nojekyll"):
        assert (app / f).exists(), f
    assert "__VERSION__" not in (app / "sw.js").read_text() and not list(app.rglob("*.svg.src"))
    data = json.loads((app / "data.json").read_text())
    (it,) = data["items"]
    assert it["id"] == ad_id(o.url) and it["bucket"] == "match" and it["company"] == "Acme Ltd"
    assert it["entry"] == "104 UCAS" and data["counts"]["match"] == 1
    assert data["gone"][0]["company"] == "Old Co" and data["profile"]["max_ucas"] == 112


def test_auto_mode_runs_a_full_scan_every_six_hours(tmp_path):
    from scanner.pipeline import full_scan_due, scan
    from scanner.sources.base import SourceResult
    from scanner.store import Store
    cfg = _scan_cfg(tmp_path)
    assert full_scan_due(cfg)                                    # nothing yet
    full = [SourceResult("faa_api", message="10 adverts"), SourceResult("pages", message="30 pages read")]
    scan(cfg, notify=False, results=full)
    assert not full_scan_due(cfg)
    s = scan(cfg, only=["faa_api"], notify=False, results=[SourceResult("faa_api", message="11 adverts")])
    assert s["quick"] and not full_scan_due(cfg)
    by_name = {x["name"]: x for x in s["sources"]}
    assert by_name["faa_api"]["message"] == "11 adverts" and "earlier" not in by_name["faa_api"]
    assert by_name["pages"]["message"] == "30 pages read" and by_name["pages"]["earlier"].endswith("+00:00")
    data = json.loads((Path(s["app"]).parent / "data.json").read_text())
    assert data["quick"] is True
    st = Store(tmp_path / "state" / "scanner.db")              # make the full scan 7 hours old
    st.db.execute("UPDATE runs SET started='2000-01-01T00:00:00' WHERE summary NOT LIKE '%\"quick\": true%'")
    st.commit(); st.close()
    assert full_scan_due(cfg)
    assert "leads" not in Store(tmp_path / "state" / "scanner.db").last_runs(1)[0]


def test_nhs_adverts_with_several_locations():
    from scanner.sources.jobboards import _xml_items
    xml = ("<nhsJobs><vacancyDetails><id>5793450</id><title>Senior Intelligence Analyst Apprentice</title>"
           "<employer>NHS Dorset</employer><url>https://www.jobs.nhs.uk/candidate/jobadvert/D9467-445-26</url>"
           "<locations><location>Dorchester, DT1 1XJ</location><location>Chippenham, SN15 1GG</location>"
           "<location>Yeovil, BA22 8HR</location></locations></vacancyDetails></nhsJobs>")
    (item,) = _xml_items(xml)
    assert item["locations"] == "Dorchester, DT1 1XJ; Chippenham, SN15 1GG; Yeovil, BA22 8HR"


def test_adverts_ruled_out_by_hand_are_never_sent(tmp_path):
    from scanner.pipeline import scan
    from scanner.sources.base import SourceResult
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "ruled_out.yaml").write_text(
        "- match: jobadvert/D9467-445-26\n  why: needs a Level 4 qualification\n- match: abc\n  why: too short to use\n",
        encoding="utf-8")
    o = Opportunity(source="nhs_jobs", key="1", title="Senior Intelligence Analyst Apprentice", employer="NHS Dorset",
                    url="https://www.jobs.nhs.uk/candidate/jobadvert/D9467-445-26", location="Dorchester, DT1 1XJ",
                    closing_date="2099-01-03", text="Level 7 apprenticeship in data analytics.")
    o2, _ = _match_opp(3)
    r = SourceResult("nhs_jobs")
    r.opportunities = [o, o2]
    s = scan(_scan_cfg(tmp_path), notify=False, results=[r])
    assert s["notified"] == 1 and s["buckets"]["excluded"] == 1
    from scanner.store import Store
    st = Store(tmp_path / "state" / "scanner.db")
    (a,) = [a for opp, a, _ in st.all() if "D9467" in opp.url]
    assert a["bucket"] == "excluded" and a["reasons"][0] == "Checked by hand: needs a Level 4 qualification"
    st.close()


def test_job_board_search_pages_are_not_adverts():
    from scanner.linkcheck import check
    from scanner.pipeline import _matches
    from scanner.sources.pages import extract_links
    url = "https://www.totaljobs.com/jobs/apprentice-electrician/in-bristol"
    page = ("<html><head><title>Apprentice Electrician Jobs in Bristol - Updated Daily | Apprentice Electrician Job"
            " Vacancies Bristol</title></head><body>" + "<p>Level 6 apprenticeship, 96 UCAS points.</p>" * 20 + "</body></html>")
    st = check(_Web({url: (page, 200, url)}), url)
    assert st.state == "gone" and "search results" in st.reason
    links = extract_links("<a href='/jobs/apprentice-electrician/in-bristol'>Apprentice Electrician jobs</a>"
                          "<a href='/job/degree-apprentice/acme-job108335096'>Degree Apprentice Quantity Surveyor</a>",
                          "https://www.totaljobs.com/jobs/degree-apprenticeship/in-south-west", ["apprentic"])
    assert [l[0] for l in links] == ["https://www.totaljobs.com/job/degree-apprentice/acme-job108335096"]
    m = "civil-service-careers.gov.uk/apprenticeships$"
    assert _matches(m, "https://www.civil-service-careers.gov.uk/apprenticeships/")
    assert not _matches(m, "https://www.civil-service-careers.gov.uk/apprenticeships/economist-apprenticeship")


@pytest.mark.parametrize("raw,tidy", [
    ("LAING O'ROURKE SERVICES LIMITED", "Laing O'Rourke Services Limited"),
    ("WM MORRISON SUPERMARKETS P L C", "WM Morrison Supermarkets PLC"),
    ("CAVENDISH NUCLEAR LIMITED", "Cavendish Nuclear Limited"),
    ("NHS DORSET", "NHS Dorset"),
    ("KPMG LLP", "KPMG LLP"),
    ("BDO", "BDO"),
    ("Pearson May", "Pearson May"),
    ("AtkinsRéalis", "AtkinsRéalis"),
])
def test_company_names_in_capitals_are_tidied(raw, tidy):
    from scanner.sources.base import tidy_company
    assert tidy_company(raw) == tidy


def test_push_contact_is_accepted_by_the_vapid_library():
    """The real library (as GitHub installs it) must accept the contact and sign with the phone's key."""
    pytest.importorskip("pywebpush")
    from cryptography.hazmat.primitives.asymmetric import ec
    from py_vapid import Vapid
    from scanner.notify import parse_push_codes
    d = ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value.to_bytes(32, "big")
    key = _b64.urlsafe_b64encode(d).decode().rstrip("=")
    code = json.dumps({"s": {"endpoint": "https://web.push.apple.com/QAbc", "keys": {"p256dh": "x", "auth": "y"}},
                       "k": key, "c": "https://wtgts.github.io/apprenteships/"})
    (c,) = parse_push_codes("SWAPP1." + _b64.urlsafe_b64encode(code.encode()).decode().rstrip("="))
    assert c["contact"] == "https://wtgts.github.io"
    headers = Vapid.from_string(private_key=c["key"]).sign({"sub": c["contact"], "aud": "https://web.push.apple.com"})
    assert headers["Authorization"].startswith("vapid t=")
