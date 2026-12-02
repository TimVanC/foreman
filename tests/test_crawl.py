from foreman.stages.crawl import classify, parse_sitemap, select_pages
from foreman.util.html import links, looks_js_rendered

HOME = "https://ridgewayhvac.test/"
DOMAIN = "ridgewayhvac.test"


def test_parse_sitemap(fixture_html):
    pages, children = parse_sitemap(fixture_html("sitemap.xml"))
    assert "https://ridgewayhvac.test/leadership/" in pages
    assert children == []


def test_parse_sitemap_index():
    xml = (
        "<sitemapindex><sitemap><loc>https://x.test/page-sitemap.xml</loc></sitemap>"
        "<sitemap><loc>https://x.test/post-sitemap.xml</loc></sitemap></sitemapindex>"
    )
    assert parse_sitemap(xml) == ([], ["https://x.test/page-sitemap.xml",
                                       "https://x.test/post-sitemap.xml"])


def test_classify():
    assert classify("https://x.test/") == "home"
    assert classify("https://x.test/about-us/") == "about"
    assert classify("https://x.test/our-team") == "team"
    assert classify("https://x.test/p?id=3", "Meet the Owner") == "team"
    assert classify("https://x.test/contact") == "contact"
    assert classify("https://x.test/services/ac-repair/") is None


def test_select_pages_from_home_links_and_sitemap(fixture_html):
    home_links = [(lk.url, lk.text) for lk in links(fixture_html("ridgeway_home.html"), HOME)]
    sitemap, _ = parse_sitemap(fixture_html("sitemap.xml"))
    picked = select_pages(HOME, home_links, sitemap, DOMAIN, max_pages=10)
    urls = [u for u, _ in picked]
    assert picked[0] == ("https://ridgewayhvac.test", "home")
    assert dict(picked) == {
        "https://ridgewayhvac.test": "home",
        "https://ridgewayhvac.test/about-us": "about",
        "https://ridgewayhvac.test/our-story": "about",
        "https://ridgewayhvac.test/our-team": "team",
        "https://ridgewayhvac.test/leadership": "team",
        "https://ridgewayhvac.test/contact": "contact",
    }
    # services, deep blog posts, PDFs and other sites are skipped
    assert not any("blog" in u or "facebook" in u or ".pdf" in u for u in urls)


def test_select_pages_respects_max():
    home_links = [(f"https://x.test/team-{i}", "") for i in range(20)]
    assert len(select_pages("https://x.test/", home_links, [], "x.test", max_pages=10)) == 10


def test_js_shell_detected(fixture_html):
    assert looks_js_rendered(fixture_html("js_shell.html"))
    assert not looks_js_rendered(fixture_html("ridgeway_home.html"))
