import unittest
from types import SimpleNamespace
from ui_routes import ROUTES, SIDEBAR_ORDER, current_route, matching_routes, navigate


class Tabs:
    def __init__(self, pages):
        self.pages = pages
        self.current = pages[0]

    def indexOf(self, widget):
        return self.pages.index(widget) if widget in self.pages else -1

    def currentWidget(self):
        return self.current

    def setCurrentWidget(self, widget):
        self.current = widget


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.owner = SimpleNamespace()
        for _, attribute, _ in ROUTES:
            setattr(self.owner, attribute, object())
        self.owner.tabs = Tabs([getattr(self.owner, attr) for _, attr, _ in reversed(ROUTES)])

    def test_registry_and_sidebar_cover_same_unique_pages(self):
        self.assertEqual(set(SIDEBAR_ORDER), {key for key, _, _ in ROUTES})
        self.assertEqual(len(SIDEBAR_ORDER), len(ROUTES))
        self.assertEqual(len(set(SIDEBAR_ORDER)), len(SIDEBAR_ORDER))

    def test_route_does_not_depend_on_tab_order(self):
        for key, attribute, _ in ROUTES:
            self.assertTrue(navigate(self.owner, key))
            self.assertIs(self.owner.tabs.currentWidget(), getattr(self.owner, attribute))
            self.assertEqual(current_route(self.owner), key)

    def test_unknown_route_keeps_selection(self):
        before = self.owner.tabs.currentWidget()
        self.assertFalse(navigate(self.owner, 'unknown'))
        self.assertIs(self.owner.tabs.currentWidget(), before)

    def test_missing_page_keeps_selection(self):
        self.owner.tabs.pages.remove(self.owner.tab_models)
        self.assertFalse(navigate(self.owner, 'models'))

    def test_search_casefold_and_order(self):
        self.assertEqual(matching_routes('  ТЕСТ ', lambda x: x), ['tests'])
        self.assertEqual(matching_routes('LAB', lambda x: x), ['lab'])
        self.assertEqual(matching_routes('', lambda x: x), list(SIDEBAR_ORDER))

    def test_search_localized(self):
        self.assertEqual(matching_routes('agents', lambda x: 'Services and agents' if x == 'Сервисы и агенты' else x), ['services'])


if __name__ == '__main__':
    unittest.main()
