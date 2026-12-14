"""Stable page identifiers for the opt-in Qt navigation shell."""

# Registry order retains the classic tab order. Sidebar order is independent.
ROUTES = (
    ('models', 'tab_models', 'Модели'),
    ('services', 'tab_services', 'Сервисы'),
    ('tests', 'tab_tests', 'Тесты'),
    ('results', 'tab_results', 'Отчёты'),
    ('settings', 'tab_settings', 'Настройки'),
    ('lab', 'tab_lab', 'Паспорта моделей'),
    ('media', 'tab_image_tools', 'Медиа и инструменты'),
    ('overview', 'tab_overview', 'Обзор'),
    ('agents', 'tab_agents', 'Агенты'),
)
SIDEBAR_ORDER = ('overview', 'models', 'agents', 'services', 'tests', 'lab', 'results', 'media', 'settings')


def route_widget(owner, route):
    for key, attribute, _label in ROUTES:
        if key == route:
            return getattr(owner, attribute, None)
    return None


def current_route(owner):
    current = owner.tabs.currentWidget()
    return next((key for key, attribute, _ in ROUTES
                 if current is not None and getattr(owner, attribute, None) is current), None)


def navigate(owner, route):
    widget = route_widget(owner, route)
    if widget is None or owner.tabs.indexOf(widget) < 0:
        return False
    owner.tabs.setCurrentWidget(widget)
    return True


def matching_routes(query, translate):
    normalized = str(query or '').casefold().strip()
    labels = {key: translate(label) for key, _, label in ROUTES}
    return [key for key in SIDEBAR_ORDER if not normalized
            or normalized in labels[key].casefold() or normalized in key]
