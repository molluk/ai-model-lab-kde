# Паспорта моделей AI Model Lab

Вкладка **«Паспорта моделей»** собирает в одном месте конфигурацию профиля, результаты бенчмарков, историю запусков и временные ряды аппаратной телеметрии.

## Карточки производительности

| Показатель | Источник и смысл |
|---|---|
| Generation | Скорость генерации из server timings; при отсутствии — клиентская оценка токенов/с |
| Prompt Processing | Скорость обработки prompt из server timings |
| Peak VRAM | Максимальное значение vram_mib.max из телеметрии |
| Peak RAM | Максимальное значение ram_gib.max из телеметрии |
| Average GPU Power | Среднее потребление GPU за время измерений |
| Peak Temperature | Максимальная температура GPU |
| Verified Context | Фактическое число prompt tokens в успешно пройденном тесте 4K/16K |
| MTP Acceptance | Принятые draft-токены / предложенные draft-токены |

Показатели не подменяются расчётными предположениями. Если конкретный backend не отдаёт значение, UI показывает «—» или «Нет данных», а не ноль.

## Конфигурация профиля

Паспорт показывает актуальные значения models.json:

- GGUF path / match;
- вычислительный backend, llama-server и версию бинарника из последнего отчёта;
- GPU UUID/индекс и context;
- ngl, n_cpu_moe, parallel, batch, ubatch;
- Flash Attention, KV offload, KV cache K/V и Jinja;
- признаки MTP-конфигурации из extra_args и BONSAI_SPECULATIVE.

Конфигурация профиля — текущая конфигурация. Для конкретного запуска используйте сохранённый snapshot в его summary.json.

## MTP

Сбор данных работает по двум независимым каналам:

1. Поля draft_n и draft_n_accepted из timings отдельных completion-ответов, если их возвращает backend.
2. Счётчики /metrics, снятые до и после теста. Сохраняется дельта:
   - llamacpp:spec_decode_num_draft_tokens_total;
   - llamacpp:spec_decode_num_accepted_tokens_total;
   - llamacpp:spec_decode_num_drafts_total.

Acceptance rate:

\[
\text{acceptance rate} =
\frac{\text{accepted draft tokens}}{\text{proposed draft tokens}}
\]

Для уже работающего сервера используются разности счётчиков до/после испытания, а не накопленное значение за всё время жизни процесса. Если backend не предоставляет метрики или baseline недоступен, результат остаётся недоступным. Это не доказательство отключённого MTP.

## Графики и история

В таблице истории отображаются дата, профиль, тип испытания, статус, Generation/Prompt throughput, пики VRAM/RAM и длительность. Выбор строки загружает телеметрию именно этого запуска.

Доступные временные ряды:

- GPU utilization;
- VRAM;
- RAM;
- GPU power;
- GPU temperature.

Можно выбрать две записи и увидеть численную разницу метрик, а также отличия сохранённых конфигураций (GPU, context, ngl, CPU MoE, Batch/UBatch, Parallel, KV Cache, Flash Attention, backend/runtime и sampling). Перед выводом о приросте производительности проверьте одинаковые тип теста, prompt, лимиты и условия запуска. Разные условия не дают строгого сравнения.

## Расположение данных

Данные читаются из data/reports/:

- Benchmark v2: benchmark_v2_*/models/<profile>/summary.json;
- аппаратная телеметрия: рядом telemetry.csv;
- legacy одиночные испытания: <report-folder>/summary.json.

Вкладка ничего не удаляет и не меняет профили. Очистка отчётов остаётся отдельной явной операцией в приложении.
