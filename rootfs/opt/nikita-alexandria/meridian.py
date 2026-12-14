"""One fictional research station. All dates, speakers, measurements and quotes are invented."""
from datetime import datetime, timezone
from functools import lru_cache

from synthetic import Synthetic, CHAT
from source import Message

TITLE = 'Александрия · станция «Меридиан» (вымышленная экспедиция)'
START = int(datetime(2025, 1, 6, 8, tzinfo=timezone.utc).timestamp())
NAMES = ('Ива', 'Лис', 'Мира', 'Янтарь', 'Норд', 'Сова', 'Клён', 'Искра', 'Мая', 'Туман', 'Руна', 'Пиксель')
# title, question, intervention, metric, alternative explanation, control, limitation
TOPICS = (
    ('Маяк и туман', 'Синий маяк лучше виден в тумане?', 'синий фильтр', 'верных опознаний',
     'у старой белой лампы падает напряжение', 'поменяли фильтры местами при одной и той же лампе',
     'В сухом воздухе эти замеры ничего не предсказывают.'),
    ('Сон и память', 'Помогает ли дневной сон запоминать карту?', 'дневной сон', 'точных воспроизведений маршрута',
     'на повторном показе карта уже знакома', 'дали две новые карты и уравняли сложность маршрутов',
     'Проверили память через час, не через неделю.'),
    ('Связь подо льдом', 'Помогает ли повтор импульса передаче подо льдом?', 'повтор импульса', 'принятых пакетов',
     'при отливе меняется расстояние до приёмника', 'закрепили оба датчика на одной раме',
     'Подвижные льдины в опыт не вошли.'),
    ('Теплица', 'Ускоряет ли красный свет прорастание?', 'красный свет', 'проросших семян',
     'лоток у стены теплее на два градуса', 'переставили лотки и выровняли температуру',
     'Всхожесть не равна урожайности.'),
    ('Навигация', 'Уменьшает ли парный обход число ошибок в пургу?', 'парный обход', 'правильных поворотов',
     'в паре чаще идёт опытный штурман', 'нейтральный жребий назначил штурманов',
     'Ночной участок пришлось исключить из маршрута.'),
    ('Сознание и отчёт', 'Доказывает ли точный самоотчёт наличие сознания у автомата?', 'подсказка о прошлом ответе', 'совпадений отчёта с журналом',
     'автомат может просто повторять запись', 'заменили сохранённую запись ложной и ослепили проверяющих',
     'Совпадение с журналом измеримо. Само сознание мы этим тестом не измерили.'),
)
WEEKS, SIZE = 26, 12
COUNT = WEEKS * len(TOPICS) * SIZE
PHASES = ('Разведка', 'Спор о контроле', 'Смена протокола', 'Слепая серия', 'Независимый повтор', 'Разбор итогов')


