# Pi Web

[История создания проекта](HISTORY.md) · [Общий эксперимент: заметки участников](HISTORY.md#21-коллективная-память-без-релиза)

### Зачем вообще всё это?

Хороший вопрос. Я и сам периодически пытаюсь на него ответить. ))

Когда-то я хотел заниматься фотографией и каким-то образом оказался с толстенной книгой «Реестр Windows XP» в руках. Потом купил Mac, чтобы больше не заниматься компьютером. Через год моя квартира превратилась в киностудию с чёрными стенами, подвесами, флагами, дорогущими Dedolight, широкоформатной камерой Arca-Swiss и прочими радостями жизни. Где-то между калибровкой мониторов, чтением Маргулиса и изучением оптических подвижек я, кажется, ещё и фотографировал.

Однажды супруга попросила меня наточить ножи. Через месяц у меня была собственная точильная система, два наждака, алмазные пасты, чугунная поверочная плита, которую я выводил методом трёх плит, и я уже присматривался к токарному станку. Ножи, кстати, так и не наточил.

Были ещё ролики, парапланы, фридайвинг, фри-соло и куча других заморочек. Можно было бы написать мемуары, но, зная себя, боюсь, что всё закончится строительством собственной типографии.

А потом появились нейросети.

Этот проект — продолжение моих экспериментов, начатых ещё в [room](https://github.com/dimko33-lang/room).

Меня интересует не столько создание очередного интерфейса для языковых моделей, сколько сама природа взаимодействия человека и искусственного интеллекта. Как мы меняем модели в процессе общения и как, в свою очередь, меняемся сами? Кто к кому приспосабливается? Где заканчивается инструмент и начинается система, частью которой становится сам человек?

Забавно, что, пытаясь избавиться от интерфейса между человеком и компьютером, я сам постепенно превратился в интерфейс между компьютерами. Одна модель думает, другая программирует, третья проверяет, а я хожу между ними с буфером обмена. Похоже, единственный компонент моей системы, который ещё работает в ручном режиме, — это я сам.

Мне хочется исследовать всё это в среде с минимумом заранее заданных условий. Менять правила взаимодействия, наблюдать за результатами, экспериментировать с моделями и их взаимодействием друг с другом.

Вообще, я люблю голые модели, простые конструкции и бритву Оккама. Мне всегда было интереснее искать простую структуру, из которой следует сложность, чем пытаться описать всю эту сложность по отдельности. Правда, судя по истории с точилкой, не всегда успешно. ))

Иногда полезно вспомнить про memento mori, отъехать камерой назад и посмотреть, чем ты вообще занимаешься. Хотя насколько можно быть честным перед самим собой, когда ты одновременно и наблюдатель, и часть наблюдаемой системы, — отдельная заморочка.

В общем, Pi Web — не готовый продукт, а моя экспериментальная песочница. Не стоит искать здесь великую концепцию, бизнес-модель или откровение о природе интеллекта. Просто очередная моя шиза, которой я решил поделиться.

[Заглянуть внутрь Никиты](https://dimko33.xyz)

На свой страх и риск. ))

P.S. Ножи всё ещё тупые.

P.P.S. В создании этого холистического проекта ни один кожаный программист или писатель не оставил ни одного символа собственного кода или литературного оформления хроники. Более того, ни один из них даже не был инициатором. Я вообще-то просто хотел кое-что упростить. )))

---

## Pi Web — Nika environment

Install the browser panel, Telegram runtime, per-conversation settings, isolated tools, publishing and private recovery services on a new Ubuntu Server 24.04 x86-64 host. [Installation and enrollment](docs/ubuntu-install.md) · [Scope of the public release](docs/reference-install.md).

Projects and their outputs are **not** the product. The public installer creates empty writable workspaces, supplies the development and hosting tools, and waits for explicit publication. Private Save collects the actual projects and their data. Never publish a Save, enroll an existing Telegram session on two hosts, or unpack the distribution over a working server.

Offline checks (Python 3.9+, Node 22 for JavaScript checks):

```sh
python3 -B tools/prepare.py
python3 -B tools/check.py
python3 -B tools/test_projects.py
python3 -B tools/test_installer.py --http
python3 -B tools/ubuntu_install.py --plan
```

To verify the pinned Pi 1.6.0 without touching the payload or using an existing Pi account, run from the repository root with Node 22.23.4:

```sh
rt=$(mktemp -d)
cp rootfs/opt/pi-web-runtime/package*.json "$rt/"
npm ci --prefix "$rt" --ignore-scripts --no-audit --no-fund
python3 -B tools/test_pi_runtime.py "$rt/node_modules/.bin/pi"
```

`tools/test_web_read.py` runs with the web worker's Playwright and Chromium installed; it fulfills all pages in memory.

HTTP tests exercise the real panel and site-entry on loopback using synthetic credentials, without Telegram or model calls. The project test covers the package boundary, private registry and release transitions; Docker, systemd and ACME require Linux verification. See the versioned release notes for what was actually tested.
