"""Presentation-only registry for the agents workspace."""

# Each handler is an existing Window method; no runtime is started by navigation.
GROUPS = (
    ('Команда и роли', (
        ('Конструктор команд', 'open_team_builder'),
        ('Каталог агентов', 'open_agent_catalog'),
        ('Agent Dashboard', 'open_agent_dashboard'),
    )),
    ('Навыки и безопасность', (
        ('Управление библиотекой Skills', 'open_skill_manager'),
        ('Лимит Skills команды', 'skill_capacity'),
    )),
    ('Ресурсы и выполнение', (
        ('VRAM/RAM Scheduler', 'open_resource_scheduler'),
        ('Переключение моделей', 'open_model_switch'),
        ('Однопоточный режим DreamTeam', 'sequential_agents'),
    )),
    ('Опыт и развитие', (
        ('Career Dashboard', 'open_career_dashboard'),
        ('Автосбор карьерного опыта', 'configure_career_sources'),
    )),
    ('Интеграции агентов', (
        ('Управление Pi Office Bridge', 'manage_pi_bridge'),
    )),
)


def tool_counts(tool_ids, states, *, unavailable=False):
    """Installed executable is not evidence of a running or ready agent."""
    ids = tuple(dict.fromkeys(tool_ids))
    installed = missing = unknown = 0
    for key in ids:
        value = None if unavailable else states.get(key)
        if value is True:
            installed += 1
        elif value is False:
            missing += 1
        else:
            unknown += 1
    return installed, missing, unknown