@lru_cache(maxsize=256)
def thread(number):
    week, topic = divmod(number, len(TOPICS))
    title, question, factor, metric, bias, test, caveat = TOPICS[topic]
    first = number * SIZE + 1
    sent = START + (week*7 + topic)*86400
    lead = topic + 1
    critic = (topic+2) % 6 + 1
    tech = 7 + (topic+week) % 6
    other = 7 + (topic+week+2) % 6
    editor = 7 + (topic+week+4) % 6
    # The beacon appears beneficial in early observational runs. The effect disappears
    # after swapping filters; a single later outlier is intentionally retained.
    controlled = week >= 8
    base = 21 + (week*7 + topic*11) % 10
    effect = ((9, 8, 7, 6, 7, 10) if not controlled else (0, 3, 5, 0, 2, -6))[topic]
    delta = effect + (week*3+topic*2) % 5 - 2
    if topic == 0 and week == 17:
        delta = 9
    observed = base + delta
    stage = PHASES[min(week//4, 5)]
    date = datetime.fromtimestamp(sent, timezone.utc).date().isoformat()
    items = []

    def add(author, parent, text):
        i = len(items)
        items.append(Message(CHAT, first + i, sent + (0, 180, 640, 820, 1300, 1760, 2000, 3000, 4550, 5200, 8500, 9800)[i],
                             author, NAMES[author-1], text, parent=first+parent if parent is not None else None, topic=topic+1))

    add(lead, None, f'{title} · {date} · серия {week+1}. {stage}. {question}')
    add(tech, 0, f'Протокол {week+1}: '+(test if controlled else 'сравниваем как есть, распределение не случайное')+'. В каждом условии по 40 проб.')
    add(tech, 1, f'Замер {week+1}. Условие «{factor}»: {observed} из 40; сравнение: {base} из 40. Считали число {metric}.')
    if topic == 0:
        claim = ('Ставлю на синий маяк: выигрыш заметен. Хочу заменить белый.' if week < 4 else
                 'Пока за синий, но прошу проверить лампу до закупки.' if week < 8 else
                 'Снимаю предложение о замене. Первая смена фильтров не подтвердила преимущество синего.' if week == 8 else
                 'Серия 18 выделяется. До повтора к старой гипотезе не возвращаюсь.' if week == 17 else
                 'Не вижу устойчивого преимущества синего фильтра. Белый маяк пока оставим.')
    elif topic == 5:
        claim = ('Если верить самоотчёту, автомат знает о собственном прошлом. Но достаточно ли этого для сознания?' if not controlled else
                 'После подмены записи точность упала. От вывода о сознании по самоотчёту отказываюсь.')
    else:
        claim = f'Разность {delta:+d} из 40. '+('В пользу вмешательства, но это пока наблюдение.' if not controlled else
                  'Есть повод повторить на новой выборке.' if delta > 2 else 'Малое различие не доказывает равенство условий.')
    add(lead, 2, claim)
    add(critic, 3, ('Альтернатива: ' if not controlled else 'Мы пытались исключить такую причину: ')+bias+'.')
    add(other, 2, f'По журналу за {date} разница составляет {delta*2.5:+g} процентного пункта. Это пересчёт тех же проб, не независимый опыт.')
    add(editor, 4, ('Предлагаю контроль: представим, что '+test+'. Что изменится?' if not controlled else
                    'Проверка протокола: '+test+'. Это всё ещё одна серия, даже если у неё три пересказа.'))
    note = ('Наблюдатели видели маркировку.', 'В журнале два исправления до подсчёта.', 'Сверил часы перед началом.', 'Первую пробу повторили до основной серии.')[number % 4]
    if controlled and week >= 12:
        note = 'Шифр условий открыли после подсчёта. Номер бригады: '+str(1+week%3)+'.'
    if topic == 0 and week == 17:
        note = 'Внимание: разрыв пломбы на фильтре до замера. Причина неизвестна. Отметьте серию 18 отдельно.'
    add(tech, 6, note)
    add(critic, 5, caveat)
    add(other, 7, ('Сохраню обе оценки: с аномальной серией и без неё. Исключать задним числом нельзя.' if topic == 0 and week == 17 else
                   ('Нужен повтор у другой смены.' if week < 16 else f'Сравните с серией {week-3}, а не с соседним пересказом.')))
    add(lead, 8, ('Согласен с ограничением. Сравнение оставлю в журнале под номером ' if lead in (2, 4, 5) else
                  'Согласна с ограничением. Сравнение оставлю в журнале под номером ')+str(week+1)+'.')
    add(editor, 0, f'Итог серии {week+1}: «{title}», {observed}/40 против {base}/40. '+
        ('До смены протокола. Причину не установили.' if not controlled else 'Контроль введён с серии 9. С ранними сериями без оговорки не объединять.'))
    return tuple(items)


class Meridian(Synthetic):
    def __init__(self):
        super().__init__(COUNT)

    def _get(self, mid):
        if mid in self.overrides or mid in self.uncertain:
            return super()._get(mid)
        if 1 <= mid <= COUNT:
            number, index = divmod(mid-1, SIZE)
            return thread(number)[index]
