# Менеджер Skills

Управление → Инструменты агентов → Управление библиотекой Skills. Нужен запущенный локальный DreamTeam на 127.0.0.1:8765 с API библиотеки. При недоступности API показывается ошибка; настройки не переписываются. Для hub с токеном GUI использует DREAMTEAM_HUB_TOKEN из окружения (не записывает его). Нет HTTP-прокси и перенаправлений.

- Поиск по библиотеке, описание, источник, количество файлов, просмотр SKILL.md.
- Импорт папки, ZIP до 50 MiB, публичного HTTPS GitHub URL. Проверку архива, выбор кандидатов и сохранение метаданных выполняет DreamTeam. Замена требует отдельного подтверждения. Git-импорт требует интернета.
- NVIDIA SkillSpector: статический режим без LLM; OSV может делать сетевые запросы. Результат содержит пути отчёта и лога. Это не гарантия безопасности.
- Назначение выбранного Skill существующим ролям через частичное обновление API settings. Другие поля роли и остальные секции не заменяются. При изменении ролей во время диалога требуется повторное открытие. Назначение применяется при найме роли; в существующей сессии подключи/обнови Skill на её вкладке «Скиллы».
- Удаление из библиотеки требует подтверждения, не удаляет копии в сессиях и не очищает ссылки ролей.
- Экспорт Markdown-only Skills в стандартные глобальные каталоги OpenCode и Pi, без перезаписи, ссылок, автоматической установки зависимостей или исполнения. Для изолированных профилей Pi может потребоваться добавить этот путь в настройки конкретного клиента. Экспорт не является двусторонней синхронизацией.
- Импорт и назначение не меняют переключатели install, install_proposals и install_scripts. При включённых установках DreamTeam сам может устанавливать зависимости при подключении.

## Следующие полезные направления

1. Android toolchain: Gradle dependency analysis, Android Lint, detekt, ktlint, JVM/ADB диагностика.
2. Индексация кода: Kotlin LSP, Tree-sitter/ast-grep; поиск определений, методов и ссылок без загрузки всего проекта в контекст.
3. Knowledge/Obsidian: проверка Markdown-ссылок, Mermaid, индекс классов и методов, инкрементальное обновление документации по Git diff.
4. Agent benchmark: проверка tool calls, контекста, сохранения контрольных точек и качества изменений.
5. Безопасность: проверка новых Skills перед импортом и управление доверенными источниками; никаких автоматических установок сторонних пакетов.

## Рекомендуемые источники (2026-12-12)

Кнопка «Рекомендуемые Skills» открывает локальный каталог 34 источников. S — приоритет, A — специализированные, B — экспериментальные, C — отложенные. Это не список доверия: репозитории не проверены полностью, версии не закреплены. Отдельные программы открываются в браузере, а не импортируются как Skills. Импорт требует подтверждения, при наличии нескольких кандидатов флажки изначально сняты. Автоматического назначения, установки пакетов и запуска кода нет.

