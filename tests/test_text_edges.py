"""Text edges found on 2026-12-27: Korean particles, "<" as text, unclosed tags, script text, ld+json type."""
import unittest

from news_feed.article import Paywalled, decode_html, extract_text, notice_text
from news_feed.classifier import rule_tag
from news_feed.sources import clean_text, parse_feed


class RuleTag(unittest.TestCase):
    def test_korean_particle_after_word(self):
        for t in ("CPI가 예상보다 높았다", "FOMC를 앞두고 관망", "SEC가 새 지침 발표", "美SEC, 새 상품 허용"):
            self.assertEqual(rule_tag(t), "WATCH", t)
        self.assertEqual(rule_tag("거래소가 hack으로 피해"), "CRITICAL")

    def test_same_as_before(self):
        self.assertEqual(rule_tag("SEC sues exchange"), "WATCH")
        self.assertEqual(rule_tag("US CPI rises"), "WATCH")
        for t in ("second try", "warm winter", "software update", "sec_id column", "sec2 port", "신나는 에네르기파WAR"):
            self.assertEqual(rule_tag(t), "NONE", t)


class CleanText(unittest.TestCase):
    def test_less_than_sign_is_text(self):
        self.assertEqual(clean_text("BTC < $50K, ETH > $3K"), "BTC < $50K, ETH > $3K")
        self.assertEqual(clean_text("물가 <2% 전망, 성장 >1%"), "물가 <2% 전망, 성장 >1%")

    def test_tags_still_removed(self):
        self.assertEqual(clean_text("<b>Bold</b> &amp; x"), "Bold & x")
        self.assertEqual(clean_text('a<br/>b<img src="x">c'), "a b c")
        self.assertEqual(clean_text("<!-- c -->d<?x y?>e<![CDATA[f]]>g"), "d e g")

    def test_declaration_and_broken_quote_removed(self):
        self.assertEqual(clean_text("<!DOCTYPE html>x"), "x")
        self.assertEqual(clean_text('<a title="x>y'), "y")


A = "첫째 문단은 시장이 어떻게 움직였는지 차분하게 설명하는 충분히 긴 문장으로 되어 있다."
B = "둘째 문단은 그 까닭을 여러 자료와 함께 풀어 쓰는 충분히 긴 문장으로 되어 있다고 한다."
MENU = "메뉴 안내 문장은 본문이 아니므로 결과에 섞이지 않아야 하는 충분히 긴 문장이라고 한다."


class Tags(unittest.TestCase):
    def body(self, html):
        return extract_text(html, host="example.com")

    def test_closed_page_unchanged(self):
        self.assertEqual(self.body(f"<nav><p>{MENU}</p></nav><article><p>{A}</p><p>{B}</p></article>"), f"{A}\n{B}")

    def test_unclosed_skipped_p(self):
        self.assertEqual(self.body(f"<article><p class='byline'>기자<p>{A}</p><p>{B}</p></article>"), f"{A}\n{B}")

    def test_unclosed_skipped_li(self):
        self.assertEqual(self.body(f"<article><ul><li class='share'>공유</ul><p>{A}</p><p>{B}</p></article>"), f"{A}\n{B}")

    def test_stray_end_tag_does_not_leave_nav(self):
        self.assertEqual(self.body(f"<nav></p><p>{MENU}</p></nav><article><p>{A}</p><p>{B}</p></article>"), f"{A}\n{B}")


class Notice(unittest.TestCase):
    def test_script_and_style_are_not_text(self):
        html = "<style>.a{color:red}</style><p>점검 안내입니다</p><SCRIPT type='x'>var x=1;\nrun();</SCRIPT ><p>10시부터</p>"
        self.assertEqual(notice_text(html), "점검 안내입니다\n10시부터")

    def test_same_as_before(self):
        self.assertEqual(notice_text("<ul><li>첫째 줄</li><li>둘째<br>셋째 &amp; 넷째</li></ul>"), "첫째 줄\n둘째\n셋째 & 넷째")
        self.assertEqual(notice_text(None), "")


L = "가나다라 마바사 아자차카 타파하 문장이 계속 이어진다고 한다. " * 12


def page(kind, extra=""):
    return f'<script type="{kind}">{{"@type":"NewsArticle",{extra}"articleBody":"{L}"}}</script>'


class JsonLd(unittest.TestCase):
    def test_type_with_parameter_or_space(self):
        want = extract_text(page("application/ld+json"))
        self.assertGreater(len(want), 300)
        for kind in ("application/ld+json; charset=utf-8", " Application/LD+JSON "):
            self.assertEqual(extract_text(page(kind)), want, kind)

    def test_paywall_flag_still_seen(self):
        with self.assertRaises(Paywalled):
            extract_text(page("application/ld+json;charset=utf-8", '"isAccessibleForFree":false,'))

    def test_other_scripts_ignored(self):
        self.assertEqual(extract_text(page("application/json")), "")


class Charset(unittest.TestCase):
    def test_meta_charset_any_case(self):
        for word in ("charset", "CHARSET"):
            page = f'<meta http-equiv="Content-Type" content="text/html; {word}=EUC-KR"><p>한국은행이 기준금리를 동결했다.</p>'
            self.assertEqual(decode_html(page.encode("euc-kr"), None, "text/html"), page)


class AtomLinkTests(unittest.TestCase):
    def check_article_link(self, rel):
        xml = f"""
        <feed xmlns="http://www.w3.org/2005/Atom">
          <title>경제 뉴스</title>
          <id>https://news.example.com/</id>
          <updated>2026-12-10T09:00:00Z</updated>
          <author><name>경제부</name></author>
          <entry>
            <title>한국은행, 기준금리 동결</title>
            <id>https://news.example.com/articles/42</id>
            <updated>2026-12-10T09:00:00Z</updated>
            <link rel="self" type="application/atom+xml" href="https://news.example.com/entries/42.xml"/>
            <link {rel} type="text/html" href="https://news.example.com/articles/42"/>
          </entry>
        </feed>
        """
        items = parse_feed(xml, "경제 뉴스", 0.9)
        self.assertEqual([item.url for item in items], ["https://news.example.com/articles/42"])

    def test_implicit_alternate(self):
        self.check_article_link("")

    def test_explicit_alternate(self):
        self.check_article_link('rel="alternate"')


class AtomTitleTests(unittest.TestCase):
    def check_title(self, title_xml):
        xml = f"""<feed xmlns="http://www.w3.org/2005/Atom">
          <title>경제 뉴스</title>
          <id>https://news.example.com/</id>
          <updated>2026-12-10T01:00:00Z</updated>
          <author><name>경제부</name></author>
          <entry>
            {title_xml}
            <id>https://news.example.com/42</id>
            <link href="https://news.example.com/42"/>
            <updated>2026-12-10T01:00:00Z</updated>
          </entry>
        </feed>"""
        items = parse_feed(xml, "경제 뉴스", 0.9)
        self.assertEqual([item.title for item in items], ["한국은행 기준금리 동결"])

    def test_xhtml_title(self):
        self.check_title(
            '<title type="xhtml"><div xmlns="http://www.w3.org/1999/xhtml">'
            '한국은행 <strong>기준금리</strong> 동결</div></title>'
        )

    def test_plain_title(self):
        self.check_title('<title type="text">한국은행 기준금리 동결</title>')