| Приоритет | Источник | Назначение | Действие |
|---|---|---|---|
| S | [addyosmani/agent-skills](https://github.com/addyosmani/agent-skills) | Engineering lifecycle; select debugging, review, planning, testing | Выборочный импорт |
| S | [pablitoarango/android-skills](https://github.com/pablitoarango/android-skills) | Android Kotlin, Gradle, architecture; Compose is optional | Выборочный импорт |
| S | [petrkindlmann/qa-skills](https://github.com/petrkindlmann/qa-skills) | Mobile/API testing, bug reproduction, test strategy | Выборочный импорт |
| S | [openqa-cn/codexqa](https://github.com/openqa-cn/codexqa) | Change impact, defect analysis, root cause, code wiki | Выборочный импорт |
| S | [DietrichGebert/ponytail](https://github.com/DietrichGebert/ponytail) | Simplification and scope control; avoid duplicate copies | Выборочный импорт |
| S | [backnotprop/pstack](https://github.com/backnotprop/pstack) | Architecture, evidence, root causes and context discipline | Выборочный импорт |
| S | [darkrishabh/agent-skills-eval](https://github.com/darkrishabh/agent-skills-eval) | Separate evaluation runner; compare baseline versus skills | Изучить |
| A | [tt-a1i/archify](https://github.com/tt-a1i/archify) | Architecture diagrams; check tool dependencies | Выборочный импорт |
| A | [cathrynlavery/diagram-design](https://github.com/cathrynlavery/diagram-design) | HTML/SVG diagrams and documentation | Выборочный импорт |
| A | [anthropics/skills](https://github.com/anthropics/skills) | Select skill-creator, mcp-builder, document skills; check per-skill licenses | Выборочный импорт |
| A | [Leonxlnx/taste-skill](https://github.com/Leonxlnx/taste-skill) | UI design review, primarily web | Выборочный импорт |
| A | [erkamyaman/unslop-anything](https://github.com/erkamyaman/unslop-anything) | UI/UX quality review | Выборочный импорт |
| A | [emilkowalski/skills](https://github.com/emilkowalski/skills) | UI motion and interaction design | Выборочный импорт |
| A | [product-on-purpose/pm-skills](https://github.com/product-on-purpose/pm-skills) | Requirements, discovery, acceptance criteria | Выборочный импорт |
| A | [obsidianmd/obsidian-skills](https://github.com/obsidianmd/obsidian-skills) | Knowledge base, Markdown and Canvas | Выборочный импорт |
| A | [blader/humanizer](https://github.com/blader/humanizer) | Editorial review, not a factuality check | Выборочный импорт |
| A | [WenyuChiou/ai-research-skills](https://github.com/WenyuChiou/ai-research-skills) | Research methods and evidence synthesis | Выборочный импорт |
| B | [morluto/rea](https://github.com/morluto/rea) | Separate CLI/MCP; authorized local inspection only | Изучить |
| B | [alibaba/open-code-review](https://github.com/alibaba/open-code-review) | Separate review engine; test endpoint and privacy | Изучить |
| B | [garrytan/gstack](https://github.com/garrytan/gstack) | Workflow/tool bundle; check dependencies and client assumptions | Изучить |
| B | [paperclipai/paperclip](https://github.com/paperclipai/paperclip) | Separate agent orchestration application | Изучить |
| B | [rohitg00/skillkit](https://github.com/rohitg00/skillkit) | Separate portable skill manager; integration reference | Изучить |
| B | [skillhub-club/skillhub-desktop](https://github.com/skillhub-club/skillhub-desktop) | Separate GUI; integration reference | Изучить |
| B | [LeoYeAI/agent-master-skills](https://github.com/LeoYeAI/agent-master-skills) | Large discovery catalog; audit individual upstream sources | Изучить |
| B | [K-Dense-AI/scientific-agent-skills](https://github.com/K-Dense-AI/scientific-agent-skills) | Large specialized research library; select only relevant methods | Изучить |
| B | [elementalsouls/Claude-OSINT](https://github.com/elementalsouls/Claude-OSINT) | Restricted research; no automatic use on external targets | Изучить |
| C | [coreyhaines31/marketingskills](https://github.com/coreyhaines31/marketingskills) | Marketing, optional for launch | Изучить |
| C | [Snowflake-Labs/cocoplus](https://github.com/Snowflake-Labs/cocoplus) | Snowflake-specific data engineering workflows | Изучить |
| A | [career-ops-hq/career-ops](https://github.com/career-ops-hq/career-ops) | Job search workflows | Изучить |
| A | [vaibhavarora14/job-application-agent](https://github.com/vaibhavarora14/job-application-agent) | Job applications | Изучить |

Начальная подборка для локальной Android-команды: инженерные навыки addyosmani (debugging-and-error-recovery, code-review-and-quality, planning-and-task-breakdown, test-driven-development); Android (android-architecture, android-coroutines, gradle-build-logic, gradle-build-performance, android-testing); QA (mobile-testing, api-testing, bug-reproduction); codexqa (codexqa-rootcause-analyzer, codexqa-change-analysis). Не подключай несколько конфликтующих workflow к одной роли. SkillSpector и ручной аудит до назначения; соблюдай лимиты DreamTeam. Для Android TV проверяй совместимость с legacy Java/XML/Leanback, не мигрируй на Compose без отдельной задачи. Сравнивай результаты на одинаковой модели и задачах с выключенными/включёнными Skills.

Дополнительный поиск: [agent-skills-tools](https://github.com/topics/agent-skills-tools), [agents](https://github.com/topics/agents). Не устанавливай результаты поиска автоматически.


## Студия: быстрый старт

- «Импорт локальных Skills»: обнаружение глобальных каталогов OpenCode, Pi, Agents и Claude. Библиотека DreamTeam уже показана в менеджере; повторно импортировать ее не нужно. Проектные Skills импортируй через «Импорт папки». Никаких замен; ошибки по источникам видны в отчете.
- «Импорт стартового набора»: заранее выбранные 21 навыков из 7 источников (включая новые android/skills, obra/superpowers и vignzpie/resume-agent-skills). Уже имеющиеся имена пропускаются. Это импорт в библиотеку, не активация и не аудит. Репозитории могут измениться, лимиты DreamTeam могут препятствовать импорту. Проверь содержимое и SkillSpector перед назначением.
- «Skills студии»: 11 собственных Markdown-only Skills, без внешних зависимостей.
- «Роли студии»: 6 новых ролей, только если их собственные Skills соответствуют поставляемым текстам. Существующие роли, модели и конфигурация не перезаписываются. Новый агент использует профиль DreamTeam по умолчанию.
- «Карьерная память»: создает приватный каталог ~/.local/share/ai-model-lab/career и career-memory.md (0700/0600), не перезаписывает данные. Открой этот каталог как постоянный отдельный workspace HR в DreamTeam (не копию в временную сессию). Отключи Git для карьерной сессии, не добавляй remote, не используй облачные модели. Сама кнопка не создает сессию и не переносит историю чатов.

HR получает пять навыков: накопление доказанного опыта, анализ вакансий, ATS-резюме, письма и оценка инженерного вклада с ИИ. Память заполняется из подтвержденных пользователем фактов. По завершении задачи в другом проекте разработчик составляет обезличенную карточку достижения; передай ее HR в отдельном workspace. Только пользователь подтверждает статус и разрешение на раскрытие. Автоматическая межпроектная синхронизация и чтение чужих папок не предусмотрены. Локальные модели и документы не гарантируют прохождения конкретного ATS.

Дополнительные источники: [официальные Android Skills](https://github.com/android/skills), [Superpowers](https://github.com/obra/superpowers), [Android engineering skills](https://github.com/GuillemRoca/agent-skills-android), [Resume Agent Skills](https://github.com/vignzpie/resume-agent-skills). Не включай дублирующиеся workflow одновременно.

Важно: перед наймом HR выбери локальный профиль модели в DreamTeam. Инструкции роли не заменяют сетевую песочницу или права файловой системы. При приватном режиме не включай внешние MCP и Git remote. Для первого наполнения используй проверенные пользователем карточки опыта; не сохраняй персональную информацию в исходниках приложения.


## Каталог агентов и переносимые профили

Управление → Инструменты агентов → Каталог агентов (также из менеджера Skills). Показывает встроенные и пользовательские роли DreamTeam, описание, инструкции, модель, список Skills и отсутствующие навыки. Поиск, создание, редактирование, скрытие и настройка Skills для выбранной роли. Назначение и снятие навыков меняет только список Skills роли; удаление навыка из общей библиотеки по-прежнему отдельная операция. Модель задается существующим локальным alias DreamTeam или default. Изменения применяются при следующем найме, не изменяют активные сессии.

«Экспорт агентов»: выбери одну или несколько ролей. Формат .agent.json (ai-model-lab/agents-v1) содержит имена, инструкции, описания, видимость, ссылки на Skills и, по отдельному выбору, их файлы из локальной библиотеки. При экспорте с файлами отсутствующий Skill вызывает ошибку; используй экспорт только профилей либо установи его. Содержимое Skill может включать скрипты и приватные данные: перед экспортом/импортом проверь его. Модели, ключи, токены конфигурации, карьерная память, история сессий и workspace не экспортируются автоматически. Текст инструкций и сами Skills не очищаются от вручную вписанных секретов. Экспорт не перезаписывает файл.

«Импорт агентов»: прочитай описание, проверь пакет, подтверди импорт. Пропускает существующие пользовательские/настроенные роли, не заменяет Skills, проверяет совпадение одноименных вложенных Skills с локальными. Требуемые отсутствующие Skills без вложенных файлов нужно импортировать отдельно. При ошибке импорта Skills роли не создаются; ранее импортированные Skills могут остаться в библиотеке. Встроенная роль без настроек может получить импортированные настройки. Профили получают модель по умолчанию на целевой машине. Формат переносим между AI Model Lab/DreamTeam; для OpenCode и Pi доступны отдельные клиентские адаптеры ниже.

«Обновить правила HR»: для ранее созданной роли HR / Career Agent добавляет studio-career-contribution и правило AI-assisted engineering, сохраняя текущую модель, инструкции и остальные Skills. Повторное применение идемпотентно. Для нового HR правило уже включено. Оценивай подтвержденное проектирование, технические решения, проверку, интеграцию и ответственность, а не долю набранных вручную строк. Не путай делегирование с доказанным владением технологией, но не обесценивай результат из-за ИИ.

### Экспорт для OpenCode и Pi

«Агент в OpenCode» создает Markdown subagent в $XDG_CONFIG_HOME/opencode/agents (по умолчанию ~/.config/opencode/agents). После перезапуска клиента его можно вызвать как subagent. «Профиль в Pi» создает prompt template в ~/.pi/agent/prompts; после /reload вызывай /<id> <задача>. Это шаблон запроса в текущей сессии, а не отдельный процесс или системная роль Pi. В обоих случаях копируются отсутствующие Markdown-only Skills; уже существующие должны совпадать, никакой перезаписи. Skills со скриптами требуют ручного подключения. Модель, секреты, MCP и память не переносятся; клиенты сохраняют свои настройки и разрешения. В изолированном профиле может потребоваться добавить пути в конфигурацию клиента.


## Team Builder и Agent Memory

Управление → Инструменты агентов → Конструктор команд (также из каталога агентов). Это редактор нативных saved teams DreamTeam: создание, изменение имени/состава, повтор одной роли, порядок участников, удаление только пресета. Показывает недостающие роли/Skills, скрытые роли, уникальные навыки и распределение по alias моделей (не оценка VRAM). Изменения не затрагивают текущие сессии, глобальную стартовую команду или другие секции настроек. Выбери сохраненную команду при запуске новой сессии в DreamTeam; кнопка открывает hub, а не запускает агентов автоматически. С CLI можно выбрать имя через --team.

«Пресеты студии» создает Studio Android, Studio Bugfix, Studio Research, Studio AI Lab и Studio Career (только при наличии нужных видимых ролей). Существующие команды не заменяются. Studio Career используй только в отдельном приватном карьерном workspace. Для одной GPU не нанимай все роли автоматически.

Файл .team.json (ai-model-lab/team-v1) содержит упорядоченный состав, профили и опциональные файлы Skills. Импорт отказывается от одноименной команды и конфликтующих настроенных ролей; использует существующие совпадающие профили. При сбое второй стадии уже созданные роли/Skills могут остаться, команда не создается. Модели, настройки разрешений, секреты и память не переносятся автоматически. Проверяй сами инструкции/Skills перед импортом, наймом или публикацией. Экспорт только профилей требует установки Skills на целевой машине.

«Память агента» в каталоге создает отдельную локальную папку ~/.local/share/ai-model-lab/agent-memory/<stable-id>/agent-memory.md с правами 0700/0600. Для HR используется прежний career-memory.md. Существующий файл не перезаписывается. Это память роли, не отдельного экземпляра. Чтобы агент читал и обновлял ее, запускай отдельную сессию в этой постоянной папке, а не ее временной копии, и укажи прочитать файл. Нет автоматического чтения/обновления из всех проектных сессий или гарантии изоляции от процессов с тем же UID. Не подключай ее к Git remote и внешней модели.

«Копировать команду запуска» помещает в буфер обмена пример dreamteam --team <имя> <описание задачи> с экранированными аргументами. Команда сама не исполняется. При импорте команды проверяются Skills всех участников, в том числе уже имеющихся на целевой машине ролей.


## История, политика роли и карточки памяти

Каталог агентов: «Сохранить версию агента», «История агента». Снимки явных настроек роли сохраняются локально в ~/.local/share/ai-model-lab/agent-history/<id>/ с правами 0700/0600; локальная привязка модели сохраняется, но не ключи и не история сессий. Перед изменением существующей роли через редактор, назначение Skills, обновление HR или восстановление делается снимок. Если запрос API не удался, снимок остается. Снимок встроенной роли без override восстанавливает отсутствие override. Не заменяет Git, не отслеживает правки из WebUI автоматически. Восстановление проверяет доступность Skills и не меняет остальные роли. Не публикуй содержимое снимков.

«Политика роли» добавляет заменяемый блок инструкций read-only/developer/research/career или удаляет его. Это инструкция LLM, не механизм принудительной изоляции. DreamTeam не предоставляет per-role OS permissions в API ролей. «Безопасность DreamTeam» показывает и позволяет явно изменить действительные глобальные skills.install, skills.install_proposals, skills.install_scripts, mcp.require_approval. Сохраняются остальные поля измененных секций; маскированные MCP env обрабатывает DreamTeam. Никаких автоматических изменений при открытии. Для реальной изоляции shell и сети используй sandbox/сетевые настройки клиента и ограничение прав процесса. Наличие MCP approval само по себе не запрещает shell.

«Копировать протокол памяти» дает инструкцию для агента, который после задачи формирует JSON:

```json
{"format":"ai-model-lab/memory-card-v1","project":"Название","date":"2026-12-12","summary":"Результат","contribution":"Подтверждаемый вклад пользователя","evidence":"Ссылка на обезличенное доказательство"}
```

«Импорт карточки памяти» показывает содержимое перед явным добавлением кандидата в memory-cards/ выбранной роли. Повторный импорт идентичной карточки не создает дубль. «Карточки памяти» позволяет просмотреть и принять/отклонить карточку; решение хранится отдельным файлом, исходная карточка неизменна. Основной agent-memory.md/career-memory.md не перезаписывается. Принятие карточки не является подтверждением карьерного опыта или разрешением публикации. В постоянной сессии агент читает принятые карточки как данные, а для HR переносит в кандидаты career-memory.md. Протокол копируется вручную, автоматического сбора завершенных задач и подключения памяти ко всем проектным сессиям пока нет. Карточки и история не входят в экспорт профилей/команд.

«Настроить протокол памяти» добавляет/удаляет выделенный блок инструкций конкретной роли, сохраняя остальные настройки. При включении агент получает указание готовить обезличенный JSON после проверенной задачи в .scratch/ai-model-lab-memory/ (либо возвращать текст, если запись не разрешена). Не коммить карточки. «Импорт папки карточек» читает до 100 JSON только из явно выбранной папки, показывает ошибки, устраняет одинаковые карточки и позволяет выбрать и просмотреть данные перед импортом. Это полуавтоматическая подготовка, не наблюдатель за завершением сессий. Фактическое выполнение инструкции зависит от модели.
